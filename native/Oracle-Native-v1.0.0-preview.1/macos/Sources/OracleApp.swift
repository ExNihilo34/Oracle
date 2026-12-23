import SwiftUI
import AppKit

extension Notification.Name {
    static let oracleSearch = Notification.Name("OracleSearch")
    static let oracleNew = Notification.Name("OracleNew")
    static let oracleSettings = Notification.Name("OracleSettings")
}

@main @MainActor
struct OracleApp: App {
    @StateObject private var store = ChatStore()

    var body: some Scene {
        Window("Oracle", id: "oracle.workspace") {
            Workspace(store: store)
        }
        .windowStyle(.hiddenTitleBar)
        .windowResizability(.contentMinSize)
        .defaultSize(width: 1160, height: 780)
        .commands {
            CommandGroup(replacing: .newItem) {
                Button("New Chat") { NotificationCenter.default.post(name: .oracleNew, object: nil) }
                    .keyboardShortcut("n", modifiers: .command)
                    .disabled(store.generating)
                Button("Search Chats") { NotificationCenter.default.post(name: .oracleSearch, object: nil) }
                    .keyboardShortcut("f", modifiers: .command)
            }
            CommandGroup(replacing: .appSettings) {
                Button("Settings…") { NotificationCenter.default.post(name: .oracleSettings, object: nil) }
                    .keyboardShortcut(",", modifiers: .command)
                    .disabled(store.generating)
            }
        }
    }
}

