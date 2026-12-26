import SwiftUI

/// What opens after the tools sheet has closed (one sheet at a time).
enum ToolsFollowUp: Equatable {
    case camera
    case photos
    case files
    case paste
    case models
}

/// The "+" sheet of the message box on a PC that lists "tools" (design 1.1, "The tools menu"):
/// Camera, Photos, Files (and Paste, when a picture was copied), then the `Web search` switch of this chat with the reason when it can't be used,
/// and the note the first time it is switched on. Screen control has no row here: it can only be
/// switched on at the PC itself. There is no "Tool settings" row either (the app changes no
/// settings).
struct ToolsSheet: View {
    @Environment(AppModel.self) private var app
    @Environment(\.dismiss) private var dismiss
    let controller: ChatController
    @Binding var followUp: ToolsFollowUp?
    @AppStorage("oracle.webNoteSeen") private var noteSeen = false
    @State private var showNote = false

    static let noPictures = "This model can't see pictures."
    static let noTools = "This model can't use tools."
    static let masterOff = "Web search is turned off on your PC: Settings → Tools."
    static let webNote = "The words the model searches for go to a search service (Parallel, Exa or Tavily unless you set your own), and the sites it reads see your internet address, as when you browse. Your chats stay on this PC. The PC does the searching."

    var body: some View {
        NavigationStack {
            List {
                Section {
                    photoTiles
                }
                .listRowInsets(EdgeInsets())
                .listRowBackground(Color.clear)

                Section {
                    webRow
                    if showNote && controller.webSwitch {
                        Text(ToolsSheet.webNote)
                            .font(.footnote)
                            .foregroundStyle(Theme.textSecondary)
                            .fixedSize(horizontal: false, vertical: true)
                            .padding(.vertical, 4)
                            .accessibilityAddTraits(.isStaticText)
                    }
                } header: {
                    Text("Tools")
                        .font(.caption.weight(.medium))
                        .foregroundStyle(Theme.textTertiary)
                }
                .listRowBackground(Theme.surface)

                if Permissions.shown(app.status) {
                    Section {
                        permissionsRow
                    }
                    .listRowBackground(Theme.surface)
                }
            }
            .listStyle(.insetGrouped)
            .scrollContentBackground(.hidden)
            .navigationTitle("Add pictures and tools")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .confirmationAction) {
                    Button("Done") { dismiss() }
                        .fontWeight(.semibold)
                }
            }
            .toolbarBackground(Theme.bg, for: .navigationBar)
            .toolbarBackground(.visible, for: .navigationBar)
        }
        .task {
            // The master switch may have changed on the PC since the app last asked.
            await app.loadSettings()
        }
        .presentationDetents([.medium, .large])
        .presentationDragIndicator(.visible)
        .presentationBackground(Theme.bg)
        .presentationCornerRadius(Theme.Radius.dialog)
    }

    // MARK: Photos

    /// Large buttons beside each other, as in the Claude app.
    private var photoTiles: some View {
        let canSee = app.visionAvailable
        return VStack(alignment: .leading, spacing: Theme.Space.xs) {
            HStack(spacing: Theme.Space.xs) {
                if UIImagePickerController.isSourceTypeAvailable(.camera) {
                    tile("Camera", icon: "camera", .camera)
                }
                tile("Photos", icon: "photo.on.rectangle", .photos)
                tile("Files", icon: "folder", .files)
                if UIPasteboard.general.hasImages {
                    tile("Paste", icon: "doc.on.clipboard", .paste)
                }
            }
            .disabled(!canSee || controller.photoRoom == 0)
            if !canSee {
                Text(ToolsSheet.noPictures)
                    .font(.footnote)
                    .foregroundStyle(Theme.textTertiary)
            }
        }
    }

    private func tile(_ title: String, icon: String, _ next: ToolsFollowUp) -> some View {
        let usable = app.visionAvailable && controller.photoRoom > 0
        return Button {
            followUp = next
            dismiss()
        } label: {
            VStack(spacing: Theme.Space.xs) {
                Image(systemName: icon)
                    .font(.title3.weight(Theme.iconWeight))
                Text(title)
                    .font(.subheadline)
                    .lineLimit(1)
                    .minimumScaleFactor(0.8)
            }
            .foregroundStyle(usable ? Theme.text : Theme.textTertiary)
            .frame(maxWidth: .infinity, minHeight: 84)
            .background(RoundedRectangle(cornerRadius: Theme.Radius.card, style: .continuous).fill(Theme.surface))
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel(title)
    }

    // MARK: Permissions

    private var permissionsRow: some View {
        let mode = Permissions.mode(app.status)
        return NavigationLink {
            PermissionsView(status: app.status)
        } label: {
            HStack(spacing: Theme.Space.sm) {
                Image(systemName: "checkmark.shield")
                    .font(.body.weight(Theme.iconWeight))
                    .foregroundStyle(Theme.textSecondary)
                    .frame(width: 24)
                VStack(alignment: .leading, spacing: 2) {
                    Text(Permissions.title)
                        .font(.body)
                        .foregroundStyle(Theme.text)
                    Text(mode.short)
                        .font(.footnote)
                        .foregroundStyle(Theme.textSecondary)
                }
                Spacer(minLength: Theme.Space.xs)
                Text(mode.name)
                    .font(.subheadline.weight(.medium))
                    .foregroundStyle(mode.color)
            }
            .frame(minHeight: 52)
        }
    }

    // MARK: Web search

    /// Why the switch can't be used now, and whether "Choose a model" is the way out.
    private var webBlocked: (text: String, chooseModel: Bool)? {
        if app.webSearchMaster == false {
            return (ToolsSheet.masterOff, false)
        }
        if app.status?.model.tools == false {
            return (ToolsSheet.noTools, true)
        }
        return nil
    }

    private var webBinding: Binding<Bool> {
        Binding(
            get: { controller.webSwitch && app.webSearchMaster != false },
            set: { on in
                if on && !noteSeen {
                    noteSeen = true
                    showNote = true
                }
                Haptics.selection()
                Task { @MainActor in await controller.setWeb(on) }
            }
        )
    }

    @ViewBuilder
    private var webRow: some View {
        let blocked = webBlocked
        VStack(alignment: .leading, spacing: 6) {
            Toggle(isOn: webBinding) {
                HStack(spacing: Theme.Space.sm) {
                    Image(systemName: "globe")
                        .font(.body.weight(Theme.iconWeight))
                        .foregroundStyle(blocked == nil ? Theme.textSecondary : Theme.textTertiary)
                        .frame(width: 24)
                    VStack(alignment: .leading, spacing: 2) {
                        Text("Web search")
                            .font(.body)
                            .foregroundStyle(blocked == nil ? Theme.text : Theme.textTertiary)
                        Text("Look things up on the internet")
                            .font(.footnote)
                            .foregroundStyle(blocked == nil ? Theme.textSecondary : Theme.textTertiary)
                    }
                }
            }
            .tint(Theme.accent)
            .disabled(blocked != nil)
            .frame(minHeight: 52)
            .accessibilityHint(blocked?.text ?? "")

            if let blocked {
                HStack(alignment: .firstTextBaseline, spacing: Theme.Space.xs) {
                    Text(blocked.text)
                        .font(.footnote)
                        .foregroundStyle(Theme.textTertiary)
                        .fixedSize(horizontal: false, vertical: true)
                    if blocked.chooseModel {
                        Button {
                            followUp = .models
                            dismiss()
                        } label: {
                            Text(Effort.chooseModel)
                                .font(.footnote.weight(.medium))
                                .foregroundStyle(Theme.accent)
                                .frame(minHeight: 44)
                                .contentShape(Rectangle())
                        }
                        .buttonStyle(.plain)
                    }
                }
                .padding(.leading, 24 + Theme.Space.sm)
            }
        }
    }
}

/// The icon-only pill of the message box while web search is on in this chat: an accent globe
/// in a soft accent circle. Tapping it turns web search off.
struct WebSearchPill: View {
    let controller: ChatController

    var body: some View {
        Button {
            Haptics.selection()
            Task { @MainActor in await controller.setWeb(false) }
        } label: {
            Image(systemName: "globe")
                .font(.callout.weight(Theme.iconWeight))
                .imageScale(.medium)
                .dynamicTypeSize(...DynamicTypeSize.accessibility1)
                .foregroundStyle(Theme.accent)
                .frame(width: 32, height: 32)
                .background(Circle().fill(Theme.accentSubtle))
                .frame(width: 44, height: 44)
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel("Web search is on. Turn off")
    }
}

extension Permissions.Mode {
    /// Bypass doesn't look like the tools that are on: nearly nothing is asked about.
    var color: Color {
        switch self {
        case .ask: return Theme.textSecondary
        case .auto: return Theme.accent
        case .bypass: return Theme.warning
        }
    }
}

/// The icon-only pill of the message box while Auto or Bypass is on: it shows on every device that
/// Oracle may go ahead by itself. Tapping it goes back to asking every time.
struct PermissionsPill: View {
    @Environment(AppModel.self) private var app

    var body: some View {
        let mode = Permissions.mode(app.status)
        Button {
            Haptics.selection()
            Task { @MainActor in await app.setApprovals(ApprovalsChange(mode: Permissions.Mode.ask.rawValue)) }
        } label: {
            Image(systemName: "checkmark.shield")
                .font(.callout.weight(Theme.iconWeight))
                .imageScale(.medium)
                .dynamicTypeSize(...DynamicTypeSize.accessibility1)
                .foregroundStyle(mode.color)
                .frame(width: 32, height: 32)
                .background(Circle().fill(mode.color.opacity(0.14)))
                .frame(width: 44, height: 44)
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel(mode.turnOff)
    }
}
