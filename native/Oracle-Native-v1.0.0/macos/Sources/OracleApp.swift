import SwiftUI
import AppKit

extension Notification.Name {
    static let oracleSearch = Notification.Name("OracleSearch")
    static let oracleNew = Notification.Name("OracleNew")
    static let oracleSettings = Notification.Name("OracleSettings")
    static let oracleConnection = Notification.Name("OracleConnection")
}

@main @MainActor
struct OracleApp: App {
    @StateObject private var store = ChatStore()
    @StateObject private var portal = Portal()

    private func execute(_ action: DesktopAction, native name: Notification.Name) {
        if portal.native { NotificationCenter.default.post(name: name, object: nil) }
        else if portal.ready { portal.show(store.endpoint, action: action) }
        else { NotificationCenter.default.post(name: .oracleConnection, object: nil) }
    }

    var body: some Scene {
        Window("Oracle", id: "oracle.workspace") {
            Desktop(portal: portal, store: store)
        }
        .windowToolbarStyle(.unifiedCompact)
        .windowResizability(.contentMinSize)
        .defaultSize(width: 1160, height: 780)
        .commands {
            CommandGroup(replacing: .newItem) {
                Button("New Chat") { execute(.new, native: .oracleNew) }
                    .keyboardShortcut("n", modifiers: .command)
                    .disabled(store.generating)
                Button("Search Chats") { execute(.search, native: .oracleSearch) }
                    .keyboardShortcut("f", modifiers: .command)
                if portal.native {
                    Button("Attach Picture…") { NativeFiles.choose(for: store) }
                        .keyboardShortcut("o", modifiers: .command)
                        .disabled(store.generating || !store.compatible || store.importing)
                    Button("Export Chat as Markdown…") { NativeFiles.export(store) }
                        .keyboardShortcut("e", modifiers: [.shift, .command])
                        .disabled(store.generating || store.current?.exchanges.isEmpty != false)
                }
            }
            CommandGroup(replacing: .appSettings) {
                Button("Settings…") { execute(.settings, native: .oracleSettings) }
                    .keyboardShortcut(",", modifiers: .command)
                    .disabled(store.generating)
                Button("Server Connection…") {
                    NotificationCenter.default.post(name: .oracleConnection, object: nil)
                }
                .keyboardShortcut(",", modifiers: [.shift, .command]).disabled(store.generating)
            }
            CommandMenu("Workspace") {
                Button("Oracle Workspace") { portal.show(store.endpoint) }
                    .keyboardShortcut("1", modifiers: .command)
                    .disabled(store.endpoint.service != .oracle || store.generating)
                Button("Native Chat") { portal.useNative() }
                    .keyboardShortcut("2", modifiers: .command)
                Divider()
                ForEach([DesktopAction.projects, .monitor, .models, .council, .tools, .voice, .machines]) { action in
                    Button(action.rawValue) { portal.show(store.endpoint, action: action) }
                        .disabled(store.endpoint.service != .oracle || store.generating)
                }
            }
        }
    }
}

