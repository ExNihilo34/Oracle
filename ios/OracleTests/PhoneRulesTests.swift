import XCTest
@testable import Oracle

/// Offline mode: the model list, which brain answers, prompts, thinking, and the engine itself
/// (with a tiny model when CI provides one).
final class PhoneRulesTests: XCTestCase {
    // MARK: Models

    func testCatalogIsSizedForAnEightGigabyteIPhone() {
        XCTAssertFalse(PhoneRules.catalog.isEmpty)
        XCTAssertEqual(PhoneRules.catalog.filter(\.recommended).count, 1)
        XCTAssertEqual(PhoneRules.recommended.id, "qwen3.5-4b-q4km")
        for model in PhoneRules.catalog {
            // An app on an 8 GB iPhone gets roughly half of it: model plus headroom stays under 4 GB.
            XCTAssertLessThan(model.bytes + PhoneRules.memoryHeadroom, 4_000_000_000, model.name)
            XCTAssertEqual(model.url.scheme, "https", model.name)
            XCTAssertTrue(model.url.lastPathComponent == model.file, model.name)
            XCTAssertTrue(model.file.hasSuffix(".gguf"), model.name)
            XCTAssertEqual(Set(PhoneRules.catalog.map(\.id)).count, PhoneRules.catalog.count)
        }
    }

    func testActiveModelPrefersTheChosenOneWhenDownloaded() {
        let big = "qwen3.5-4b-q4km"
        let small = "qwen3.5-2b-q4km"
        XCTAssertNil(PhoneRules.activeModel(chosen: big, installed: []))
        XCTAssertEqual(PhoneRules.activeModel(chosen: big, installed: [small])?.id, small)
        XCTAssertEqual(PhoneRules.activeModel(chosen: big, installed: [small, big])?.id, big)
        XCTAssertEqual(PhoneRules.activeModel(chosen: small, installed: [small, big])?.id, small)
        XCTAssertEqual(PhoneRules.activeModel(chosen: "gone", installed: [small, big])?.id, big)
    }

    func testMemoryAndDiskChecks() {
        let model = PhoneRules.recommended
        XCTAssertTrue(PhoneRules.fitsInMemory(modelBytes: model.bytes, available: 0), "unknown never refuses")
        XCTAssertFalse(PhoneRules.fitsInMemory(modelBytes: model.bytes, available: model.bytes))
        XCTAssertTrue(PhoneRules.fitsInMemory(modelBytes: model.bytes, available: 5_000_000_000))
        XCTAssertFalse(PhoneRules.fitsOnDisk(modelBytes: model.bytes, free: 3_000_000_000))
        XCTAssertTrue(PhoneRules.fitsOnDisk(modelBytes: model.bytes, free: 10_000_000_000))
    }

    func testDownloadedFileMustBeAWholeModel() {
        let gguf = Data("GGUF".utf8) + Data([3, 0, 0, 0])
        XCTAssertTrue(PhoneRules.looksComplete(header: gguf, size: 1000, expected: 1000))
        XCTAssertTrue(PhoneRules.looksComplete(header: gguf, size: 950, expected: 1000))
        XCTAssertFalse(PhoneRules.looksComplete(header: gguf, size: 500, expected: 1000))
        XCTAssertFalse(PhoneRules.looksComplete(header: Data("<!DOCTYPE".utf8), size: 1000, expected: 1000))
        XCTAssertFalse(PhoneRules.looksComplete(header: Data(), size: 1000, expected: 1000))
    }

    // MARK: Which brain answers

    func testAutomaticWaitsAFewSecondsBeforeUsingThePhone() {
        XCTAssertFalse(PhoneRules.usePhone(mode: .automatic, pcOutFor: nil, hasModel: true))
        XCTAssertFalse(PhoneRules.usePhone(mode: .automatic, pcOutFor: 2, hasModel: true))
        XCTAssertTrue(PhoneRules.usePhone(mode: .automatic, pcOutFor: PhoneRules.switchAfter, hasModel: true))
        XCTAssertFalse(PhoneRules.usePhone(mode: .automatic, pcOutFor: 60, hasModel: false))
    }

    func testAlwaysAndNeverModes() {
        XCTAssertTrue(PhoneRules.usePhone(mode: .phone, pcOutFor: nil, hasModel: true))
        XCTAssertFalse(PhoneRules.usePhone(mode: .phone, pcOutFor: nil, hasModel: false))
        XCTAssertFalse(PhoneRules.usePhone(mode: .pc, pcOutFor: 600, hasModel: true))
    }

    // MARK: Prompts

    func testChatMLPromptAnswersAtOnceUnlessThinking() {
        let turns = [
            PhoneRules.Turn(role: .user, text: "Hi"),
            PhoneRules.Turn(role: .assistant, text: "Hello!"),
            PhoneRules.Turn(role: .user, text: "2+2?"),
        ]
        let quick = PhoneRules.prompt(format: .chatml, system: "Be brief.", turns: turns, think: false)
        XCTAssertEqual(quick, """
        <|im_start|>system
        Be brief.<|im_end|>
        <|im_start|>user
        Hi<|im_end|>
        <|im_start|>assistant
        Hello!<|im_end|>
        <|im_start|>user
        2+2?<|im_end|>
        <|im_start|>assistant
        <think>

        </think>


        """)
        let slow = PhoneRules.prompt(format: .chatml, system: "S", turns: turns, think: true)
        XCTAssertTrue(slow.hasSuffix("<|im_start|>assistant\n<think>\n"))
    }

    func testSystemPromptSaysWhereOracleRuns() {
        let date = DateComponents(calendar: Calendar(identifier: .gregorian), year: 2026, month: 12, day: 9).date!
        let text = PhoneRules.systemPrompt(now: date, name: " Alex ")
        XCTAssertTrue(text.contains("iPhone"))
        XCTAssertTrue(text.contains("offline"))
        XCTAssertTrue(text.contains("December 9, 2026"))
        XCTAssertTrue(text.contains("The user's name is Alex."))
        XCTAssertFalse(PhoneRules.systemPrompt(now: date).contains("name is"))
    }

    func testFitDropsTheOldestTurnsFirst() {
        let turns = (1...6).map { index in
            PhoneRules.Turn(role: index % 2 == 1 ? .user : .assistant, text: String(repeating: "x", count: 10))
        }
        let count: ([PhoneRules.Turn]) -> Int = { kept in kept.reduce(0) { $0 + $1.text.count } }
        XCTAssertEqual(PhoneRules.fit(turns, budget: 100, count: count)?.count, 6)
        let kept = PhoneRules.fit(turns, budget: 35, count: count)
        // 3 turns fit, but a conversation starts with the user: the leading reply goes too.
        XCTAssertEqual(kept?.count, 2)
        XCTAssertEqual(kept?.first?.role, .user)
        XCTAssertEqual(kept?.last, turns.last)
        XCTAssertNil(PhoneRules.fit(turns, budget: 5, count: count))
    }

    // MARK: Replies

    func testSplitKeepsThinkingApartFromTheAnswer() {
        XCTAssertEqual(PhoneRules.split("Hello", startsThinking: false), PhoneRules.Split(answer: "Hello"))
        XCTAssertEqual(PhoneRules.split("Let me see", startsThinking: true),
                       PhoneRules.Split(reasoning: "Let me see", answer: "", thinking: true))
        XCTAssertEqual(PhoneRules.split("Let me see</thi", startsThinking: true),
                       PhoneRules.Split(reasoning: "Let me see", answer: "", thinking: true))
        XCTAssertEqual(PhoneRules.split("Let me see\n</think>\n\nIt's 4.", startsThinking: true),
                       PhoneRules.Split(reasoning: "Let me see", answer: "It's 4.", thinking: false))
        // A model that opens a thinking block by itself.
        XCTAssertEqual(PhoneRules.split("<think>\nhm</think>Yes", startsThinking: false),
                       PhoneRules.Split(reasoning: "hm", answer: "Yes", thinking: false))
        XCTAssertEqual(PhoneRules.split("<th", startsThinking: false), PhoneRules.Split())
        // An empty thinking block (think off, written by the prompt) leaves only the answer.
        XCTAssertEqual(PhoneRules.split("\n\nSure.", startsThinking: false), PhoneRules.Split(answer: "Sure."))
    }

    func testTitleAndSpeed() {
        XCTAssertEqual(PhoneRules.title(from: "  What is a black hole?\nMore"), "What is a black hole?")
        XCTAssertEqual(PhoneRules.title(from: "   "), "New chat")
        let long = PhoneRules.title(from: "Please explain the difference between a virus and a bacterium in simple words")
        XCTAssertTrue(long.hasSuffix("…"))
        XCTAssertLessThanOrEqual(long.count, 49)
        XCTAssertEqual(PhoneRules.speed(tokens: 92, seconds: 5), "18.4 tokens/s")
        XCTAssertEqual(PhoneRules.speed(tokens: 0, seconds: 5), "")
    }

    func testUTF8AssemblerWaitsForWholeCharacters() {
        var assembler = UTF8Assembler()
        let heart = Array("é❤️".utf8)
        XCTAssertEqual(assembler.add([heart[0]]), "")
        XCTAssertEqual(assembler.add([heart[1], heart[2]]), "é")
        XCTAssertEqual(assembler.add(Array(heart[3...])), "❤️")
        XCTAssertEqual(assembler.add(Array("ok".utf8)), "ok")
        XCTAssertEqual(assembler.add([0xF0, 0x9F]), "")
        XCTAssertFalse(assembler.flush().isEmpty, "an unfinished character is shown as it is at the end")
    }

    // MARK: Chats on the iPhone

    func testStoreSavesAndShowsACutOffReplyAsStopped() throws {
        let folder = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: folder) }
        let store = PhoneStore(folder: folder)
        var chat = PhoneChat(title: "Test")
        chat.messages.append(PhoneMessage(role: .user, content: "Hi"))
        var reply = PhoneMessage(role: .assistant, content: "Hel", modelName: "Qwen 3.5 4B")
        reply.pending = true
        chat.messages.append(reply)
        store.save(chat)
        let loaded = store.loadAll()
        XCTAssertEqual(loaded.count, 1)
        XCTAssertEqual(loaded[0].title, "Test")
        XCTAssertFalse(loaded[0].messages[1].pending)
        XCTAssertEqual(loaded[0].messages[1].content, "Hel")
        store.delete(chat.id)
        XCTAssertTrue(store.loadAll().isEmpty)
        // A strange id never becomes a path outside the folder.
        store.delete("../../etc")
    }

    // MARK: The engine (needs a model file)

    /// Runs llama.cpp for real with a tiny model (CI downloads one: stories260K.gguf). Skipped
    /// when there is none.
    func testEngineWritesARealReplyAndReusesTheConversation() async throws {
        guard let path = ProcessInfo.processInfo.environment["ORACLE_TINY_GGUF"], !path.isEmpty,
              FileManager.default.fileExists(atPath: path) else {
            throw XCTSkip("No tiny model: set ORACLE_TINY_GGUF to a .gguf file to run the engine.")
        }
        let engine = LlamaEngine()
        try await engine.load(id: "tiny", path: path, contextTokens: 2048, name: "Tiny", bytes: 1_000_000)
        let loadedId = await engine.loadedModel()
        XCTAssertEqual(loadedId, "tiny")
        let first = [PhoneRules.Turn(role: .user, text: "Once upon a time")]
        let collected = Collected()
        let result = try await engine.reply(format: .chatml, system: "Tell a story.", turns: first, think: false, maxReply: 24) { sequence, text in
            collected.set(sequence, text)
        }
        XCTAssertGreaterThan(result.tokens, 0)
        XCTAssertFalse(result.cancelled)
        XCTAssertGreaterThan(collected.sequence, 0)

        // A second turn reads only what is new (or starts over when the model can't).
        let second = first + [PhoneRules.Turn(role: .assistant, text: collected.text), PhoneRules.Turn(role: .user, text: "And then?")]
        let again = try await engine.reply(format: .chatml, system: "Tell a story.", turns: second, think: false, maxReply: 16) { _, _ in }
        XCTAssertGreaterThan(again.tokens, 0)

        await engine.unload()
        let unloadedId = await engine.loadedModel()
        XCTAssertEqual(unloadedId, "")
        do {
            _ = try await engine.reply(format: .chatml, system: "S", turns: first, think: false) { _, _ in }
            XCTFail("A reply without a model must fail")
        } catch let error as LlamaEngine.EngineError {
            XCTAssertEqual(error, .notLoaded)
        }
    }
}

/// The newest text an engine update delivered (updates arrive on the engine's queue).
private final class Collected: @unchecked Sendable {
    private let lock = NSLock()
    private var latest = 0
    private var value = ""

    func set(_ sequence: Int, _ text: String) {
        lock.lock()
        if sequence > latest {
            latest = sequence
            value = text
        }
        lock.unlock()
    }

    var sequence: Int {
        lock.lock()
        defer { lock.unlock() }
        return latest
    }

    var text: String {
        lock.lock()
        defer { lock.unlock() }
        return value
    }
}

/// Recommendations from the iPhone's memory.
final class PhoneFitTests: XCTestCase {
    private let gb: UInt64 = 1_073_741_824

    func testEightGigabyteIPhoneGetsTheFourBillionModel() {
        XCTAssertEqual(PhoneRules.recommended(physicalMemory: 8 * gb).id, "qwen3.5-4b-q4km")
        for model in PhoneRules.catalog {
            XCTAssertEqual(PhoneRules.fit(model, physicalMemory: 8 * gb), .good, model.name)
        }
        XCTAssertEqual(PhoneRules.memoryText(8 * gb), "8 GB")
    }

    func testSmallerIPhonesGetSmallerModels() {
        let big = PhoneRules.model("qwen3.5-4b-q4km")!
        XCTAssertEqual(PhoneRules.fit(big, physicalMemory: 6 * gb), .tight)
        XCTAssertEqual(PhoneRules.recommended(physicalMemory: 6 * gb).id, "qwen3.5-2b-q4km")
        XCTAssertEqual(PhoneRules.fit(big, physicalMemory: 4 * gb), .tooBig)
        XCTAssertEqual(PhoneRules.recommended(physicalMemory: 2 * gb).id, "qwen3.5-0.8b-q8")
    }
}
