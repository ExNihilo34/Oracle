import SwiftUI
import UIKit

/// Hands iOS's "your background download finished" wake-up to the model downloads.
final class OracleAppDelegate: NSObject, UIApplicationDelegate {
    func application(_ application: UIApplication, handleEventsForBackgroundURLSession identifier: String,
                     completionHandler: @escaping () -> Void) {
        guard identifier == PhoneDownloads.sessionId else {
            completionHandler()
            return
        }
        PhoneDownloads.backgroundCompletion = completionHandler
    }
}

@main
struct OracleApp: App {
    @UIApplicationDelegateAdaptor(OracleAppDelegate.self) private var delegate
    @State private var model = AppModel()

    var body: some Scene {
        WindowGroup {
            RootView()
                .environment(model)
        }
    }
}

/// Chooses between the Connect screen and the app, and watches the app's lifecycle.
struct RootView: View {
    @Environment(AppModel.self) private var app
    @Environment(\.scenePhase) private var scenePhase
    @State private var wasInBackground = false

    var body: some View {
        ZStack {
            Theme.bg.ignoresSafeArea()
            switch app.phase {
            case .connect:
                ConnectView()
                    .transition(.opacity)
            case .main:
                MainView()
                    .transition(.opacity)
            }
        }
        .animation(.easeInOut(duration: 0.25), value: app.phase)
        .preferredColorScheme(.dark)
        .tint(Theme.accent)
        .onChange(of: scenePhase) { _, newPhase in
            if newPhase == .background {
                wasInBackground = true
            } else if newPhase == .active && wasInBackground {
                wasInBackground = false
                app.sceneBecameActive()
            }
        }
    }
}
