import Foundation
import llama
import os

/// Runs a GGUF model on this iPhone with llama.cpp (Metal on the graphics chip). Every call to
/// llama.cpp happens on one serial queue; `cancel()` may be called from anywhere.
final class LlamaEngine: @unchecked Sendable {
    enum EngineError: LocalizedError, Equatable {
        case loadFailed
        case contextFailed
        case notLoaded
        case tooLong
        case decodeFailed
        case notEnoughMemory(String)

        var errorDescription: String? {
            switch self {
            case .loadFailed:
                return "The model on this iPhone couldn't be opened. Try deleting it and downloading it again."
            case .contextFailed:
                return "This iPhone couldn't make room for the model. Close a few apps and try again."
            case .notLoaded:
                return "The model on this iPhone isn't loaded."
            case .tooLong:
                return PhoneRules.Words.tooLong
            case .decodeFailed:
                return "The model on this iPhone stopped unexpectedly. Please try again."
            case .notEnoughMemory(let name):
                return PhoneRules.Words.notEnoughMemory(name)
            }
        }
    }

    /// How a reply ended.
    struct Result: Sendable {
        var tokens = 0
        var seconds = 0.0
        /// The conversation filled what the model can keep in mind.
        var cutShort = false
        var cancelled = false
    }

    private let queue = DispatchQueue(label: "com.exnihilo34.oracle.llama", qos: .userInitiated)
    private let lock = NSLock()
    private var cancelled = false

    // Touched only on `queue`.
    private var model: OpaquePointer?
    private var context: OpaquePointer?
    private var vocab: OpaquePointer?
    private var contextSize = 0
    /// The tokens the context holds now, so the next reply only reads what is new.
    private var cached: [llama_token] = []
    private var loadedId = ""

    private static let backend: Void = {
        llama_backend_init()
    }()

    deinit {
        let model = self.model
        let context = self.context
        if let context { llama_free(context) }
        if let model { llama_model_free(model) }
    }

    /// The memory iOS still lets this app use, in bytes (0 on the Simulator, where it isn't known).
    static func availableMemory() -> Int64 {
        #if targetEnvironment(simulator)
        return 0
        #else
        return Int64(os_proc_available_memory())
        #endif
    }

    func cancel() {
        lock.lock()
        cancelled = true
        lock.unlock()
    }

    private func resetCancel() {
        lock.lock()
        cancelled = false
        lock.unlock()
    }

    private var isCancelled: Bool {
        lock.lock()
        defer { lock.unlock() }
        return cancelled
    }

    // MARK: Loading

    /// Loads a model (a no-op when it is already loaded).
    func load(id: String, path: String, contextTokens: Int32, name: String, bytes: Int64) async throws {
        try await run { [self] in
            if loadedId == id && context != nil { return }
            unloadNow()
            _ = LlamaEngine.backend
            if !PhoneRules.fitsInMemory(modelBytes: bytes, available: LlamaEngine.availableMemory()) {
                throw EngineError.notEnoughMemory(name)
            }
            var modelParams = llama_model_default_params()
            #if targetEnvironment(simulator)
            modelParams.n_gpu_layers = 0
            #else
            modelParams.n_gpu_layers = 999
            #endif
            guard let loaded = llama_model_load_from_file(path, modelParams) else {
                throw EngineError.loadFailed
            }
            var contextParams = llama_context_default_params()
            contextParams.n_ctx = UInt32(contextTokens)
            contextParams.n_batch = 512
            contextParams.n_ubatch = 512
            let threads = Int32(max(1, min(4, ProcessInfo.processInfo.activeProcessorCount - 2)))
            contextParams.n_threads = threads
            contextParams.n_threads_batch = threads
            guard let made = llama_init_from_model(loaded, contextParams) else {
                llama_model_free(loaded)
                throw EngineError.contextFailed
            }
            model = loaded
            context = made
            vocab = llama_model_get_vocab(loaded)
            contextSize = Int(llama_n_ctx(made))
            cached = []
            loadedId = id
        }
    }

    /// Frees the model's memory (it loads again on the next message).
    func unload() async {
        try? await run { [self] in unloadNow() }
    }

    func loadedModel() async -> String {
        (try? await run { [self] in loadedId }) ?? ""
    }

    private func unloadNow() {
        if let context { llama_free(context) }
        if let model { llama_model_free(model) }
        context = nil
        model = nil
        vocab = nil
        cached = []
        loadedId = ""
        contextSize = 0
    }

    // MARK: Replies

    /// Writes a reply to the conversation. `update` gets the whole reply so far, numbered, from
    /// the engine's queue (at most every 50 ms, and once at the end).
    func reply(
        format: PhoneRules.PromptFormat,
        system: String,
        turns: [PhoneRules.Turn],
        think: Bool,
        maxReply: Int = 2048,
        update: @escaping @Sendable (Int, String) -> Void
    ) async throws -> Result {
        resetCancel()
        return try await run { [self] in
            guard context != nil, vocab != nil else { throw EngineError.notLoaded }
            // Keep room for a reply of a useful length; drop the oldest turns when needed.
            let reserve = min(maxReply, max(512, contextSize / 4))
            let budget = contextSize - reserve
            guard let kept = PhoneRules.fit(turns, budget: budget, count: { kept in
                self.tokenize(PhoneRules.prompt(format: format, system: system, turns: kept, think: think)).count
            }) else {
                throw EngineError.tooLong
            }
            let prompt = PhoneRules.prompt(format: format, system: system, turns: kept, think: think)
            let tokens = tokenize(prompt)
            guard !tokens.isEmpty, tokens.count < contextSize - 8 else { throw EngineError.tooLong }
            return try generate(tokens: tokens, think: think, maxReply: maxReply, update: update)
        }
    }

    private func generate(tokens: [llama_token], think: Bool, maxReply: Int,
                          update: @escaping @Sendable (Int, String) -> Void) throws -> Result {
        guard let context, let vocab else { throw EngineError.notLoaded }
        let started = Date()
        var result = Result()

        // Reuse what the context already holds (the conversation so far); read only the rest.
        var common = 0
        while common < cached.count && common < tokens.count && cached[common] == tokens[common] {
            common += 1
        }
        if common == tokens.count {
            // The last token must be read again to get the next word's odds.
            common -= 1
        }
        let memory = llama_get_memory(context)
        if common < cached.count {
            if !llama_memory_seq_rm(memory, 0, llama_pos(common), -1) {
                // Some models (with a running state) can't forget part of it: start over.
                llama_memory_clear(memory, true)
                common = 0
            }
        }
        cached = Array(tokens.prefix(common))

        var index = common
        while index < tokens.count {
            if isCancelled {
                result.cancelled = true
                return result
            }
            let end = min(index + 512, tokens.count)
            var chunk = Array(tokens[index..<end])
            let status = chunk.withUnsafeMutableBufferPointer { buffer in
                llama_decode(context, llama_batch_get_one(buffer.baseAddress, Int32(buffer.count)))
            }
            guard status == 0 else {
                llama_memory_clear(memory, true)
                cached = []
                throw EngineError.decodeFailed
            }
            cached += chunk
            index = end
        }

        let chainParams = llama_sampler_chain_default_params()
        guard let sampler = llama_sampler_chain_init(chainParams) else { throw EngineError.decodeFailed }
        defer { llama_sampler_free(sampler) }
        // Qwen's recommended settings: thinking 0.6 / 0.95, answering 0.7 / 0.8, top-k 20.
        llama_sampler_chain_add(sampler, llama_sampler_init_top_k(20))
        llama_sampler_chain_add(sampler, llama_sampler_init_top_p(think ? 0.95 : 0.8, 1))
        llama_sampler_chain_add(sampler, llama_sampler_init_temp(think ? 0.6 : 0.7))
        llama_sampler_chain_add(sampler, llama_sampler_init_dist(UInt32.random(in: 1...UInt32.max - 1)))

        var assembler = UTF8Assembler()
        var text = ""
        var sequence = 0
        var lastUpdate = Date.distantPast
        // Thinking can take a while: allow it more room than the answer alone.
        let limit = think ? maxReply * 2 : maxReply
        while result.tokens < limit {
            if isCancelled {
                result.cancelled = true
                break
            }
            if cached.count >= contextSize - 1 {
                result.cutShort = true
                break
            }
            let token = llama_sampler_sample(sampler, context, -1)
            if llama_vocab_is_eog(vocab, token) {
                break
            }
            text += assembler.add(piece(token))
            result.tokens += 1
            var one = [token]
            let status = one.withUnsafeMutableBufferPointer { buffer in
                llama_decode(context, llama_batch_get_one(buffer.baseAddress, 1))
            }
            guard status == 0 else {
                llama_memory_clear(memory, true)
                cached = []
                throw EngineError.decodeFailed
            }
            cached.append(token)
            if Date().timeIntervalSince(lastUpdate) >= 0.05 {
                lastUpdate = Date()
                sequence += 1
                update(sequence, text)
            }
        }
        if result.tokens >= limit {
            result.cutShort = true
        }
        text += assembler.flush()
        sequence += 1
        update(sequence, text)
        result.seconds = Date().timeIntervalSince(started)
        return result
    }

    // MARK: Tokens

    private func tokenize(_ text: String) -> [llama_token] {
        guard let vocab else { return [] }
        let length = Int32(text.utf8.count)
        var capacity = length + 16
        var tokens = [llama_token](repeating: 0, count: Int(capacity))
        var count = llama_tokenize(vocab, text, length, &tokens, capacity, true, true)
        if count < 0 {
            capacity = -count
            tokens = [llama_token](repeating: 0, count: Int(capacity))
            count = llama_tokenize(vocab, text, length, &tokens, capacity, true, true)
        }
        guard count > 0 else { return [] }
        return Array(tokens.prefix(Int(count)))
    }

    private func piece(_ token: llama_token) -> [UInt8] {
        guard let vocab else { return [] }
        var buffer = [CChar](repeating: 0, count: 64)
        var count = llama_token_to_piece(vocab, token, &buffer, Int32(buffer.count), 0, false)
        if count < 0 {
            buffer = [CChar](repeating: 0, count: Int(-count))
            count = llama_token_to_piece(vocab, token, &buffer, Int32(buffer.count), 0, false)
        }
        guard count > 0 else { return [] }
        return buffer.prefix(Int(count)).map { UInt8(bitPattern: $0) }
    }

    // MARK: Queue

    private func run<T>(_ work: @escaping () throws -> T) async throws -> T {
        try await withCheckedThrowingContinuation { continuation in
            queue.async {
                do {
                    continuation.resume(returning: try work())
                } catch {
                    continuation.resume(throwing: error)
                }
            }
        }
    }
}
