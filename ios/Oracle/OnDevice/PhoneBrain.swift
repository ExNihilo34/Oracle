import Foundation
import Observation
import UIKit

/// Oracle's on-phone brain: the models on this iPhone, their downloads, the chats that run on
/// the iPhone, and the chat on screen when Oracle is answering here.
@MainActor
@Observable
final class PhoneBrain {
    enum LoadState: Equatable {
        case idle
        case loading(String)
        case ready(String)
    }

    private enum Keys {
        static let mode = "phoneMode"
        static let model = "phoneModel"
        static let think = "phoneThink"
    }

    // MARK: Settings

    var mode: PhoneRules.Mode {
        didSet { UserDefaults.standard.set(mode.rawValue, forKey: Keys.mode) }
    }

    /// Think before answering (slower, better at puzzles and maths).
    var think: Bool {
        didSet { UserDefaults.standard.set(think, forKey: Keys.think) }
    }

    private(set) var chosenModelId: String

    // MARK: Models

    private(set) var installed: Set<String> = []
    private(set) var downloads: [String: PhoneDownloads.Progress] = [:]
    private(set) var downloadErrors: [String: String] = [:]
    private(set) var loadState: LoadState = .idle

    // MARK: Chats

    private(set) var chats: [PhoneChat] = []
    /// The chat on screen (a new, empty one until the first message).
    private(set) var chat = PhoneChat()
    var draft = ""
    private(set) var isGenerating = false
    /// Changes when another chat is opened (the screen starts fresh).
    private(set) var viewID = UUID()

    weak var app: AppModel?

    @ObservationIgnored private let engine = LlamaEngine()
    @ObservationIgnored private let store = PhoneStore()
    @ObservationIgnored private let downloader = PhoneDownloads()
    @ObservationIgnored private var replyTask: Task<Void, Never>? = nil
    @ObservationIgnored private var lastSequence = 0
    @ObservationIgnored private var observers: [NSObjectProtocol] = []

    init() {
        let defaults = UserDefaults.standard
        mode = PhoneRules.Mode(rawValue: defaults.string(forKey: Keys.mode) ?? "") ?? .automatic
        think = defaults.bool(forKey: Keys.think)
        chosenModelId = defaults.string(forKey: Keys.model) ?? PhoneRules.recommended(physicalMemory: ProcessInfo.processInfo.physicalMemory).id
        installed = PhoneDownloads.installed()
        chats = store.loadAll()
        downloader.onEvent = { [weak self] event in
            self?.receive(event)
        }
        Task { [weak self] in
            guard let self else { return }
            for id in await downloader.running() where downloads[id] == nil {
                downloads[id] = PhoneDownloads.Progress(received: 0, total: PhoneRules.model(id)?.bytes ?? 0)
            }
        }
        let center = NotificationCenter.default
        observers.append(center.addObserver(forName: UIApplication.didReceiveMemoryWarningNotification, object: nil, queue: .main) { [weak self] _ in
            MainActor.assumeIsolated { self?.memoryWarning() }
        })
        observers.append(center.addObserver(forName: UIApplication.didEnterBackgroundNotification, object: nil, queue: .main) { [weak self] _ in
            MainActor.assumeIsolated { self?.enteredBackground() }
        })
    }

    // MARK: Derived

    /// The model answering on this iPhone, or nil when none is downloaded.
    var activeModel: PhoneRules.CatalogModel? {
        PhoneRules.activeModel(chosen: chosenModelId, installed: installed)
    }

    var hasModel: Bool { activeModel != nil }

    /// This iPhone's memory, which decides what is recommended.
    var physicalMemory: UInt64 { ProcessInfo.processInfo.physicalMemory }

    /// The best model for this iPhone.
    var recommendedModel: PhoneRules.CatalogModel {
        PhoneRules.recommended(physicalMemory: physicalMemory)
    }

    func fit(_ model: PhoneRules.CatalogModel) -> PhoneRules.Fit {
        PhoneRules.fit(model, physicalMemory: physicalMemory)
    }

    var isDownloading: Bool { !downloads.isEmpty }

    var isEmpty: Bool { chat.messages.isEmpty }

    var isLoadingModel: Bool {
        if case .loading = loadState { return true }
        return false
    }

    /// Space used by the downloaded models.
    var usedBytes: Int64 {
        PhoneRules.catalog.filter { installed.contains($0.id) }.reduce(0) { $0 + $1.bytes }
    }

    // MARK: Models

    func choose(_ id: String) {
        guard PhoneRules.model(id) != nil else { return }
        chosenModelId = id
        UserDefaults.standard.set(id, forKey: Keys.model)
        Haptics.selection()
    }

    func download(_ model: PhoneRules.CatalogModel) {
        let free = PhoneBrain.freeSpace()
        guard PhoneRules.fitsOnDisk(modelBytes: model.bytes, free: free) else {
            downloadErrors[model.id] = PhoneRules.Words.notEnoughSpace(Format.bytes(model.bytes))
            return
        }
        downloadErrors[model.id] = nil
        downloads[model.id] = PhoneDownloads.Progress(received: 0, total: model.bytes)
        downloader.start(model)
    }

    func cancelDownload(_ id: String) {
        downloader.cancel(id)
        downloads[id] = nil
    }

    func deleteModel(_ id: String) {
        guard let model = PhoneRules.model(id) else { return }
        let wasActive = activeModel?.id == id
        if wasActive {
            stop()
            Task { await engine.unload() }
            loadState = .idle
        }
        try? FileManager.default.removeItem(at: PhoneDownloads.fileURL(for: model))
        installed = PhoneDownloads.installed()
        app?.showToast("\(model.name) deleted from this iPhone", icon: "trash")
    }

    private func receive(_ event: PhoneDownloads.Event) {
        switch event {
        case .progress(let id, let progress):
            downloads[id] = progress
        case .finished(let id):
            downloads[id] = nil
            downloadErrors[id] = nil
            installed = PhoneDownloads.installed()
            if let model = PhoneRules.model(id) {
                if PhoneRules.model(chosenModelId).map({ !installed.contains($0.id) }) ?? true {
                    chosenModelId = id
                    UserDefaults.standard.set(id, forKey: Keys.model)
                }
                Haptics.success()
                app?.showToast("\(model.name) is ready on this iPhone", icon: "iphone")
                app?.phoneModelArrived()
            }
        case .failed(let id, let message):
            downloads[id] = nil
            downloadErrors[id] = message
        case .cancelled(let id):
            downloads[id] = nil
        }
    }

    static func freeSpace() -> Int64 {
        let home = URL(fileURLWithPath: NSHomeDirectory())
        let values = try? home.resourceValues(forKeys: [.volumeAvailableCapacityForImportantUsageKey])
        return values?.volumeAvailableCapacityForImportantUsage ?? 0
    }

    // MARK: Chats

    /// A new, empty chat on this iPhone (with the PC chat's unsent words, when switching).
    func newChat(draft carried: String = "") {
        if isGenerating { stop() }
        chat = PhoneChat()
        draft = carried
        viewID = UUID()
    }

    func open(_ id: String) {
        guard chat.id != id || isEmpty else { return }
        if isGenerating { stop() }
        guard let found = chats.first(where: { $0.id == id }) else { return }
        chat = found
        draft = ""
        viewID = UUID()
    }

    func delete(_ id: String) {
        if chat.id == id {
            if isGenerating { stop() }
            chat = PhoneChat()
            viewID = UUID()
        }
        chats.removeAll { $0.id == id }
        store.delete(id)
        app?.showToast("Chat deleted", icon: "trash")
    }

    func rename(_ id: String, to title: String) {
        let trimmed = title.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty, let index = chats.firstIndex(where: { $0.id == id }) else { return }
        chats[index].title = trimmed
        store.save(chats[index])
        if chat.id == id {
            chat.title = trimmed
        }
    }

    // MARK: Sending

    func send() {
        let text = draft.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !text.isEmpty, !isGenerating, let model = activeModel else { return }
        draft = ""
        if chat.messages.isEmpty {
            chat.title = PhoneRules.title(from: text)
            chat.createdAt = Date()
        }
        chat.messages.append(PhoneMessage(role: .user, content: text))
        answer(with: model)
    }

    /// Writes the newest reply again.
    func retry() {
        guard !isGenerating, let model = activeModel else { return }
        if chat.messages.last?.role == .assistant {
            chat.messages.removeLast()
        }
        guard chat.messages.last?.role == .user else { return }
        answer(with: model)
    }

    func stop() {
        engine.cancel()
    }

    private func answer(with model: PhoneRules.CatalogModel) {
        var reply = PhoneMessage(role: .assistant, content: "", modelName: model.name)
        reply.pending = true
        chat.messages.append(reply)
        chat.updatedAt = Date()
        remember()
        isGenerating = true
        lastSequence = 0
        let replyId = reply.id
        let chatId = chat.id
        let turns = chat.messages.dropLast().map { message in
            PhoneRules.Turn(role: message.role == .user ? .user : .assistant, text: message.content)
        }.filter { !$0.text.isEmpty }
        let thinking = think
        let system = PhoneRules.systemPrompt(name: app?.userName ?? "")
        replyTask = Task { [weak self] in
            guard let self else { return }
            do {
                if loadState != .ready(model.id) {
                    loadState = .loading(model.id)
                    try await engine.load(
                        id: model.id,
                        path: PhoneDownloads.fileURL(for: model).path,
                        contextTokens: model.contextTokens,
                        name: model.name,
                        bytes: model.bytes
                    )
                    loadState = .ready(model.id)
                }
                let result = try await engine.reply(format: model.format, system: system, turns: Array(turns), think: thinking) { sequence, text in
                    Task { @MainActor [weak self] in
                        self?.show(sequence: sequence, text: text, replyId: replyId, chatId: chatId, thinking: thinking)
                    }
                }
                finish(replyId: replyId, chatId: chatId) { message in
                    message.stats = PhoneRules.speed(tokens: result.tokens, seconds: result.seconds)
                    if result.cancelled {
                        message.note = UIApplication.shared.applicationState == .background ? PhoneRules.Words.background : "Stopped."
                    } else if result.cutShort {
                        message.note = PhoneRules.Words.cutShort
                    }
                }
            } catch {
                if case .loading = loadState { loadState = .idle }
                let text = (error as? LocalizedError)?.errorDescription ?? "Something went wrong on this iPhone. Please try again."
                finish(replyId: replyId, chatId: chatId) { message in
                    message.note = text
                    message.failed = true
                }
            }
        }
    }

    private func show(sequence: Int, text: String, replyId: String, chatId: String, thinking: Bool) {
        guard sequence > lastSequence else { return }
        lastSequence = sequence
        let parts = PhoneRules.split(text, startsThinking: thinking)
        update(replyId: replyId, chatId: chatId) { message in
            message.reasoning = parts.reasoning
            message.content = parts.answer
        }
    }

    private func finish(replyId: String, chatId: String, change: @escaping (inout PhoneMessage) -> Void) {
        // Let the last streamed text land first.
        Task { @MainActor [weak self] in
            guard let self else { return }
            update(replyId: replyId, chatId: chatId) { message in
                message.pending = false
                change(&message)
            }
            isGenerating = false
            replyTask = nil
            if chat.id == chatId {
                chat.updatedAt = Date()
            }
            remember()
            if let index = chats.firstIndex(where: { $0.id == chatId }) {
                store.save(chats[index])
            }
        }
    }

    private func update(replyId: String, chatId: String, change: (inout PhoneMessage) -> Void) {
        if chat.id == chatId, let index = chat.messages.firstIndex(where: { $0.id == replyId }) {
            change(&chat.messages[index])
        } else if let chatIndex = chats.firstIndex(where: { $0.id == chatId }),
                  let index = chats[chatIndex].messages.firstIndex(where: { $0.id == replyId }) {
            change(&chats[chatIndex].messages[index])
        }
    }

    /// Puts the chat on screen into the list (newest first) and saves it.
    private func remember() {
        guard !chat.messages.isEmpty else { return }
        chats.removeAll { $0.id == chat.id }
        chats.insert(chat, at: 0)
        store.save(chat)
    }

    // MARK: Lifecycle

    private func memoryWarning() {
        guard !isGenerating else { return }
        loadState = .idle
        Task { await engine.unload() }
    }

    private func enteredBackground() {
        // iOS doesn't let an app use the graphics chip in the background.
        if isGenerating {
            stop()
        }
    }
}
