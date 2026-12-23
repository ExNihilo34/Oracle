import Foundation
import Combine

protocol ChatService: Sendable {
    func models(at endpoint: Endpoint) async throws -> [LocalModel]
    func answer(at endpoint: Endpoint, body: Data,
                receive: @escaping @MainActor (String) -> Void) async throws -> Exchange.State
}

extension Loopback: ChatService {}

/// The view owns one store and permits a single in-flight response. A request identity
/// also protects a replacement request against late delivery from an old socket.
@MainActor final class ChatStore: ObservableObject {
    @Published private(set) var archive = Archive()
    @Published private(set) var models = [LocalModel]()
    @Published private(set) var checking = false
    @Published private(set) var connectionError: String?
    @Published private(set) var warning: String?
    @Published private(set) var problem: String?
    @Published private(set) var liveID: UUID?
    @Published private(set) var liveText = ""
    @Published var draft = ""
    @Published private(set) var picture: Picture?
    @Published private(set) var importing = false
    private var pictures = [UUID: Picture]()
    private var pendingPicture: Picture?
    @Published var query = ""
    private var drafts = [UUID: String]()
    private var listing: Task<Void, Never>?
    private var generation: Task<Void, Never>?
    private var checkID: UUID?
    private let service: any ChatService
    private let file: HistoryFile

    static var defaultDirectory: URL {
        FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
            .appendingPathComponent("Oracle Native", isDirectory: true)
    }

    init(directory: URL? = nil, service: any ChatService = Loopback()) {
        self.file = HistoryFile(directory: directory ?? Self.defaultDirectory)
        self.service = service
        do {
            archive = try file.load()
        } catch {
            warning = "History couldn’t be opened. Existing files are untouched. New chats will last only until you quit."
        }
        if current == nil {
            archive.selected = archive.conversations.first?.id
            if current == nil { makeChat() }
        }
    }

    var endpoint: Endpoint { archive.endpoint }
    var current: Conversation? { archive.conversations.first { $0.id == archive.selected } }
    var visible: [Conversation] { archive.conversations.filter { $0.contains(query) } }
    var model: LocalModel? { models.first { $0.id == archive.modelID } }
    var generating: Bool { liveID != nil }
    var compatible: Bool { current?.endpoint == endpoint }
    var canSend: Bool {
        !generating && !checking && !importing && compatible && model != nil &&
            (picture == nil || model?.vision != false) &&
            (picture != nil || !draft.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty) && draft.utf8.count <= 64000
    }

    func hasDraft(_ id: UUID) -> Bool {
        if id == archive.selected { return !draft.isEmpty || picture != nil }
        return !(drafts[id] ?? "").isEmpty || pictures[id] != nil
    }

    func attach(_ url: URL) {
        guard !generating, !importing, compatible, let chat = archive.selected else { return }
        importing = true
        problem = nil
        Task {
            defer { importing = false }
            do {
                let ready = try await Task.detached(priority: .userInitiated) { try Picture.load(url) }.value
                guard archive.selected == chat else { return }
                picture = ready
            } catch {
                guard archive.selected == chat else { return }
                problem = (error as? ClientIssue)?.text ?? "Couldn’t access this picture. Choose a readable image file."
            }
        }
    }

    func removePicture() { picture = nil }

    @discardableResult private func save() -> Bool {
        guard warning == nil else { return false }
        do {
            try file.save(archive)
            return true
        } catch {
            warning = "Couldn’t save history. Changes are temporary. Check disk space or another open copy before quitting."
            return false
        }
    }

    func refresh() {
        guard !generating else { return }
        listing?.cancel()
        let token = UUID(), server = endpoint
        checkID = token
        checking = true
        connectionError = nil
        listing = Task { [weak self, service] in
            do {
                let found = try await service.models(at: server)
                guard let self, self.checkID == token, !Task.isCancelled else { return }
                self.models = found
                if self.archive.modelID == nil {
                    self.archive.modelID = LocalModel.preferred(found)?.id
                }
                self.checking = false
            } catch {
                guard let self, self.checkID == token, !Task.isCancelled else { return }
                self.models = []
                self.connectionError = Loopback.describe(error, at: server)
                self.checking = false
            }
        }
    }

    func configure(_ server: Endpoint) {
        guard !generating else { return }
        if endpoint != server {
            archive.endpoint = server
            archive.modelID = nil
            models = []
            if !compatible { makeChat() }
        }
        save()
        refresh()
    }

    func selectModel(_ id: String) {
        guard !generating, !checking, models.contains(where: { $0.id == id }) else { return }
        archive.modelID = id
        save()
    }

    private func changeSelection(_ id: UUID) {
        if let old = archive.selected {
            drafts[old] = draft.isEmpty ? nil : draft
            pictures[old] = picture
        }
        archive.selected = id
        draft = drafts.removeValue(forKey: id) ?? ""
        picture = pictures.removeValue(forKey: id)
        problem = nil
    }

    private func makeChat() {
        let chat = Conversation(endpoint: endpoint)
        archive.conversations.insert(chat, at: 0)
        changeSelection(chat.id)
    }

    func newChat() {
        guard !generating else { return }
        query = ""
        if let blank = archive.conversations.first(where: {
            $0.endpoint == endpoint && $0.exchanges.isEmpty && !hasDraft($0.id)
        }) {
            changeSelection(blank.id)
        } else { makeChat() }
    }

    func select(_ id: UUID) {
        guard !generating, id != archive.selected, archive.conversations.contains(where: { $0.id == id }) else { return }
        changeSelection(id)
    }

    func delete(_ id: UUID) {
        guard !generating, warning == nil, archive.conversations.contains(where: { $0.id == id }) else { return }
        let previous = archive, oldDrafts = drafts, oldDraft = draft, oldPictures = pictures, oldPicture = picture
        archive.conversations.removeAll { $0.id == id }
        if archive.selected == id {
            if let next = archive.conversations.first?.id { changeSelection(next) } else { makeChat() }
        }
        drafts[id] = nil
        pictures[id] = nil
        if !save() {
            archive = previous
            drafts = oldDrafts
            draft = oldDraft
            pictures = oldPictures
            picture = oldPicture
        }
    }

    func send(hits: [SearchHit] = []) {
        guard canSend, let model, let id = archive.selected,
              let index = archive.conversations.firstIndex(where: { $0.id == id }) else { return }
        let trimmed = draft.trimmingCharacters(in: .whitespacesAndNewlines)
        let question = trimmed.isEmpty ? "Describe this image." : trimmed
        let server = endpoint
        let turn = Exchange(question: question, model: model.name, modelID: model.id,
                            sources: hits.isEmpty ? nil : hits.map(\.source), usedImage: picture == nil ? nil : true)
        let body: Data
        do { body = try archive.conversations[index].payload(for: question, modelID: model.id, hits: hits, picture: picture) }
        catch {
            problem = "Couldn’t prepare this question. Your draft is still here."
            return
        }
        var chat = archive.conversations.remove(at: index)
        chat.updated = Date()
        chat.exchanges.append(turn)
        archive.conversations.insert(chat, at: 0)
        draft = ""
        pendingPicture = picture
        picture = nil
        query = ""
        problem = nil
        liveText = ""
        liveID = turn.id
        save()
        generation = Task { [weak self, service] in
            do {
                // Oracle may substitute its current model for an unknown ID.
                // Recheck the exact model immediately before sharing any text.
                let listed = try await service.models(at: server)
                try Task.checkCancellation()
                guard self?.liveID == turn.id else { return }
                self?.models = listed
                guard listed.contains(where: { $0.id == model.id && (turn.usedImage != true || $0.vision != false) }) else {
                    throw ClientIssue("The chosen model disappeared. Pick a model and try again.")
                }
                let result = try await service.answer(at: server, body: body) { [weak self] part in
                    if self?.liveID == turn.id { self?.liveText += part }
                }
                self?.finish(turn.id, as: result)
            } catch {
                guard !Task.isCancelled else { return }
                self?.finish(turn.id, as: .failed, message: Loopback.describe(error, at: server))
            }
        }
    }

    func stop() {
        guard let id = liveID else { return }
        generation?.cancel()
        finish(id, as: .stopped)
    }

    private func finish(_ id: UUID, as state: Exchange.State, message: String? = nil) {
        guard liveID == id, let index = archive.conversations.firstIndex(where: { $0.exchanges.last?.id == id }) else { return }
        let turn = archive.conversations[index].exchanges.count - 1
        archive.conversations[index].exchanges[turn].answer = liveText
        archive.conversations[index].exchanges[turn].state = state
        generation = nil
        liveID = nil
        liveText = ""
        problem = message
        if state == .failed && draft.isEmpty {
            draft = archive.conversations[index].exchanges[turn].question
            picture = pendingPicture
        }
        pendingPicture = nil
        save()
    }

    func shuttingDown() {
        listing?.cancel()
        stop()
    }
}

