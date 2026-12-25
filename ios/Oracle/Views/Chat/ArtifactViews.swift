import SwiftUI
import UIKit

/// The text of a reply. What it wrote as something to keep is a card with its title in place of the
/// code, as in the web app and on Windows.
struct ReplyTextView: View {
    let message: ChatMessage
    var allowed: Set<String>? = nil

    var body: some View {
        // (While a reply is written there are no notes yet: its text is shown as it comes.)
        if message.artifacts.isEmpty {
            MarkdownView(text: message.content, allowed: allowed)
        } else {
            VStack(alignment: .leading, spacing: 14) {
                ForEach(ArtifactRules.pieces(message.content, links: message.artifacts)) { piece in
                    switch piece.kind {
                    case .text(let text):
                        MarkdownView(text: text, allowed: allowed)
                    case .artifact(let link, let block):
                        ArtifactCard(link: link, block: block)
                    }
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
    }
}

private struct ArtifactCard: View {
    let link: ArtifactLink
    let block: ArtifactBlock
    @State private var isOpen = false

    var body: some View {
        Button {
            isOpen = true
        } label: {
            HStack(spacing: Theme.Space.sm) {
                Image(systemName: ArtifactRules.symbol(kind: link.kind))
                    .font(.title3.weight(Theme.iconWeight))
                    .foregroundStyle(Theme.accent)
                    .frame(width: 28)
                VStack(alignment: .leading, spacing: 2) {
                    Text(verbatim: link.title)
                        .font(.subheadline.weight(.semibold))
                        .foregroundStyle(Theme.text)
                        .lineLimit(2)
                        .multilineTextAlignment(.leading)
                    Text(verbatim: detail)
                        .font(.footnote)
                        .foregroundStyle(Theme.textTertiary)
                }
                Spacer(minLength: Theme.Space.xs)
                Image(systemName: "chevron.right")
                    .font(.caption.weight(Theme.iconWeight))
                    .foregroundStyle(Theme.textTertiary)
            }
            .padding(Theme.Space.sm)
            .frame(maxWidth: .infinity, minHeight: 56, alignment: .leading)
            .background(RoundedRectangle(cornerRadius: Theme.Radius.card, style: .continuous).fill(Theme.surface))
            .overlay(RoundedRectangle(cornerRadius: Theme.Radius.card, style: .continuous).strokeBorder(Theme.border, lineWidth: 1))
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityElement(children: .combine)
        .accessibilityHint("Opens the document")
        .sheet(isPresented: $isOpen) {
            NavigationStack {
                ArtifactView(id: link.id, title: link.title, version: link.version,
                             fallback: Artifact(link: link, block: block), closes: true)
            }
            .presentationBackground(Theme.bg)
        }
    }

    private var detail: String {
        let words = ArtifactRules.words(kind: link.kind, language: link.language)
        return link.version > 1 ? "\(words) \u{00B7} Version \(link.version)" : words
    }
}

/// One document, page or program with its versions. Nothing in it is run or opened here: a page is
/// shown as its code, and can be shared to another app.
struct ArtifactView: View {
    /// More than this is shown as plain text, and of a very long one only the beginning.
    private static let mostFormatted = 60_000
    private static let mostShown = 150_000

    let id: String
    let title: String
    /// The version to open; nil: the newest.
    var version: Int? = nil
    /// What the reply itself says, for a document the PC no longer has.
    var fallback: Artifact? = nil
    var closes = false
    var onDelete: (() -> Void)? = nil

    @Environment(AppModel.self) private var app
    @Environment(\.dismiss) private var dismiss
    @State private var item: Artifact? = nil
    @State private var kept = false
    @State private var at = 0
    @State private var plain = false
    @State private var problem: String? = nil
    @State private var confirmingDelete = false
    @State private var deleting = false
    /// The file that is shared: a copy of the version on screen, removed when the view goes.
    @State private var file: URL? = nil

    private var shown: ArtifactVersion? {
        guard let item, item.history.indices.contains(at) else { return nil }
        return item.history[at]
    }

    private func canFormat(_ item: Artifact, _ content: String) -> Bool {
        item.kind == "markdown" && content.utf8.count <= ArtifactView.mostFormatted
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Theme.Space.sm) {
                if let problem {
                    ErrorLine(text: problem)
                    if item == nil {
                        Button("Try again") {
                            Task { @MainActor in await load() }
                        }
                        .font(.subheadline.weight(.medium))
                    }
                }
                if let item, let shown {
                    header(item, shown)
                    content(item, shown.content)
                } else if problem == nil {
                    ProgressView()
                        .frame(maxWidth: .infinity)
                        .padding(.top, Theme.Space.xl)
                }
            }
            .padding(Theme.Space.md)
        }
        .background(Theme.bg)
        .navigationTitle(Text(verbatim: item?.title ?? title))
        .navigationBarTitleDisplayMode(.inline)
        .toolbar { toolbarContent }
        .task { await load() }
        .task(id: shown) { prepareFile() }
        .onDisappear { removeFile() }
        .confirmationDialog("Delete this document?", isPresented: $confirmingDelete, titleVisibility: .visible) {
            Button("Delete", role: .destructive) { delete() }
            Button("Cancel", role: .cancel) {}
        } message: {
            Text(verbatim: ArtifactRules.deleteHelp)
        }
    }

    @ViewBuilder
    private func header(_ item: Artifact, _ shown: ArtifactVersion) -> some View {
        HStack(spacing: Theme.Space.sm) {
            VStack(alignment: .leading, spacing: 2) {
                Text(verbatim: ArtifactRules.words(kind: item.kind, language: item.language))
                    .font(.footnote.weight(.medium))
                    .foregroundStyle(Theme.textSecondary)
                if let made = shown.createdAt {
                    Text(made, format: .dateTime.day().month().year().hour().minute())
                        .font(.footnote)
                        .foregroundStyle(Theme.textTertiary)
                }
            }
            Spacer(minLength: Theme.Space.xs)
            if item.history.count > 1 {
                step("chevron.left", "Older version", to: at - 1)
                Text(verbatim: "\(at + 1) of \(item.history.count)")
                    .font(.footnote)
                    .monospacedDigit()
                    .foregroundStyle(Theme.textSecondary)
                    .accessibilityLabel(Text(verbatim: "Version \(at + 1) of \(item.history.count)"))
                step("chevron.right", "Newer version", to: at + 1)
            }
        }
        if item.kind == "html" || item.kind == "svg" {
            Text(verbatim: item.kind == "html" ? ArtifactRules.pageHelp : ArtifactRules.drawingHelp)
                .font(.footnote)
                .foregroundStyle(Theme.textTertiary)
                .fixedSize(horizontal: false, vertical: true)
        }
    }

    private func step(_ symbol: String, _ label: String, to next: Int) -> some View {
        Button {
            at = next
        } label: {
            Image(systemName: symbol)
                .font(.footnote.weight(Theme.iconWeight))
                .frame(width: 40, height: 44)
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .foregroundStyle(Theme.accent)
        .disabled(!(item?.history.indices.contains(next) ?? false))
        .accessibilityLabel(Text(verbatim: label))
    }

    @ViewBuilder
    private func content(_ item: Artifact, _ content: String) -> some View {
        if canFormat(item, content), !plain {
            // (A link in a document is shown with its address, never followed by a tap on its label.)
            MarkdownView(text: content, allowed: [])
                .textSelection(.enabled)
        } else {
            let part = String(content.prefix(ArtifactView.mostShown))
            let isCode = item.kind != "markdown" && item.kind != "text"
            Text(verbatim: part)
                .font(isCode ? Theme.Typeface.code : .body)
                .foregroundStyle(Theme.text)
                .lineSpacing(3)
                .textSelection(.enabled)
                .frame(maxWidth: .infinity, alignment: .leading)
            if part.utf8.count < content.utf8.count {
                Text("This is the beginning. Share the document to see all of it.")
                    .font(.footnote)
                    .foregroundStyle(Theme.textTertiary)
            }
        }
    }

    @ToolbarContentBuilder
    private var toolbarContent: some ToolbarContent {
        if closes {
            ToolbarItem(placement: .topBarLeading) {
                Button("Done") { dismiss() }
            }
        }
        ToolbarItemGroup(placement: .topBarTrailing) {
            if let file {
                ShareLink(item: file)
            }
            if let item, let shown {
                Menu {
                    Button {
                        UIPasteboard.general.string = shown.content
                        Haptics.selection()
                    } label: {
                        Label("Copy", systemImage: "doc.on.doc")
                    }
                    if canFormat(item, shown.content) {
                        Button {
                            plain.toggle()
                        } label: {
                            Label(plain ? "Show formatted" : "Show as text", systemImage: "textformat")
                        }
                    }
                    if kept {
                        Button(role: .destructive) {
                            confirmingDelete = true
                        } label: {
                            Label("Delete\u{2026}", systemImage: "trash")
                        }
                        .disabled(deleting)
                    }
                } label: {
                    Image(systemName: "ellipsis.circle")
                }
                .accessibilityLabel("More")
            }
        }
    }

    private func load() async {
        guard item == nil || !kept, ArtifactRules.isId(id), let api = app.api else { return }
        problem = nil
        do {
            let found = try await api.get(Artifact.self, "/api/artifacts/\(id)")
            guard !found.history.isEmpty else { throw APIError.invalidResponse }
            at = found.history.firstIndex { $0.number == version } ?? found.history.count - 1
            item = found
            kept = true
        } catch {
            guard let message = app.report(error, toast: false) else { return }
            if let fallback {
                item = fallback
                at = 0
                problem = (error as? APIError)?.statusCode == 404 ? ArtifactRules.gone : message + " This is the text from the reply."
            } else {
                problem = message
            }
        }
    }

    private func delete() {
        guard !deleting, let api = app.api else { return }
        deleting = true
        Task { @MainActor in
            defer { deleting = false }
            do {
                try await api.call("DELETE", "/api/artifacts/\(id)")
                app.showToast("Deleted")
                onDelete?()
                dismiss()
            } catch {
                app.report(error)
            }
        }
    }

    /// In a folder of its own, so that the file keeps its name.
    private func prepareFile() {
        removeFile()
        guard let item, let shown else { return }
        let folder = FileManager.default.temporaryDirectory.appendingPathComponent("shared-" + UUID().uuidString, isDirectory: true)
        let target = folder.appendingPathComponent(
            ArtifactRules.fileName(title: item.title, language: item.language, kind: item.kind))
        do {
            try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
            try Data(shown.content.utf8).write(to: target, options: .atomic)
            file = target
        } catch {
            try? FileManager.default.removeItem(at: folder)
        }
    }

    private func removeFile() {
        if let file {
            try? FileManager.default.removeItem(at: file.deletingLastPathComponent())
        }
        file = nil
    }
}

/// What replies made: in this chat, or anywhere.
struct ArtifactListView: View {
    enum Place: String, CaseIterable, Identifiable {
        case chat = "This chat"
        case everything = "Everything"

        var id: String { rawValue }
    }

    let chatId: String

    @Environment(AppModel.self) private var app
    @Environment(\.dismiss) private var dismiss
    @State private var place = Place.chat
    @State private var found: [ArtifactInfo]? = nil
    @State private var problem: String? = nil

    var body: some View {
        NavigationStack {
            List {
                Section {
                    Picker("Show", selection: $place) {
                        ForEach(Place.allCases) { item in
                            Text(verbatim: item.rawValue).tag(item)
                        }
                    }
                    .pickerStyle(.segmented)
                    .labelsHidden()
                }
                .listRowBackground(Color.clear)
                .listRowInsets(EdgeInsets())
                Section {
                    if let problem {
                        ErrorLine(text: problem)
                    } else if let found {
                        if found.isEmpty {
                            Text(verbatim: ArtifactRules.listEmpty)
                                .font(.subheadline)
                                .foregroundStyle(Theme.textTertiary)
                        }
                        ForEach(found) { info in
                            NavigationLink {
                                ArtifactView(id: info.id, title: info.title) {
                                    self.found?.removeAll { $0.id == info.id }
                                }
                            } label: {
                                row(info)
                            }
                        }
                    } else {
                        Text("Loading\u{2026}")
                            .font(.subheadline)
                            .foregroundStyle(Theme.textTertiary)
                    }
                }
                .listRowBackground(Theme.surface)
            }
            .listStyle(.insetGrouped)
            .scrollContentBackground(.hidden)
            .background(Theme.bg)
            .navigationTitle("Documents")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .topBarLeading) {
                    Button("Done") { dismiss() }
                }
            }
            .refreshable { await load() }
            .task(id: place) {
                found = nil
                await load()
            }
        }
        .presentationBackground(Theme.bg)
    }

    private func row(_ info: ArtifactInfo) -> some View {
        HStack(spacing: Theme.Space.sm) {
            Image(systemName: ArtifactRules.symbol(kind: info.kind))
                .font(.body.weight(Theme.iconWeight))
                .foregroundStyle(Theme.accent)
                .frame(width: 26)
            VStack(alignment: .leading, spacing: 2) {
                Text(verbatim: info.title)
                    .font(.body)
                    .foregroundStyle(Theme.text)
                    .lineLimit(2)
                Text(verbatim: ArtifactRules.detail(info, day: info.updatedAt?.formatted(date: .abbreviated, time: .omitted) ?? ""))
                    .font(.footnote)
                    .foregroundStyle(Theme.textTertiary)
                if place == .everything, !info.chatTitle.isEmpty {
                    Text(verbatim: "From \u{201C}\(info.chatTitle)\u{201D}")
                        .font(.footnote)
                        .foregroundStyle(Theme.textTertiary)
                        .lineLimit(1)
                }
            }
        }
        .padding(.vertical, 2)
        .accessibilityElement(children: .combine)
    }

    private func load() async {
        guard let api = app.api else { return }
        let wanted = place
        problem = nil
        do {
            let path = wanted == .chat ? "/api/artifacts?chat=\(chatId)" : "/api/artifacts"
            let list = try await api.get(ArtifactList.self, path).artifacts
            if wanted == place { found = list }
        } catch {
            if wanted == place, let message = app.report(error, toast: false) { problem = message }
        }
    }
}
