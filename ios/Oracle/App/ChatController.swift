import Foundation
import Observation
import UIKit

/// State of the chat on screen: its messages, the draft, and the live reply stream.
@MainActor
@Observable
final class ChatController {
    /// Identifies this controller's screen, so scroll position and expanded sections reset when
    /// another chat opens (an object's address can be reused once it is freed).
    let viewID = UUID()
    private(set) var chatId: String? = nil
    var title = ""
    var starred = false
    private(set) var messages: [ChatMessage] = []
    private(set) var isLoading = false
    private(set) var loadError: String? = nil
    private(set) var isGenerating = false
    private(set) var isSending = false

    var draft = ""
    var attachments: [ImageAttachment] = []

    @ObservationIgnored weak var app: AppModel?
    @ObservationIgnored private var streamTask: Task<Void, Never>? = nil
    @ObservationIgnored private var isDetached = false
    /// Text arrived on the current stream (so VoiceOver can be told when the reply is finished).
    @ObservationIgnored private var streamedText = false
    /// Counts the replies asked for from this screen. A chat that was fetched before the latest
    /// one was asked for is out of date and must not replace what is on screen.
    @ObservationIgnored private var replyCount = 0
    /// A fetched chat was set aside because a message was being sent: fetch it again afterwards.
    @ObservationIgnored private var reloadAfterSend = false

    /// The reply that is being written out letter by letter: the part of it that is on screen.
    /// nil when every message is shown in full.
    private(set) var typed: TypedReply? = nil
    @ObservationIgnored private var contentReveal = Reveal(text: "", now: 0)
    @ObservationIgnored private var reasoningReveal = Reveal(text: "", now: 0)
    @ObservationIgnored private var typingTask: Task<Void, Never>? = nil
    @ObservationIgnored private var lastTick = 0.0
    /// Stop was pressed: what arrives from now on is shown at once.
    @ObservationIgnored private var showAtOnce = false
    /// "Reply finished" is said when the reply is on screen in full.
    @ObservationIgnored private var announceWhenShown = false

    init(chatId: String? = nil) {
        self.chatId = chatId
        self.isLoading = chatId != nil
    }

    // MARK: Derived state

    /// A brand-new chat with nothing in it yet (shows the greeting).
    var isEmpty: Bool { chatId == nil && messages.isEmpty }

    var displayTitle: String {
        let trimmed = title.trimmingCharacters(in: .whitespacesAndNewlines)
        return trimmed.isEmpty ? "New chat" : trimmed
    }

    var canSend: Bool {
        if isSending || isGenerating { return false }
        let hasText = !draft.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
        return hasText || !attachments.isEmpty
    }

    /// The messages as they are on screen: of a reply that is being written out letter by letter,
    /// the part shown so far. It counts as still being written until all of it is there.
    var visibleMessages: [ChatMessage] {
        guard let typed, let index = messages.lastIndex(where: { $0.id == typed.id }) else { return messages }
        var list = messages
        list[index].content = typed.content
        list[index].reasoning = typed.reasoning
        list[index].pending = true
        return list
    }

    /// Changes whenever the visible end of the conversation grows (used for auto-scroll).
    var tailLength: Int {
        guard let last = messages.last else { return 0 }
        if let typed, typed.id == last.id {
            return typed.content.utf8.count + typed.reasoning.utf8.count + messages.count
        }
        return last.content.utf8.count + last.reasoning.utf8.count + messages.count
    }

    var lastAssistantId: String? {
        guard let last = messages.last, !last.isUser else { return nil }
        return last.id
    }

    // MARK: Loading

    /// Loads the chat from the PC; resumes the live stream if a reply is still being written.
    func load() async {
        guard let chatId, let api = app?.api else { return }
        if messages.isEmpty {
            isLoading = true
        }
        loadError = nil
        let repliesBefore = replyCount
        do {
            let chat = try await api.get(Chat.self, "/api/chats/\(chatId)")
            if isDetached { return }
            isLoading = false
            if isSending {
                // A message is being sent: the screen is newer than this answer.
                reloadAfterSend = true
                return
            }
            if replyCount != repliesBefore {
                // A reply was asked for while this was on its way: fetch the chat as it is now.
                await load()
                return
            }
            apply(chat)
            let inProgress = chat.generating || chat.messages.contains(where: { $0.pending })
            if inProgress {
                startStream()
            } else {
                // The PC says no reply is being written: stop listening for one.
                streamTask?.cancel()
                streamTask = nil
                isGenerating = false
            }
        } catch {
            if isDetached { return }
            isLoading = false
            loadError = app?.report(error, toast: !messages.isEmpty)
        }
    }

    private func apply(_ chat: Chat) {
        showAll()
        title = chat.title
        starred = chat.starred
        messages = chat.messages.filter { $0.role != "system" }
        isGenerating = chat.generating || messages.contains(where: { $0.pending })
    }

    /// Keeps the title and star in sync with the chat list.
    func syncSummary(from list: [ChatSummary]) {
        guard let chatId, let summary = list.first(where: { $0.id == chatId }) else { return }
        if title != summary.title && !summary.title.isEmpty {
            title = summary.title
        }
        if starred != summary.starred {
            starred = summary.starred
        }
    }

    /// Called when the app returns to the foreground.
    func resume() {
        guard chatId != nil, !isDetached, !isSending else { return }
        Task { await load() }
    }

    /// The chat on screen was chosen again in the chat list: fetch it again, so a reply that
    /// arrived incomplete is put right. Not while a reply is being written (the stream is live).
    func reloadIfIdle() {
        guard !isGenerating, !isLoading else { return }
        resume()
    }

    /// Stops listening (the reply keeps being written on the PC).
    func detach() {
        isDetached = true
        showAll()
        streamTask?.cancel()
        streamTask = nil
    }

    // MARK: Sending

    func send() async {
        guard canSend, let app, let api = app.api else { return }
        let text = draft.trimmingCharacters(in: .whitespacesAndNewlines)
        let pickedImages = attachments
        let images = pickedImages.map { $0.dataURL }
        let savedDraft = draft

        isSending = true
        draft = ""
        attachments = []
        Haptics.send()

        let local = ChatMessage.localUser(text: text, images: images)
        messages.append(local)

        var createdHere = false
        do {
            if chatId == nil {
                let created = try await api.send(Chat.self, "POST", "/api/chats", body: NewChatRequest(title: "", systemPrompt: ""))
                chatId = created.id
                title = created.title
                createdHere = true
                app.didCreateChat(created)
            }
            guard let chatId else { throw APIError.invalidResponse }
            let response = try await api.send(
                SendResponse.self, "POST", "/api/chats/\(chatId)/send",
                body: SendRequest(content: text, images: images)
            )
            if let saved = response.message, let index = messages.firstIndex(where: { $0.id == local.id }) {
                messages[index] = saved
            }
            if !response.assistantId.isEmpty && !messages.contains(where: { $0.id == response.assistantId }) {
                messages.append(ChatMessage.pendingAssistant(id: response.assistantId, modelName: app.currentModelName))
            }
            replyCount += 1
            isSending = false
            startStream()
            Task { await app.refreshChats() }
        } catch {
            messages.removeAll { $0.id == local.id }
            if createdHere, let orphan = chatId {
                // The chat was made for this message only: go back to the greeting and remove
                // the empty chat, instead of leaving a blank screen and an empty "New chat".
                chatId = nil
                title = ""
                app.discardChat(orphan)
            }
            if draft.isEmpty {
                draft = savedDraft
                attachments = pickedImages
            }
            isSending = false
            app.report(error)
        }
        if reloadAfterSend {
            reloadAfterSend = false
            Task { await load() }
        }
    }

    func stop() async {
        guard let chatId, let app, let api = app.api else { return }
        // What has arrived is shown right away, and so is what still arrives.
        showAtOnce = true
        showAll()
        do {
            try await api.call("POST", "/api/chats/\(chatId)/stop")
        } catch {
            showAtOnce = false
            app.report(error)
        }
    }

    /// Writes the last reply again.
    func retry() async {
        guard let chatId, let app, let api = app.api, !isGenerating, !isSending else { return }
        do {
            let response = try await api.send(RegenerateResponse.self, "POST", "/api/chats/\(chatId)/regenerate", body: EmptyBody())
            showAll()
            if let last = messages.last, !last.isUser {
                messages.removeLast()
            }
            if !response.assistantId.isEmpty {
                messages.append(ChatMessage.pendingAssistant(id: response.assistantId, modelName: app.currentModelName))
            }
            replyCount += 1
            Haptics.send()
            startStream()
        } catch {
            app.report(error)
        }
    }

    func copy(_ message: ChatMessage) {
        UIPasteboard.general.string = message.content
        app?.showToast("Copied", icon: "doc.on.doc")
    }

    // MARK: Streaming

    /// Follows GET /api/chats/{id}/stream until the reply is done. Reconnects with backoff after
    /// network trouble; the server resumes with a fresh snapshot.
    private func startStream() {
        guard let chatId, let api = app?.api, !isDetached else { return }
        streamTask?.cancel()
        isGenerating = true
        streamedText = false
        showAtOnce = false
        let path = "/api/chats/\(chatId)/stream"
        streamTask = Task { [weak self] in
            var attempt = 0
            while !Task.isCancelled {
                var finished = false
                do {
                    for try await payload in api.events(path) {
                        guard let self else { return }
                        guard let data = payload.data(using: .utf8),
                              let event = try? JSON.decode(StreamEvent.self, from: data) else { continue }
                        // Only an event the app understands counts as a working connection, so
                        // a stream that sends nothing usable is retried ever more slowly.
                        attempt = 0
                        if self.handle(event) {
                            finished = true
                            break
                        }
                    }
                } catch APIError.unauthorized {
                    self?.app?.handleUnauthorized()
                    return
                } catch let error as APIError where (400..<500).contains(error.statusCode ?? 0) {
                    // The PC refused (e.g. 404: the chat was deleted elsewhere). Trying again
                    // won't help, so stop here instead of retrying forever.
                    self?.streamRejected(error)
                    return
                } catch {
                    // Network trouble: reconnect below.
                }
                if Task.isCancelled { return }
                if finished {
                    self?.streamFinished()
                    return
                }
                attempt += 1
                let delay = min(8.0, 0.5 * pow(2.0, Double(min(attempt, 4))))
                try? await Task.sleep(nanoseconds: UInt64(delay * 1_000_000_000))
            }
        }
    }

    /// Applies one stream event. Returns true when nothing more will come for this reply.
    private func handle(_ event: StreamEvent) -> Bool {
        switch event.type {
        case "snapshot":
            guard let message = event.message else { return false }
            // What the PC has so far is shown at once; only what comes after it is typed out.
            showAll()
            upsert(message)
            isGenerating = message.pending
            return !message.pending
        case "delta":
            let index = streamingIndex(for: event.messageId)
            beginTyping(messages[index])
            if !event.content.isEmpty {
                messages[index].content += event.content
                streamedText = true
            }
            if !event.reasoning.isEmpty {
                messages[index].reasoning += event.reasoning
            }
            isGenerating = true
            return false
        case "done":
            if let message = event.message {
                settleTyping(for: message)
                upsert(message)
            } else {
                finishPending(id: event.messageId, error: "")
            }
            return true
        case "error":
            if let message = event.message {
                settleTyping(for: message)
                upsert(message)
            } else {
                let text = event.error.isEmpty ? "Something went wrong while writing the reply." : event.error
                finishPending(id: event.messageId, error: text)
            }
            return true
        case "idle":
            // No reply is being written (any more). It ended before this connection was made:
            // right after it was asked for (no model chosen, llama.cpp stopped) or while the
            // phone was reconnecting. The event carries the PC's copy of the last reply, which
            // has the whole text, or the reason it failed.
            showAll()
            if let message = event.message, !message.isUser {
                upsert(message)
            }
            finishPending(id: "", error: "")
            return true
        default:
            return false
        }
    }

    /// The reply is complete (the final message came with the "done" event). Refresh the chat
    /// list so a title the PC just gave this chat shows up.
    private func streamFinished() {
        isGenerating = false
        streamTask = nil
        showAtOnce = false
        if typed == nil {
            announceFinishedReply()
        } else {
            announceWhenShown = true
        }
        guard let app else { return }
        Task { await app.refreshChats() }
    }

    /// The stream was refused with a 4xx answer: end the reply with a plain explanation.
    private func streamRejected(_ error: APIError) {
        let text: String
        if error.statusCode == 404 {
            text = "This chat isn't on your PC anymore. It may have been deleted on another device."
        } else {
            text = error.errorDescription ?? "Something went wrong while writing the reply."
        }
        finishPending(id: "", error: text)
        streamTask = nil
    }

    /// Tells VoiceOver that the reply it was hearing about is complete (the web app uses a live
    /// region for the same thing). Silent when VoiceOver is off.
    private func announceFinishedReply() {
        guard streamedText, let last = messages.last, !last.isUser else { return }
        streamedText = false
        let note: String
        if last.wasStopped {
            note = "Reply stopped"
        } else if !last.error.isEmpty {
            note = "The reply couldn't be finished"
        } else {
            note = "Reply finished"
        }
        UIAccessibility.post(notification: .announcement, argument: note)
    }

    // MARK: Writing a reply out letter by letter

    private static var nowMs: Double { ProcessInfo.processInfo.systemUptime * 1000 }

    /// With "Reduce Motion" on, after Stop, or while the app isn't in front, text shows as it arrives.
    private var typesOut: Bool {
        !showAtOnce && !UIAccessibility.isReduceMotionEnabled && UIApplication.shared.applicationState == .active
    }

    /// Text is about to be added to `message`: from here on it is written out letter by letter.
    /// What it holds now is on screen already.
    private func beginTyping(_ message: ChatMessage) {
        if let typed, typed.id == message.id { return }
        showAll()
        guard typesOut else { return }
        let now = ChatController.nowMs
        contentReveal = Reveal(text: message.content, now: now)
        reasoningReveal = Reveal(text: message.reasoning, now: now)
        typed = TypedReply(id: message.id, content: message.content, reasoning: message.reasoning)
        lastTick = now
        typingTask = Task { [weak self] in
            while !Task.isCancelled {
                try? await Task.sleep(nanoseconds: 16_000_000)
                if Task.isCancelled { return }
                guard let self, self.typeOn() else { return }
            }
        }
    }

    /// One frame. Returns false when there is nothing left to write out.
    private func typeOn() -> Bool {
        guard let typed, let message = messages.last(where: { $0.id == typed.id }) else {
            showAll()
            return false
        }
        let now = ChatController.nowMs
        // A late frame (the app was away or busy) is not replayed.
        if now - lastTick > Typewriter.stallMs || !typesOut {
            showAll()
            return false
        }
        lastTick = now
        let ended = !message.pending
        contentReveal.step(message.content, now: now, ended: ended)
        // The thinking ends when the answer begins.
        reasoningReveal.step(message.reasoning, now: now, ended: ended || !message.content.isEmpty)
        if ended && contentReveal.isComplete(message.content) && reasoningReveal.isComplete(message.reasoning) {
            showAll()
            return false
        }
        let content = contentReveal.visible(message.content)
        let reasoning = reasoningReveal.visible(message.reasoning)
        if content.utf8.count != typed.content.utf8.count || reasoning.utf8.count != typed.reasoning.utf8.count {
            self.typed = TypedReply(id: typed.id, content: content, reasoning: reasoning)
        }
        return true
    }

    /// Everything that has arrived is on screen from now on.
    private func showAll() {
        typingTask?.cancel()
        typingTask = nil
        if typed != nil {
            typed = nil
        }
        if announceWhenShown {
            announceWhenShown = false
            announceFinishedReply()
        }
    }

    /// The reply's final text is about to replace it. When that text is what is being written
    /// out plus more, the rest follows quickly; a reply that was stopped, or whose text differs,
    /// is shown at once.
    private func settleTyping(for final: ChatMessage) {
        guard let typed else { return }
        let follows = final.id == typed.id && !final.wasStopped
            && final.content.hasPrefix(typed.content) && final.reasoning.hasPrefix(typed.reasoning)
        if !follows {
            showAll()
        }
    }

    private func upsert(_ message: ChatMessage) {
        if let index = messages.firstIndex(where: { $0.id == message.id }) {
            messages[index] = message
        } else if let index = messages.lastIndex(where: { $0.pending && !$0.isUser }), message.role == "assistant" {
            messages[index] = message
        } else {
            messages.append(message)
        }
    }

    /// The index of the message a delta belongs to (creating a placeholder if needed).
    private func streamingIndex(for id: String) -> Int {
        if !id.isEmpty, let index = messages.firstIndex(where: { $0.id == id }) {
            return index
        }
        if id.isEmpty, let index = messages.lastIndex(where: { $0.pending && !$0.isUser }) {
            return index
        }
        let placeholderID = id.isEmpty ? "pending-" + UUID().uuidString : id
        messages.append(ChatMessage.pendingAssistant(id: placeholderID, modelName: app?.currentModelName ?? ""))
        return messages.count - 1
    }

    private func finishPending(id: String, error: String) {
        for index in messages.indices where messages[index].pending {
            if id.isEmpty || messages[index].id == id {
                messages[index].pending = false
                if !error.isEmpty {
                    messages[index].error = error
                }
            }
        }
        isGenerating = false
    }
}

/// The part of a reply that is on screen while it is written out letter by letter.
struct TypedReply: Equatable {
    let id: String
    let content: String
    let reasoning: String
}
