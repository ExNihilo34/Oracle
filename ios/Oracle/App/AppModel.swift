import Foundation
import Observation
import SwiftUI
import UIKit

enum ConnectionState: Equatable {
    case connecting
    case online
    case reconnecting
}

/// A chat named in a rename or delete prompt.
struct ChatRef: Identifiable, Equatable {
    let id: String
    let title: String
}

/// One line describing the server and model state (toolbar, sidebar, composer).
struct StatusSummary: Equatable {
    enum Tone: Equatable {
        case ready
        case busy
        case problem
        case idle
    }

    var text: String
    var tone: Tone
    var progress: Double? = nil
    /// Nothing the chat's title bar needs to add: the model is ready (or loads by itself when you
    /// send), or the composer / the reconnect banner already says it. The title then stays clean.
    var isQuiet = false

    var color: Color {
        switch tone {
        case .ready:
            return Theme.accent
        case .busy:
            return Theme.warning
        case .problem:
            return Theme.danger
        case .idle:
            return Theme.textTertiary
        }
    }
}

/// A group of chats in the sidebar (Starred, Today, Yesterday, ...).
struct ChatSection: Identifiable {
    let id: String
    let title: String
    let chats: [ChatSummary]
}

/// App-wide state: the connection to the PC, status, chats and models.
@MainActor
@Observable
final class AppModel {
    enum Phase: Equatable {
        case connect
        case main
    }

    private enum Keys {
        static let server = "serverAddress"
        static let deviceName = "deviceName"
        static let userName = "userName"
        static let token = "deviceToken"
    }

    // MARK: Session

    private(set) var phase: Phase = .connect
    private(set) var serverAddress = ""
    private(set) var deviceName = ""
    /// A message for the Connect screen, e.g. after the PC forgot this iPhone.
    var connectNotice: String? = nil

    // MARK: Server state

    private(set) var status: OracleStatus? = nil
    private(set) var connection: ConnectionState = .connecting
    private(set) var chats: [ChatSummary] = []
    private(set) var chatsLoaded = false
    private(set) var chatsError: String? = nil
    private(set) var models: [AIModel] = []
    private(set) var modelsLoaded = false
    /// Why the model list couldn't be loaded (shown with a "Try again" button).
    private(set) var modelsError: String? = nil
    private(set) var currentModelId = ""
    private(set) var userName = ""

    /// The chat on screen (a new, empty chat until the first message is sent).
    private(set) var chat: ChatController

    // MARK: Presentation

    var showSettings = false
    var showModelPicker = false
    var renaming: ChatRef? = nil
    var renameText = ""
    var deleting: ChatRef? = nil
    private(set) var toast: ToastMessage? = nil

    @ObservationIgnored private(set) var api: APIClient? = nil
    @ObservationIgnored private var started = false
    @ObservationIgnored private var eventsTask: Task<Void, Never>? = nil
    @ObservationIgnored private var pollTask: Task<Void, Never>? = nil
    @ObservationIgnored private var toastTask: Task<Void, Never>? = nil

    init() {
        chat = ChatController()
        let defaults = UserDefaults.standard
        serverAddress = defaults.string(forKey: Keys.server) ?? ""
        deviceName = defaults.string(forKey: Keys.deviceName) ?? ""
        userName = defaults.string(forKey: Keys.userName) ?? ""
        APIClient.forgetCookies()
        if let url = ServerAddress.normalize(serverAddress), let token = Keychain.read(Keys.token), !token.isEmpty {
            api = APIClient(baseURL: url, token: token)
            phase = .main
        }
        chat.app = self
    }

    // MARK: Lifecycle

    /// Starts the status stream, chat list polling and the first loads. Safe to call repeatedly.
    func start() {
        guard phase == .main, api != nil, !started else { return }
        started = true
        startEvents()
        startPolling()
        Task { await refreshChats() }
        Task { await loadModels() }
        Task { await loadSettings() }
    }

    /// Called when the app returns from the background: streams may have been cut off.
    func sceneBecameActive() {
        guard phase == .main, api != nil else { return }
        startEvents()
        Task { await refreshChats() }
        chat.resume()
    }

    private func startEvents() {
        eventsTask?.cancel()
        guard let api else { return }
        eventsTask = Task { [weak self] in
            var attempt = 0
            while !Task.isCancelled {
                do {
                    for try await payload in api.events("/api/events") {
                        guard let self else { return }
                        if self.receiveStatus(payload) {
                            attempt = 0
                        }
                    }
                } catch APIError.unauthorized {
                    self?.handleUnauthorized()
                    return
                } catch {
                    // Network trouble: fall through and reconnect with backoff.
                }
                if Task.isCancelled { return }
                self?.markReconnecting()
                attempt += 1
                let delay = min(10.0, 0.5 * pow(2.0, Double(min(attempt, 5))))
                try? await Task.sleep(nanoseconds: UInt64(delay * 1_000_000_000))
            }
        }
    }

    private func startPolling() {
        pollTask?.cancel()
        pollTask = Task { [weak self] in
            while !Task.isCancelled {
                try? await Task.sleep(nanoseconds: 20_000_000_000)
                if Task.isCancelled { return }
                await self?.refreshChats()
            }
        }
    }

    private func markReconnecting() {
        if connection != .reconnecting {
            connection = .reconnecting
        }
    }

    /// Takes one status event. Returns false for a payload the app can't read.
    private func receiveStatus(_ payload: String) -> Bool {
        guard let data = payload.data(using: .utf8),
              let decoded = try? JSON.decode(OracleStatus.self, from: data) else { return false }
        let previous = status
        status = decoded
        connection = .online
        // The PC decides which model is current. An empty id means none is chosen any more
        // (the current one was deleted on the PC), so it must clear the choice here too.
        currentModelId = decoded.model.id
        let modelChanged = previous?.model.id != decoded.model.id || previous?.model.state != decoded.model.state
        if modelChanged && modelsLoaded {
            Task { await loadModels() }
        }
        return true
    }

    // MARK: Pairing and signing out

    func pair(address: String, code: String) async throws {
        guard let url = ServerAddress.normalize(address) else { throw APIError.invalidAddress }
        let formatted = ServerAddress.formatCode(code)
        let client = APIClient(baseURL: url, token: nil)
        let name = UIDevice.current.name
        let body = PairRequest(code: formatted, name: name, kind: "app")
        let response = try await requestPairing(client: client, body: body)
        guard !response.token.isEmpty else { throw APIError.invalidResponse }

        Keychain.save(response.token, account: Keys.token)
        let finalName = response.device?.name ?? name
        let defaults = UserDefaults.standard
        defaults.set(url.absoluteString, forKey: Keys.server)
        defaults.set(finalName, forKey: Keys.deviceName)
        serverAddress = url.absoluteString
        deviceName = finalName
        api = APIClient(baseURL: url, token: response.token)
        connectNotice = nil
        Haptics.success()
        phase = .main
        start()
    }

    private func requestPairing(client: APIClient, body: PairRequest) async throws -> PairResponse {
        do {
            return try await client.send(PairResponse.self, "POST", "/api/pair", body: body)
        } catch APIError.unreachable {
            // The first request to a home-network address can fail while iOS asks for permission.
            try await Task.sleep(nanoseconds: 1_500_000_000)
            return try await client.send(PairResponse.self, "POST", "/api/pair", body: body)
        }
    }

    /// Signs out here and asks the PC to forget this iPhone. When the PC can't be reached it
    /// still lists the iPhone, so the Connect screen says how to remove it there.
    func signOut() async {
        var removedOnPC = true
        if let api {
            do {
                try await api.call("POST", "/api/logout", timeout: 10)
            } catch APIError.unauthorized {
                // The PC had already forgotten this iPhone.
            } catch {
                removedOnPC = false
            }
        }
        tearDown()
        Keychain.delete(Keys.token)
        APIClient.forgetCookies()
        connectNotice = removedOnPC ? nil : AppModel.signedOutOfflineNotice
        phase = .connect
    }

    static let signedOutOfflineNotice = "You're signed out on this iPhone, but your PC couldn't be reached, so it still lists this iPhone. To remove it, open Oracle on your PC → Settings → Connect iPhone."

    /// The PC no longer accepts our token: go back to the Connect screen.
    func handleUnauthorized() {
        guard phase == .main else { return }
        tearDown()
        Keychain.delete(Keys.token)
        APIClient.forgetCookies()
        connectNotice = APIError.unauthorized.errorDescription
        phase = .connect
    }

    private func tearDown() {
        eventsTask?.cancel()
        eventsTask = nil
        pollTask?.cancel()
        pollTask = nil
        chat.detach()
        api?.invalidate()
        api = nil
        started = false
        status = nil
        connection = .connecting
        chats = []
        chatsLoaded = false
        chatsError = nil
        models = []
        modelsLoaded = false
        modelsError = nil
        currentModelId = ""
        showSettings = false
        showModelPicker = false
        renaming = nil
        deleting = nil
        let fresh = ChatController()
        fresh.app = self
        chat = fresh
    }

    // MARK: Errors and toasts

    /// Shows a plain-English message for an error (or signs out on 401). Returns the message.
    @discardableResult
    func report(_ error: Error, toast showsToast: Bool = true) -> String? {
        if error is CancellationError { return nil }
        if let apiError = error as? APIError, apiError == .unauthorized {
            handleUnauthorized()
            return nil
        }
        let message = (error as? LocalizedError)?.errorDescription ?? "Something went wrong. Please try again."
        if showsToast {
            showToast(message, icon: "exclamationmark.circle", isError: true)
        }
        return message
    }

    func showToast(_ text: String, icon: String = "checkmark.circle", isError: Bool = false) {
        toast = ToastMessage(text: text, icon: icon, isError: isError)
        UIAccessibility.post(notification: .announcement, argument: text)
        toastTask?.cancel()
        toastTask = Task { [weak self] in
            try? await Task.sleep(nanoseconds: 4_000_000_000)
            if Task.isCancelled { return }
            self?.toast = nil
        }
    }

    func dismissToast() {
        toastTask?.cancel()
        toast = nil
    }

    // MARK: Chats

    func refreshChats() async {
        guard let api else { return }
        do {
            let list = try await api.get([ChatSummary].self, "/api/chats")
            chats = list
            chatsLoaded = true
            chatsError = nil
            chat.syncSummary(from: list)
        } catch {
            let message = report(error, toast: false)
            if !chatsLoaded {
                chatsError = message
            }
        }
    }

    /// "Try again" after the chat list failed to load: back to the loading placeholder first.
    func retryChats() async {
        chatsError = nil
        await refreshChats()
    }

    func newChat() {
        if chat.isEmpty { return }
        chat.detach()
        let fresh = ChatController()
        fresh.app = self
        chat = fresh
    }

    func openChat(_ id: String) {
        if chat.chatId == id {
            chat.reloadIfIdle()
            return
        }
        chat.detach()
        let controller = ChatController(chatId: id)
        controller.app = self
        if let summary = chats.first(where: { $0.id == id }) {
            controller.title = summary.title
            controller.starred = summary.starred
        }
        chat = controller
        Task { await controller.load() }
    }

    func didCreateChat(_ created: Chat) {
        if !chats.contains(where: { $0.id == created.id }) {
            chats.insert(ChatSummary(chat: created), at: 0)
        }
    }

    /// Removes a chat that was created for a first message that then couldn't be sent, so the
    /// list doesn't keep an empty "New chat" (here or on the PC).
    func discardChat(_ id: String) {
        chats.removeAll { $0.id == id }
        guard let api else { return }
        Task {
            try? await api.call("DELETE", "/api/chats/\(id)")
            await refreshChats()
        }
    }

    func setStarred(_ id: String, _ starred: Bool) async {
        guard let api else { return }
        do {
            let updated = try await api.send(Chat.self, "PATCH", "/api/chats/\(id)", body: ChatPatch(title: nil, starred: starred))
            if chat.chatId == id {
                chat.starred = updated.starred
            }
            Haptics.selection()
            await refreshChats()
        } catch {
            report(error)
        }
    }

    func beginRename(_ ref: ChatRef) {
        renameText = ref.title == "New chat" ? "" : ref.title
        renaming = ref
    }

    func rename(_ ref: ChatRef, to newTitle: String) {
        let title = newTitle.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !title.isEmpty, title != ref.title, let api else { return }
        Task {
            do {
                let updated = try await api.send(Chat.self, "PATCH", "/api/chats/\(ref.id)", body: ChatPatch(title: title, starred: nil))
                if chat.chatId == ref.id {
                    chat.title = updated.title
                }
                await refreshChats()
            } catch {
                report(error)
            }
        }
    }

    func delete(_ ref: ChatRef) {
        guard let api else { return }
        Task {
            do {
                try await api.call("DELETE", "/api/chats/\(ref.id)")
                chats.removeAll { $0.id == ref.id }
                if chat.chatId == ref.id {
                    chat.detach()
                    let fresh = ChatController()
                    fresh.app = self
                    chat = fresh
                }
                showToast("Chat deleted", icon: "trash")
                await refreshChats()
            } catch {
                report(error)
            }
        }
    }

    func chatSections(matching query: String) -> [ChatSection] {
        let needle = query.trimmingCharacters(in: .whitespacesAndNewlines)
        let filtered: [ChatSummary]
        if needle.isEmpty {
            filtered = chats
        } else {
            filtered = chats.filter { chat in
                chat.title.localizedCaseInsensitiveContains(needle) || chat.preview.localizedCaseInsensitiveContains(needle)
            }
        }

        var sections: [ChatSection] = []
        let starred = filtered.filter { $0.starred }
        if !starred.isEmpty {
            sections.append(ChatSection(id: "starred", title: "Starred", chats: starred))
        }

        let calendar = Calendar.current
        let today = calendar.startOfDay(for: Date())
        let yesterday = calendar.date(byAdding: .day, value: -1, to: today) ?? today
        let lastWeek = calendar.date(byAdding: .day, value: -7, to: today) ?? today
        let lastMonth = calendar.date(byAdding: .day, value: -30, to: today) ?? today
        var buckets: [[ChatSummary]] = [[], [], [], [], []]
        for chat in filtered where !chat.starred {
            let date = chat.updatedAt ?? Date.distantPast
            if date >= today {
                buckets[0].append(chat)
            } else if date >= yesterday {
                buckets[1].append(chat)
            } else if date >= lastWeek {
                buckets[2].append(chat)
            } else if date >= lastMonth {
                buckets[3].append(chat)
            } else {
                buckets[4].append(chat)
            }
        }
        let titles = ["Today", "Yesterday", "Previous 7 days", "Previous 30 days", "Older"]
        for index in 0..<titles.count where !buckets[index].isEmpty {
            sections.append(ChatSection(id: titles[index], title: titles[index], chats: buckets[index]))
        }
        return sections
    }

    // MARK: Models

    func loadModels() async {
        guard let api else { return }
        if models.isEmpty {
            // Back to the loading placeholder while trying again after an error.
            modelsError = nil
        }
        do {
            let response = try await api.get(ModelsResponse.self, "/api/models")
            models = response.models
            // Unconditional: an empty answer means no model is chosen on the PC (see receiveStatus).
            currentModelId = response.current
            modelsLoaded = true
            modelsError = nil
        } catch {
            modelsError = report(error, toast: false)
        }
    }

    /// The models as the lists show them. The list is only fetched now and then, while the status
    /// stream reports the current model live, so that model's row takes its state and loading
    /// progress from the status (otherwise its progress bar stands still while the model loads).
    var modelRows: [AIModel] {
        guard let live = status?.model, !live.id.isEmpty, !live.state.isEmpty else { return models }
        return models.map { model -> AIModel in
            guard model.id == live.id else { return model }
            var row = model
            row.state = live.state
            row.progress = live.progress
            return row
        }
    }

    func selectModel(_ model: AIModel) async {
        guard let api else { return }
        if model.id == currentModelId && (model.state == "loaded" || model.state == "loading") { return }
        do {
            try await api.call("POST", "/api/models/select", body: ModelIDRequest(id: model.id))
            currentModelId = model.id
            Haptics.selection()
            showToast("Switching to \(model.displayName)", icon: "arrow.triangle.2.circlepath")
            await loadModels()
        } catch {
            report(error)
        }
    }

    func unloadModel() async {
        guard let api else { return }
        do {
            try await api.call("POST", "/api/models/unload")
            showToast("Model unloaded. Your PC's graphics memory is free.", icon: "eject")
            await loadModels()
        } catch {
            report(error)
        }
    }

    private func loadSettings() async {
        guard let api else { return }
        if let settings = try? await api.get(OracleSettings.self, "/api/settings") {
            let name = settings.userName.trimmingCharacters(in: .whitespacesAndNewlines)
            userName = name
            UserDefaults.standard.set(name, forKey: Keys.userName)
        }
    }

    // MARK: Derived state

    var statusSummary: StatusSummary {
        if connection == .reconnecting {
            // The banner under the navigation bar says this.
            return StatusSummary(text: "Reconnecting…", tone: .busy, isQuiet: true)
        }
        guard let status else {
            // Usually a split second at launch; if it lasts, the reconnect banner appears.
            return StatusSummary(text: "Connecting…", tone: .idle, isQuiet: true)
        }
        if status.server.state == "error" {
            return StatusSummary(text: "Oracle needs attention on your PC", tone: .problem)
        }
        if status.firstRun || status.engine.state == "missing" {
            return StatusSummary(text: "Finish setup on your PC", tone: .busy)
        }
        let model = status.model
        let name = model.displayName
        if name.isEmpty {
            // The composer says "Choose a model to start chatting."
            return StatusSummary(text: "No model chosen", tone: .idle, isQuiet: true)
        }
        switch model.state {
        case "loading":
            // The composer shows the progress.
            return StatusSummary(text: "Loading \(name) · \(Format.percent(model.progress))", tone: .busy, progress: model.progress, isQuiet: true)
        case "failed":
            return StatusSummary(text: "\(name) didn't load", tone: .problem)
        case "downloading":
            return StatusSummary(text: "Downloading \(name)", tone: .busy)
        case "unloaded", "sleeping":
            return StatusSummary(text: name, tone: .idle, isQuiet: true)
        default:
            return StatusSummary(text: name, tone: .ready, isQuiet: true)
        }
    }

    /// The model name for the composer's picker button.
    var currentModelName: String {
        if let status, !status.model.displayName.isEmpty {
            return status.model.displayName
        }
        if let model = models.first(where: { $0.id == currentModelId }) {
            return model.displayName
        }
        return currentModelId
    }

    /// True when a model is chosen (or while we don't know yet), so sending makes sense.
    var hasModel: Bool {
        guard let status else { return true }
        return !status.model.id.isEmpty || !currentModelId.isEmpty
    }

    var isModelLoading: Bool {
        status?.model.state == "loading"
    }

    var visionAvailable: Bool {
        status?.model.vision ?? false
    }

    var hardwareText: String {
        status?.hardware.text ?? ""
    }

    var displayName: String {
        if !userName.isEmpty { return userName }
        if !deviceName.isEmpty { return deviceName }
        return "This iPhone"
    }

    var greeting: String {
        let hour = Calendar.current.component(.hour, from: Date())
        let part: String
        if hour >= 5 && hour < 12 {
            part = "Good morning"
        } else if hour >= 12 && hour < 18 {
            part = "Good afternoon"
        } else {
            part = "Good evening"
        }
        return userName.isEmpty ? part : "\(part), \(userName)"
    }
}
