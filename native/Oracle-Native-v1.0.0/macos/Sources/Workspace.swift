import SwiftUI
import AppKit

struct Workspace: View {
    @ObservedObject var store: ChatStore
    @AppStorage("sidebar") private var sidebar = true
    @ViewState private var pendingDeletion: Conversation?
    @ViewState private var setup = false
    @ViewState private var editEndpoint = Endpoint.standard
    @FocusState private var editor: Bool
    @FocusState private var search: Bool

    var body: some View {
        HStack(spacing: 0) {
            if sidebar {
                Sidebar(store: store, search: $search, new: newChat, setup: { configure(store.endpoint) },
                        select: { store.select($0); editor = true }, remove: { pendingDeletion = $0 })
                    .frame(width: 272)
                Matrix.edge.frame(width: 1)
            }
            VStack(spacing: 0) {
                Header(store: store, sidebar: $sidebar, new: newChat, setup: { configure(store.endpoint) })
                Matrix.edge.frame(height: 1)
                if let warning = store.warning {
                    Text(verbatim: warning)
                        .font(Matrix.ui(14)).foregroundStyle(Matrix.alert).padding(.horizontal, 18).padding(.top, 8)
                        .fixedSize(horizontal: false, vertical: true)
                }
                conversation
                Composer(store: store, focus: $editor, configure: { configure(store.current?.endpoint ?? store.endpoint) })
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity)
        }
        .font(Matrix.ui()).foregroundStyle(Matrix.ink)
        .background(Matrix.black.ignoresSafeArea())
        .tint(Matrix.green)
        .preferredColorScheme(.dark)
        .frame(minWidth: 820, minHeight: 620)
        .sheet(isPresented: $setup) {
            ServerSetup(initial: editEndpoint) { endpoint in
                store.configure(endpoint)
                editor = true
            }
        }
        .alert("Delete this chat?", isPresented: Binding(
            get: { pendingDeletion != nil },
            set: { if !$0 { pendingDeletion = nil } }
        ), presenting: pendingDeletion) { chat in
            Button("Cancel", role: .cancel) {}
            Button("Delete chat", role: .destructive) {
                store.delete(chat.id)
                editor = true
            }
        } message: { chat in
            Text("“\(chat.title)” and its draft will be removed from Native Chat on this Mac. This can’t be undone.")
        }
        .onAppear {
            if store.models.isEmpty && !store.checking { store.refresh() }
            editor = true
        }
        .onReceive(NotificationCenter.default.publisher(for: NSApplication.willTerminateNotification)) { _ in
            store.shuttingDown()
        }
        .onReceive(NotificationCenter.default.publisher(for: .oracleSearch)) { _ in
            if !setup {
                sidebar = true
                DispatchQueue.main.async { search = true }
            }
        }
        .onReceive(NotificationCenter.default.publisher(for: .oracleNew)) { _ in
            if !setup && !store.generating { newChat() }
        }
        .onReceive(NotificationCenter.default.publisher(for: .oracleSettings)) { _ in
            if !setup && !store.generating { configure(store.endpoint) }
        }
    }

    @ViewBuilder private var conversation: some View {
        if let chat = store.current, !chat.exchanges.isEmpty {
            Transcript(store: store, chat: chat, focus: { editor = true }).id(chat.id)
        } else {
            Welcome(store: store, configure: { configure(store.endpoint) }, compose: { editor = true })
        }
    }

    private func newChat() {
        store.newChat()
        editor = true
    }

    private func configure(_ endpoint: Endpoint) {
        editEndpoint = endpoint
        setup = true
    }
}

private struct Header: View {
    @ObservedObject var store: ChatStore
    @Binding var sidebar: Bool
    let new: () -> Void
    let setup: () -> Void
    var body: some View {
        HStack(spacing: 10) {
            IconAction("sidebar.left", sidebar ? "Hide history" : "Show history") { sidebar.toggle() }
                .keyboardShortcut("s", modifiers: [.command, .control])
            if !sidebar {
                IconAction("square.and.pencil", "New chat", action: new).disabled(store.generating)
            }
            Menu {
                if !store.models.isEmpty {
                    ForEach(store.models) { model in
                        Button { store.selectModel(model.id) } label: {
                            if model.id == store.archive.modelID {
                                Label(model.label, systemImage: "checkmark")
                            } else {
                                Text(verbatim: model.label)
                            }
                        }
                    }
                }
            } label: {
                HStack(spacing: 8) {
                    Image(systemName: "cpu").foregroundStyle(Matrix.green)
                    Text(verbatim: store.model?.name ?? (store.checking ? "Finding models…" : "Choose model"))
                        .font(Matrix.ui(16, bold: true)).lineLimit(1).truncationMode(.middle)
                    Image(systemName: "chevron.down").font(.system(size: 10)).foregroundStyle(Matrix.quiet)
                }
                .padding(.vertical, 8).padding(.horizontal, 11)
                .panel(Matrix.sidebar, radius: 9)
            }
            .menuStyle(.borderlessButton)
            .menuIndicator(.hidden)
            .fixedSize(horizontal: false, vertical: true)
            .frame(maxWidth: 350, alignment: .leading)
            .disabled(store.generating || store.checking || store.models.isEmpty)
            .accessibilityLabel("Model")
            .help(store.model?.label ?? "Choose a model installed on this server")
            Spacer(minLength: 0)
            IconAction("square.and.arrow.up", "Export chat to Markdown") { NativeFiles.export(store) }
                .disabled(store.generating || store.current?.exchanges.isEmpty != false)
            if store.checking {
                ProgressView().controlSize(.small).accessibilityLabel("Refreshing models")
            } else {
                IconAction("arrow.clockwise", "Refresh models", action: store.refresh)
                    .keyboardShortcut("r", modifiers: .command)
                    .disabled(store.generating)
            }
            Button(action: setup) {
                HStack(spacing: 7) {
                    Circle().fill(statusColor).frame(width: 7, height: 7)
                    Text(verbatim: status).font(Matrix.mono()).fixedSize()
                    Image(systemName: "slider.horizontal.3").font(.system(size: 13))
                }
            }
            .buttonStyle(MatrixButton(.quiet)).disabled(store.generating)
            .help("Server settings  ·  \(store.endpoint.origin)")
        }
        .padding(.horizontal, 17).frame(height: 63)
    }

    private var status: String {
        let state = store.checking ? "Checking" : (store.connectionError == nil ? "Local" : "Offline")
        return "\(state) · \(store.endpoint.port)"
    }

    private var statusColor: Color {
        store.checking ? Matrix.quiet : (store.connectionError == nil ? Matrix.green : Matrix.alert)
    }
}

private struct Sidebar: View {
    @EnvironmentObject private var portal: Portal
    @ObservedObject var store: ChatStore
    @FocusState.Binding var search: Bool
    let new: () -> Void
    let setup: () -> Void
    let select: (UUID) -> Void
    let remove: (Conversation) -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack(spacing: 10) {
                OracleMark(size: 31)
                Text("Oracle").font(Matrix.mono(21))
                Spacer()
                Tagline("NATIVE CHAT")
            }
            .padding(.horizontal, 18).frame(height: 63)
            VStack(spacing: 12) {
                Button(action: new) {
                    HStack {
                        Image(systemName: "square.and.pencil")
                        Text("New chat")
                        Spacer()
                        Text("⌘ N").font(.system(size: 12))
                    }
                }
                .buttonStyle(MatrixButton(.quiet))
                .disabled(store.generating)
                if store.endpoint.service == .oracle {
                    Button { portal.show(store.endpoint, action: .projects) } label: {
                        Label("Projects", systemImage: "folder").frame(maxWidth: .infinity, alignment: .leading)
                    }.buttonStyle(MatrixButton(.quiet)).disabled(store.generating)
                        .help("Open Projects in the Oracle workspace")
                    Button { portal.show(store.endpoint, action: .monitor) } label: {
                        Label("Monitor", systemImage: "chart.xyaxis.line").frame(maxWidth: .infinity, alignment: .leading)
                    }.buttonStyle(MatrixButton(.quiet)).disabled(store.generating)
                        .help("Toggle the live workspace monitor")
                }
                HStack(spacing: 7) {
                    Image(systemName: "magnifyingglass").font(.system(size: 13)).foregroundStyle(Matrix.quiet)
                    TextField("Search chats", text: $store.query)
                        .textFieldStyle(.plain).focused($search)
                        .accessibilityLabel("Search chat history")
                        .onExitCommand { store.query = "" }
                    if store.query.isEmpty {
                        Text("⌘ F").font(.system(size: 12)).foregroundStyle(Matrix.quiet)
                    } else {
                        IconAction("xmark.circle", "Clear search") { store.query = "" }
                    }
                }
                .padding(.horizontal, 10).frame(height: 35)
                .panel(Matrix.black, border: search ? Matrix.green : Matrix.edge, radius: 9)
            }
            .padding(.horizontal, 14).padding(.top, 7)
            Tagline("HISTORY").padding(.leading, 18).padding(.top, 25).padding(.bottom, 10)
            ScrollViewReader { scroll in
                ScrollView {
                    LazyVStack(spacing: 5) {
                        let visible = store.visible
                        if visible.isEmpty {
                            Text("No matching chats.").font(Matrix.ui(14)).foregroundStyle(Matrix.quiet).padding(12)
                        }
                        ForEach(visible) { chat in
                            HistoryRow(chat: chat, active: store.archive.selected == chat.id,
                                       drafted: store.hasDraft(chat.id), writable: store.warning == nil,
                                       select: { select(chat.id) }, remove: { remove(chat) })
                                .id(chat.id)
                                .disabled(store.generating)
                        }
                    }
                    .padding(.horizontal, 10).padding(.vertical, 3)
                }
                .onChange(of: store.archive.selected) { _, selected in
                    if let selected { scroll.scrollTo(selected) }
                }
            }
            Matrix.edge.frame(height: 1)
            if store.endpoint.service == .oracle {
                Button { portal.show(store.endpoint) } label: {
                    Label("Oracle Workspace", systemImage: "square.grid.2x2")
                        .frame(maxWidth: .infinity, alignment: .leading)
                }
                .buttonStyle(MatrixButton()).padding(.horizontal, 13).padding(.top, 11)
                .disabled(store.generating)
            }
            Button(action: setup) {
                HStack {
                    Image(systemName: "gearshape")
                    Text("Settings")
                    Spacer()
                    Text("⌘ ,").font(.system(size: 12))
                }
            }
            .buttonStyle(MatrixButton(.quiet)).disabled(store.generating)
            .padding(.horizontal, 10).padding(.top, 11)
            Text("NATIVE   /   1.0.0")
                .font(Matrix.mono(12)).foregroundStyle(Matrix.quiet)
                .padding(.leading, 18).padding(.bottom, 16).padding(.top, 6)
        }
        .background(Matrix.sidebar.ignoresSafeArea())
    }
}

private struct HistoryRow: View {
    let chat: Conversation
    let active: Bool
    let drafted: Bool
    let writable: Bool
    let select: () -> Void
    let remove: () -> Void
    @ViewState private var hover = false
    var body: some View {
        HStack(spacing: 1) {
            Button(action: select) {
                VStack(alignment: .leading, spacing: 4) {
                    Text(verbatim: chat.title).font(Matrix.ui(15, bold: active)).lineLimit(1)
                        .foregroundStyle(active ? Matrix.green : Matrix.ink)
                    HStack(spacing: 5) {
                        if drafted { Text("Draft").foregroundStyle(Matrix.green) }
                        Text(chat.updated, style: .date).lineLimit(1)
                        Text("· \(chat.endpoint.port.description)")
                    }
                    .font(Matrix.mono(12)).foregroundStyle(Matrix.quiet)
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(.leading, 10).padding(.vertical, 9).contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityAddTraits(active ? .isSelected : [])
            .help(chat.title)
            if active || hover {
                IconAction("trash", "Delete chat", action: remove).disabled(!writable)
            }
        }
        .padding(.trailing, 3)
        .panel(active ? Matrix.selected : (hover ? Matrix.panel : Color.clear),
               border: active ? Matrix.edge : Color.clear, radius: 9)
        .onHover { hover = $0 }
    }
}

struct ServerSetup: View {
    @Environment(\.dismiss) private var dismiss
    @AppStorage("digitalRain") private var rain = true
    @ViewState private var service: Service
    @ViewState private var port: String
    let apply: (Endpoint) -> Void
    init(initial: Endpoint, apply: @escaping (Endpoint) -> Void) {
        _service = ViewState(initialValue: initial.service)
        _port = ViewState(initialValue: String(initial.port))
        self.apply = apply
    }
    private var endpoint: Endpoint? { Endpoint.parse(port, service: service) }
    var body: some View {
        VStack(alignment: .leading, spacing: 13) {
            HStack(spacing: 12) {
                OracleMark(size: 36)
                Text("Server settings").font(Matrix.ui(25, bold: true))
            }
            Text("Connect to a server running on this Mac. Choose a port you trust. Oracle sends your question and recent conversation to the selected server when you press Send.")
                .font(Matrix.ui(15)).foregroundStyle(Matrix.quiet)
                .fixedSize(horizontal: false, vertical: true)
            Picker("Server type", selection: $service) {
                ForEach(Service.allCases) { type in Text(type.label).tag(type) }
            }
            .pickerStyle(.segmented)
            HStack(spacing: 9) {
                Text("http://127.0.0.1:").font(Matrix.mono(16))
                TextField("Port", text: $port)
                    .textFieldStyle(.plain).font(Matrix.mono(16)).frame(width: 72)
                    .padding(8).panel(Matrix.black, border: endpoint == nil ? Matrix.alert : Matrix.edge, radius: 7)
                Spacer()
                Button("Oracle 8484") { service = .oracle; port = "8484" }
                    .buttonStyle(MatrixButton())
                Button("Java 18484") { service = .oracle; port = "18484" }
                    .buttonStyle(MatrixButton())
            }
            if let endpoint {
                Text(verbatim: endpoint.origin + (service == .oracle ? "/api/models" : "/v1/models"))
                    .font(Matrix.mono(14)).foregroundStyle(Matrix.green)
            } else {
                Text("Enter a port from 1 to 65535.").foregroundStyle(Matrix.alert)
            }
            Text("Changing servers keeps earlier chats attached to their original port. Only servers allowing local access without a key are supported. The server controls its own logging and model routing.")
                .font(Matrix.ui(14)).foregroundStyle(Matrix.quiet)
                .fixedSize(horizontal: false, vertical: true)
            Matrix.edge.frame(height: 1)
            if let endpoint, service == .oracle {
                OracleTools(endpoint: endpoint).id(endpoint.port)
            }
            Toggle("Digital rain on the welcome screen", isOn: $rain)
                .toggleStyle(.switch)
            HStack {
                Spacer()
                Button("Close") { dismiss() }.buttonStyle(MatrixButton()).keyboardShortcut(.cancelAction)
                Button("Connect") {
                    if let endpoint { apply(endpoint); dismiss() }
                }
                .buttonStyle(MatrixButton(.accent))
                .disabled(endpoint == nil)
                .keyboardShortcut(.defaultAction)
            }
        }
        .font(Matrix.ui(15)).foregroundStyle(Matrix.ink).tint(Matrix.green)
        .padding(26).frame(width: 532)
        .background(Matrix.sidebar).preferredColorScheme(.dark)
    }
}

