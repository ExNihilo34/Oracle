import SwiftUI
import AppKit

struct SourceList: View {
    let citations: [Citation]
    var body: some View {
        VStack(alignment: .leading, spacing: 7) {
            Tagline("SEARCH RESULTS   /   BING")
            ForEach(citations.indices, id: \.self) { i in
                let source = citations[i]
                if let url = source.url {
                    HStack(spacing: 8) {
                        Text("[\(i + 1)]").font(Matrix.mono(14)).foregroundStyle(Matrix.green)
                        VStack(alignment: .leading, spacing: 1) {
                            Text(verbatim: source.title).lineLimit(2).font(Matrix.ui(14, bold: true))
                            Text(verbatim: url.host ?? "Web").lineLimit(1).font(Matrix.mono(13)).foregroundStyle(Matrix.quiet)
                        }
                        Spacer(minLength: 4)
                        CopyReply(text: source.address).help("Copy source URL")
                    }
                    .help(source.address)
                }
            }
        }
        .padding(11).panel(Matrix.sidebar)
    }
}

struct SearchReview: View {
    @Environment(\.dismiss) private var dismiss
    @ViewState private var input = ""
    @ViewState private var results = [SearchHit]()
    @ViewState private var notice = ""
    @ViewState private var running: Task<Void, Never>?
    @ViewState private var reviewID: UUID?
    @FocusState private var editing: Bool
    let submit: ([SearchHit]) -> Void

    private var valid: PublicTerms? { PublicTerms(input) }

    var body: some View {
        VStack(alignment: .leading, spacing: 13) {
            HStack(spacing: 9) {
                Image(systemName: "globe").foregroundStyle(Matrix.green)
                Text("Review web search").font(Matrix.ui(23, bold: true))
            }
            Text("Type only public search words here. Search Bing sends exactly these words over HTTPS. Bing can see your IP address. Your message and chat history stay out of the search request.")
                .font(Matrix.ui(15)).fixedSize(horizontal: false, vertical: true)
            HStack {
                TextField("Public search words", text: $input)
                    .textFieldStyle(.plain).font(Matrix.ui(16)).focused($editing)
                    .disableAutocorrection(true)
                    .padding(10).panel(Matrix.black, border: Matrix.edge, radius: 9)
                    .disabled(running != nil)
                    .onChange(of: input) { _, _ in
                        results = []
                        notice = ""
                    }
                Button("Search Bing") { search() }
                    .buttonStyle(MatrixButton(.accent))
                    .disabled(valid == nil || running != nil)
            }
            if running != nil {
                HStack {
                    ProgressView().controlSize(.small)
                    Text("Looking up the approved words…")
                }
            } else if !notice.isEmpty {
                Text(verbatim: notice).foregroundStyle(Matrix.alert)
            } else if input.isEmpty {
                Text("Use 3–160 characters. Leave out personal details, addresses, links and credentials.")
                    .foregroundStyle(Matrix.quiet)
            } else if valid == nil {
                Text("Use only short public terms. Remove private information, unusual punctuation or extra spaces at either end.")
                    .foregroundStyle(Matrix.alert)
            } else if results.isEmpty {
                Text(verbatim: "Bing will receive “" + input + "”")
                    .foregroundStyle(Matrix.green).textSelection(.enabled)
            } else {
                Text("Review the snippets before sending them with your question to the local model. Check important claims against the original sites.")
                    .foregroundStyle(Matrix.quiet)
                ScrollView {
                    VStack(alignment: .leading, spacing: 11) {
                        ForEach(results.indices, id: \.self) { i in
                            let hit = results[i]
                            VStack(alignment: .leading, spacing: 4) {
                                Text(verbatim: "[\(i + 1)] " + hit.source.title)
                                    .font(Matrix.ui(15, bold: true)).foregroundStyle(Matrix.green)
                                Text(verbatim: hit.source.url?.host ?? "Web").font(Matrix.mono(13))
                                Text(verbatim: hit.snippet).font(Matrix.ui(14)).foregroundStyle(Matrix.quiet)
                            }
                            .fixedSize(horizontal: false, vertical: true)
                            .frame(maxWidth: .infinity, alignment: .leading)
                        }
                    }
                    .padding(10)
                }
                .frame(height: 185).panel(Matrix.black)
            }
            HStack {
                Button("Cancel") { cancel(); dismiss() }
                    .buttonStyle(MatrixButton(.quiet)).keyboardShortcut(.cancelAction)
                Spacer()
                Button("Send without sources") { finish([]) }.buttonStyle(MatrixButton())
                if !results.isEmpty {
                    Button("Send with sources") { finish(results) }.buttonStyle(MatrixButton(.accent))
                }
            }
        }
        .font(Matrix.ui(14)).foregroundStyle(Matrix.ink).tint(Matrix.green)
        .frame(width: 500).padding(23).background(Matrix.sidebar)
        .preferredColorScheme(.dark)
        .onAppear { editing = true }
        .onDisappear { cancel() }
    }

    private func search() {
        guard let terms = valid, running == nil else { return }
        let id = UUID()
        reviewID = id
        notice = ""
        results = []
        running = Task { @MainActor in
            do {
                let found = try await PublicSearch().find(terms)
                guard reviewID == id, !Task.isCancelled else { return }
                results = input == terms.words ? found : []
            } catch {
                guard reviewID == id, !Task.isCancelled else { return }
                notice = PublicSearch.unavailable.text
            }
            running = nil
        }
    }

    private func cancel() {
        reviewID = nil
        running?.cancel()
        running = nil
    }

    private func finish(_ hits: [SearchHit]) {
        cancel()
        dismiss()
        submit(hits)
    }
}

struct OracleTools: View {
    let endpoint: Endpoint
    @ViewState private var summary = "Manage pairing and borrowing in Oracle."
    @ViewState private var request: Task<Void, Never>?
    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack {
                Tagline("MACHINES")
                Spacer()
                Button("Check status") { check() }
                    .buttonStyle(MatrixButton(.quiet)).disabled(request != nil)
                Button {
                    if let url = URL(string: endpoint.origin + "/") {
                        if !NSWorkspace.shared.open(url) { summary = "Couldn’t open the default browser." }
                    }
                } label: {
                    Label("Open Oracle", systemImage: "arrow.up.right.square")
                }
                .buttonStyle(MatrixButton())
                .help("Open advanced tools in your browser at \(endpoint.origin)")
            }
            Text(verbatim: summary).font(Matrix.ui(14)).foregroundStyle(Matrix.quiet)
        }
        .onDisappear { request?.cancel() }
    }

    private func check() {
        guard request == nil else { return }
        summary = "Reading local status…"
        request = Task { @MainActor in
            do {
                let text = try await Loopback().machines(at: endpoint)
                if !Task.isCancelled { summary = text }
            } catch {
                if !Task.isCancelled { summary = "Status unavailable. Open Oracle for more details." }
            }
            request = nil
        }
    }
}

