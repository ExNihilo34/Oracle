import SwiftUI

/// What Oracle remembers, has learned and will remind of, as in the web app and on Windows. Its
/// switches and its personality are settings of the PC: a phone may not change those.
struct KnowledgeView: View {
    enum Part: String, Identifiable {
        case memory = "Memory"
        case learning = "Learning"
        case reminders = "Reminders"

        var id: String { rawValue }
    }

    @Environment(AppModel.self) private var app
    @State private var part: Part
    @State private var memory: MemoryState? = nil
    @State private var lessons: LessonsState? = nil
    @State private var reminders: RemindersState? = nil
    @State private var problem: String? = nil
    @State private var deletingNote: MemoryNoteInfo? = nil
    @State private var addingLesson = false
    @State private var lessonText = ""
    /// A change is on its way: a second tap must not send it twice.
    @State private var working = false

    private let parts: [Part]

    init(parts: [Part]) {
        self.parts = parts
        _part = State(initialValue: parts.first ?? .memory)
    }

    /// The parts this PC's Oracle has.
    static func parts(in status: OracleStatus?) -> [Part] {
        var all: [Part] = []
        if Features.has(Features.memory, in: status) { all.append(.memory) }
        if Features.has(Features.lessons, in: status) { all.append(.learning) }
        if Features.has(Features.ownTools, in: status) { all.append(.reminders) }
        return all
    }

    var body: some View {
        List {
            if parts.count > 1 {
                Section {
                    Picker("Show", selection: $part) {
                        ForEach(parts) { item in
                            Text(item.rawValue).tag(item)
                        }
                    }
                    .pickerStyle(.segmented)
                    .labelsHidden()
                }
                .listRowBackground(Color.clear)
                .listRowInsets(EdgeInsets())
            }
            if let problem {
                Section {
                    ErrorLine(text: problem)
                    Button("Try again") {
                        Task { @MainActor in await load() }
                    }
                    .font(.subheadline.weight(.medium))
                }
                .listRowBackground(Theme.surface)
            }
            switch part {
            case .memory:
                memorySections
            case .learning:
                learningSections
            case .reminders:
                reminderSections
            }
        }
        .listStyle(.insetGrouped)
        .scrollContentBackground(.hidden)
        .background(Theme.bg)
        .navigationTitle("What Oracle knows")
        .navigationBarTitleDisplayMode(.inline)
        .toolbarBackground(Theme.bg, for: .navigationBar)
        .toolbarBackground(.visible, for: .navigationBar)
        .refreshable {
            await load()
        }
        .task(id: part) {
            await load()
        }
        .confirmationDialog(deleteTitle, isPresented: deleteBinding, titleVisibility: .visible, presenting: deletingNote) { note in
            Button("Delete", role: .destructive) {
                change("Deleted") { api in
                    try await api.call("DELETE", "/api/memory/notes/\(note.id)")
                }
            }
            Button("Cancel", role: .cancel) {}
        } message: { _ in
            Text("Oracle forgets what is in this note, on every device.")
        }
        .alert("Add a lesson", isPresented: $addingLesson) {
            TextField("For example: Keep answers short", text: $lessonText)
            Button("Cancel", role: .cancel) {}
            Button("Add") {
                addLesson()
            }
        } message: {
            Text("One rule that every reply follows.")
        }
    }

    // MARK: Memory

    @ViewBuilder
    private var memorySections: some View {
        Section {
            if let memory {
                if !memory.enabled {
                    quiet(KnowledgeRules.memoryOff)
                }
                if memory.notes.isEmpty {
                    quiet(KnowledgeRules.memoryEmpty)
                }
                ForEach(memory.notes) { note in
                    NavigationLink {
                        MemoryNoteView(noteId: note.id, title: note.displayName)
                    } label: {
                        row(note.displayName, detail: KnowledgeRules.facts(note.facts))
                    }
                    .swipeActions(edge: .trailing, allowsFullSwipe: false) {
                        Button {
                            deletingNote = note
                        } label: {
                            Label("Delete", systemImage: "trash")
                        }
                        .tint(Theme.danger)
                    }
                }
                NavigationLink {
                    MemoryNoteView(noteId: nil, title: "New note")
                } label: {
                    Text("Add a note")
                        .foregroundStyle(Theme.accent)
                }
            } else if problem == nil {
                quiet("Loading…")
            }
        } footer: {
            help(KnowledgeRules.memoryHelp)
        }
        .listRowBackground(Theme.surface)
    }

    // MARK: Learning

    @ViewBuilder
    private var learningSections: some View {
        Section {
            if let lessons {
                if lessons.lessons.isEmpty {
                    quiet(KnowledgeRules.learningEmpty)
                }
                ForEach(lessons.lessons) { lesson in
                    lessonRow(lesson)
                }
                Button("Add a lesson") {
                    lessonText = ""
                    addingLesson = true
                }
                .foregroundStyle(Theme.accent)
            } else if problem == nil {
                quiet("Loading…")
            }
        } footer: {
            help(KnowledgeRules.learningHelp)
        }
        .listRowBackground(Theme.surface)
    }

    private func lessonRow(_ lesson: OracleLesson) -> some View {
        let action = KnowledgeRules.action(lesson)
        return HStack(alignment: .center, spacing: Theme.Space.sm) {
            row(lesson.text, detail: KnowledgeRules.tag(lesson), lines: nil)
            Spacer(minLength: Theme.Space.xs)
            Button(action.title) {
                change(nil) { api in
                    try await api.call("PATCH", "/api/lessons/\(lesson.id)", body: ["status": action.status])
                }
            }
            .font(.subheadline.weight(.medium))
            .buttonStyle(.bordered)
            .tint(lesson.status == "proposed" ? Theme.accent : Theme.textSecondary)
            .disabled(working)
        }
        .swipeActions(edge: .trailing, allowsFullSwipe: false) {
            Button {
                change("Deleted") { api in
                    try await api.call("DELETE", "/api/lessons/\(lesson.id)")
                }
            } label: {
                Label("Delete", systemImage: "trash")
            }
            .tint(Theme.danger)
        }
    }

    private func addLesson() {
        let text = KnowledgeRules.oneLine(lessonText)
        if let wrong = KnowledgeRules.lessonProblem(text) {
            app.showToast(wrong, icon: "exclamationmark.circle", isError: true)
            return
        }
        change("Added") { api in
            try await api.call("POST", "/api/lessons", body: ["text": text])
        }
    }

    // MARK: Reminders

    @ViewBuilder
    private var reminderSections: some View {
        Section {
            if let reminders {
                if reminders.waiting.isEmpty {
                    quiet(KnowledgeRules.remindersEmpty)
                }
                ForEach(reminders.waiting) { reminder in
                    reminderRow(reminder)
                }
            } else if problem == nil {
                quiet("Loading…")
            }
        } footer: {
            help(KnowledgeRules.remindersHelp)
        }
        .listRowBackground(Theme.surface)
        if let reminders, !reminders.shown.isEmpty {
            Section {
                ForEach(reminders.shown) { reminder in
                    reminderRow(reminder)
                }
            } header: {
                Text("Shown in the last week")
            }
            .listRowBackground(Theme.surface)
        }
    }

    private func reminderRow(_ reminder: OracleReminder) -> some View {
        var words: [String] = []
        if let at = reminder.at {
            words.append(KnowledgeView.moment.string(from: at))
        }
        if reminder.late {
            words.append("Shown late")
        }
        if !reminder.chatTitle.isEmpty {
            words.append("From \u{201C}\(reminder.chatTitle)\u{201D}")
        }
        return row(reminder.message, detail: words.joined(separator: " · "), lines: nil)
            .swipeActions(edge: .trailing, allowsFullSwipe: false) {
                Button {
                    change("Deleted") { api in
                        try await api.call("DELETE", "/api/reminders/\(reminder.id)")
                    }
                } label: {
                    Label("Delete", systemImage: "trash")
                }
                .tint(Theme.danger)
            }
    }

    /// "Today at 15:00", "24 Dec 2026 at 09:00": in the phone's own language and time.
    private static let moment: DateFormatter = {
        let formatter = DateFormatter()
        formatter.dateStyle = .medium
        formatter.timeStyle = .short
        formatter.doesRelativeDateFormatting = true
        return formatter
    }()

    // MARK: Pieces

    private func row(_ title: String, detail: String, lines: Int? = 2) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(verbatim: title)
                .font(.body)
                .foregroundStyle(Theme.text)
                .lineLimit(lines)
            if !detail.isEmpty {
                Text(verbatim: detail)
                    .font(.footnote)
                    .foregroundStyle(Theme.textTertiary)
                    .lineLimit(2)
            }
        }
        .padding(.vertical, 2)
        .accessibilityElement(children: .combine)
    }

    private func quiet(_ text: String) -> some View {
        Text(verbatim: text)
            .font(.subheadline)
            .foregroundStyle(Theme.textTertiary)
            .fixedSize(horizontal: false, vertical: true)
    }

    private func help(_ text: String) -> some View {
        Text(verbatim: text)
            .font(.footnote)
            .foregroundStyle(Theme.textTertiary)
    }

    private var deleteTitle: Text {
        Text(verbatim: "Delete \u{201C}\(deletingNote?.displayName ?? "Note")\u{201D}?")
    }

    private var deleteBinding: Binding<Bool> {
        Binding(
            get: { deletingNote != nil },
            set: { isShown in
                if !isShown { deletingNote = nil }
            }
        )
    }

    // MARK: The PC

    private func load() async {
        guard let api = app.api else { return }
        let wanted = part
        do {
            switch wanted {
            case .memory:
                memory = try await api.get(MemoryState.self, "/api/memory")
            case .learning:
                lessons = try await api.get(LessonsState.self, "/api/lessons")
            case .reminders:
                reminders = try await api.get(RemindersState.self, "/api/reminders")
            }
            if wanted == part { problem = nil }
        } catch {
            let message = app.report(error, toast: false)
            // (nil: the screen went away meanwhile, or the phone was signed out.)
            if wanted == part, let message { problem = message }
        }
    }

    /// Sends one change and reads the list again, also when it failed: another device may have
    /// been first.
    private func change(_ done: String?, _ send: @escaping (APIClient) async throws -> Void) {
        guard !working, let api = app.api else { return }
        working = true
        Task { @MainActor in
            do {
                try await send(api)
                Haptics.success()
                if let done { app.showToast(done) }
            } catch {
                app.report(error)
            }
            await load()
            working = false
        }
    }
}

/// One note: its name and one fact per line. nil: a new one.
struct MemoryNoteView: View {
    @Environment(AppModel.self) private var app
    @Environment(\.dismiss) private var dismiss
    let noteId: String?
    let title: String
    /// The note as the PC had it when it was opened.
    @State private var before: MemoryNote? = nil
    @State private var name = ""
    @State private var text = ""
    @State private var problem: String? = nil
    @State private var saving = false
    @FocusState private var focused: Bool

    private var ready: Bool { noteId == nil || before != nil }

    private var changed: Bool {
        guard let before else {
            return !KnowledgeRules.oneLine(name).isEmpty || !KnowledgeRules.stored(text).isEmpty
        }
        return KnowledgeRules.oneLine(name) != before.name || KnowledgeRules.stored(text) != KnowledgeRules.stored(before.text)
    }

    var body: some View {
        VStack(alignment: .leading, spacing: Theme.Space.sm) {
            TextField("Name", text: $name)
                .font(.body.weight(.medium))
                .foregroundStyle(Theme.text)
                .tint(Theme.accent)
                .padding(Theme.Space.sm)
                .background(
                    RoundedRectangle(cornerRadius: Theme.Radius.card, style: .continuous)
                        .fill(Theme.surface)
                )
            Text("One fact per line.")
                .font(.footnote)
                .foregroundStyle(Theme.textSecondary)
            TextEditor(text: $text)
                .font(.body)
                .foregroundStyle(Theme.text)
                .tint(Theme.accent)
                .scrollContentBackground(.hidden)
                .padding(Theme.Space.xs)
                .background(
                    RoundedRectangle(cornerRadius: Theme.Radius.card, style: .continuous)
                        .fill(Theme.surface)
                )
                .overlay(
                    RoundedRectangle(cornerRadius: Theme.Radius.card, style: .continuous)
                        .strokeBorder(focused ? Theme.borderStrong : Theme.border, lineWidth: 1)
                )
                .focused($focused)
                .accessibilityLabel("Facts")
            if let problem {
                ErrorLine(text: problem)
            }
        }
        .disabled(!ready || saving)
        .padding(Theme.Space.md)
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
        .background(Theme.bg)
        .navigationTitle(title)
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            ToolbarItem(placement: .confirmationAction) {
                Button("Save") { save() }
                    .fontWeight(.semibold)
                    .disabled(!ready || saving || !changed)
            }
        }
        .toolbarBackground(Theme.bg, for: .navigationBar)
        .toolbarBackground(.visible, for: .navigationBar)
        .task {
            await open()
        }
    }

    /// Reads the note once. Coming back to this screen keeps what was typed.
    private func open() async {
        guard let noteId, before == nil, let api = app.api else { return }
        do {
            let note = try await api.get(MemoryNote.self, "/api/memory/notes/\(noteId)")
            before = note
            name = note.name
            text = KnowledgeRules.shown(note.text)
            problem = nil
        } catch {
            problem = app.report(error, toast: false)
        }
    }

    private func save() {
        guard ready, !saving, changed, let api = app.api else { return }
        if let wrong = KnowledgeRules.noteProblem(name: name, text: text) {
            problem = wrong
            return
        }
        let newName = KnowledgeRules.oneLine(name)
        let newText = KnowledgeRules.stored(text)
        let old = before
        saving = true
        problem = nil
        Task { @MainActor in
            defer { saving = false }
            do {
                if let old {
                    // Oracle may have learned something meanwhile, or another device changed the
                    // note: that is never saved over.
                    let path = "/api/memory/notes/\(old.id)"
                    let now = try await api.get(MemoryNote.self, path)
                    if now != old {
                        problem = KnowledgeRules.changedElsewhere
                        return
                    }
                    var body: [String: String] = [:]
                    if newName != old.name { body["name"] = newName }
                    if newText != KnowledgeRules.stored(old.text) { body["text"] = newText }
                    try await api.call("PATCH", path, body: body)
                } else {
                    try await api.call("POST", "/api/memory/notes", body: ["name": newName, "text": newText])
                }
                Haptics.success()
                app.showToast("Saved")
                dismiss()
            } catch {
                problem = app.report(error, toast: false)
            }
        }
    }
}
