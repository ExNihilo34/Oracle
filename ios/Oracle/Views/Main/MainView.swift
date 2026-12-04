import SwiftUI
import UIKit

/// The signed-in app: a slide-in drawer on iPhone, a split view on iPad.
struct MainView: View {
    @Environment(AppModel.self) private var app
    @Environment(\.horizontalSizeClass) private var sizeClass

    var body: some View {
        @Bindable var app = app
        Group {
            if sizeClass == .regular {
                SplitShell()
            } else {
                DrawerShell()
            }
        }
        .sheet(isPresented: $app.showSettings) {
            SettingsView()
                .environment(app)
        }
        .sheet(isPresented: $app.showModelPicker) {
            ModelPickerSheet()
                .environment(app)
        }
        .alert("Rename chat", isPresented: renameBinding, presenting: app.renaming) { ref in
            TextField("Chat name", text: $app.renameText)
            Button("Cancel", role: .cancel) {}
            Button("Save") {
                app.rename(ref, to: app.renameText)
            }
        } message: { _ in
            Text("Give this chat a short, clear name.")
        }
        .alert("Delete this chat?", isPresented: deleteBinding, presenting: app.deleting) { ref in
            Button("Delete", role: .destructive) {
                app.delete(ref)
            }
            Button("Cancel", role: .cancel) {}
        } message: { ref in
            Text("“\(ref.title)” will be deleted from your PC and all your devices.")
        }
        // Sheets show the toast themselves (they cover this screen), so it is hidden here meanwhile.
        .modifier(ToastHost(topPadding: 52, isActive: !app.showSettings && !app.showModelPicker))
        .task {
            app.start()
        }
    }

    private var renameBinding: Binding<Bool> {
        Binding(
            get: { app.renaming != nil },
            set: { isPresented in
                if !isPresented { app.renaming = nil }
            }
        )
    }

    private var deleteBinding: Binding<Bool> {
        Binding(
            get: { app.deleting != nil },
            set: { isPresented in
                if !isPresented { app.deleting = nil }
            }
        )
    }
}

// MARK: - iPad

private struct SplitShell: View {
    @State private var columns: NavigationSplitViewVisibility = .all

    var body: some View {
        NavigationSplitView(columnVisibility: $columns) {
            SidebarView(onNavigate: {})
                .navigationSplitViewColumnWidth(min: 260, ideal: 300, max: 360)
        } detail: {
            NavigationStack {
                ChatScreen(onOpenSidebar: nil)
            }
        }
        .navigationSplitViewStyle(.balanced)
    }
}

// MARK: - iPhone

/// The drawer: the chat list slides in from the left and pushes the chat aside.
@MainActor
private struct DrawerShell: View {
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @State private var isOpen = false
    @State private var dragOffset: CGFloat = 0

    var body: some View {
        GeometryReader { proxy in
            let width = min(proxy.size.width * 0.84, 360)
            let shown = openAmount(width: width)
            ZStack(alignment: .leading) {
                NavigationStack {
                    ChatScreen(onOpenSidebar: openDrawer)
                }
                .offset(x: shown)
                .overlay {
                    scrim(width: width, shown: shown)
                }
                .overlay(alignment: .leading) {
                    edgeHandle(width: width)
                }
                .accessibilityHidden(isOpen)

                NavigationStack {
                    SidebarView(onNavigate: closeDrawer)
                }
                .frame(width: width)
                .offset(x: shown - width)
                .accessibilityHidden(!isOpen)
            }
            .frame(width: proxy.size.width, height: proxy.size.height, alignment: .leading)
        }
    }

    private func openAmount(width: CGFloat) -> CGFloat {
        let base: CGFloat = isOpen ? width : 0
        return max(0, min(width, base + dragOffset))
    }

    @ViewBuilder
    private func scrim(width: CGFloat, shown: CGFloat) -> some View {
        if shown > 0 {
            Color.black
                .opacity(0.5 * Double(shown / width))
                .offset(x: shown)
                .ignoresSafeArea()
                .contentShape(Rectangle())
                .onTapGesture { closeDrawer() }
                .gesture(closeDrag(width: width))
                .accessibilityLabel("Close chats")
                .accessibilityAddTraits(.isButton)
        }
    }

    /// A thin strip along the left edge (below the navigation bar) that opens the drawer.
    @ViewBuilder
    private func edgeHandle(width: CGFloat) -> some View {
        if !isOpen {
            VStack(spacing: 0) {
                Spacer().frame(height: 110)
                Color.clear
                    .frame(width: 16)
                    .contentShape(Rectangle())
                    .gesture(openDrag(width: width))
            }
        }
    }

    private func openDrag(width: CGFloat) -> some Gesture {
        DragGesture(minimumDistance: 12)
            .onChanged { value in
                dragOffset = max(0, value.translation.width)
            }
            .onEnded { value in
                let shouldOpen = value.translation.width > width * 0.33 || value.predictedEndTranslation.width > width * 0.6
                settle(opened: shouldOpen)
            }
    }

    private func closeDrag(width: CGFloat) -> some Gesture {
        DragGesture(minimumDistance: 12)
            .onChanged { value in
                dragOffset = min(0, value.translation.width)
            }
            .onEnded { value in
                let shouldClose = value.translation.width < -width * 0.33 || value.predictedEndTranslation.width < -width * 0.6
                settle(opened: !shouldClose)
            }
    }

    private func openDrawer() {
        UIApplication.shared.sendAction(#selector(UIResponder.resignFirstResponder), to: nil, from: nil, for: nil)
        settle(opened: true)
    }

    private func closeDrawer() {
        settle(opened: false)
    }

    private func settle(opened: Bool) {
        withAnimation(reduceMotion ? .easeOut(duration: 0.12) : Theme.Motion.drawer) {
            isOpen = opened
            dragOffset = 0
        }
    }
}
