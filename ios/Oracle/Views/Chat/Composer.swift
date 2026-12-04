import PhotosUI
import SwiftUI

/// The composer pinned to the bottom of the chat, plus the one-line note under it.
struct ComposerBar: View {
    let controller: ChatController
    var focus: FocusState<Bool>.Binding

    var body: some View {
        VStack(spacing: Theme.Space.xs) {
            ComposerBox(controller: controller, focus: focus)
            ComposerNote(controller: controller)
        }
        .padding(.horizontal, Theme.Space.sm)
        .padding(.top, Theme.Space.xs)
        .padding(.bottom, Theme.Space.xs)
        .frame(maxWidth: 768)
        .frame(maxWidth: .infinity)
        .background(
            LinearGradient(
                gradient: Gradient(stops: [
                    Gradient.Stop(color: Theme.bg.opacity(0), location: 0),
                    Gradient.Stop(color: Theme.bg, location: 0.28),
                ]),
                startPoint: .top,
                endPoint: .bottom
            )
            .ignoresSafeArea(edges: .bottom)
        )
    }
}

private struct ComposerBox: View {
    @Environment(AppModel.self) private var app
    @Bindable var controller: ChatController
    var focus: FocusState<Bool>.Binding
    @State private var pickerItems: [PhotosPickerItem] = []

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            if !controller.attachments.isEmpty {
                AttachmentStrip(controller: controller)
            }
            TextField(
                "Message",
                text: $controller.draft,
                prompt: Text("How can I help you today?").foregroundColor(Theme.textTertiary),
                axis: .vertical
            )
            .font(.body)
            .foregroundStyle(Theme.text)
            .tint(Theme.accent)
            .lineLimit(1...8)
            .focused(focus)
            .padding(.horizontal, 6)
            .accessibilityLabel("Message")

            HStack(spacing: Theme.Space.xxs) {
                attachButton
                Spacer(minLength: Theme.Space.xs)
                ModelButton()
                SendButton(controller: controller)
            }
        }
        // The bottom row's buttons have 44 pt touch areas around 32 pt circles: these insets
        // line the "+" circle up with the text and leave the same 10 pt around the Send circle.
        .padding(.leading, 8)
        .padding(.trailing, 4)
        .padding(.top, 12)
        .padding(.bottom, 4)
        .background(
            RoundedRectangle(cornerRadius: Theme.Radius.composer, style: .continuous)
                .fill(Theme.surface)
        )
        .overlay(
            RoundedRectangle(cornerRadius: Theme.Radius.composer, style: .continuous)
                // `border` turns strong by itself under Increase Contrast (see Theme).
                .strokeBorder(focus.wrappedValue ? Theme.borderStrong : Theme.border, lineWidth: 1)
        )
        .shadow(color: Color.black.opacity(0.25), radius: 10, x: 0, y: 4)
        .animation(Theme.Motion.quick, value: focus.wrappedValue)
        .onChange(of: pickerItems) { _, items in
            loadImages(items)
        }
    }

    @ViewBuilder
    private var attachButton: some View {
        if app.visionAvailable {
            PhotosPicker(selection: $pickerItems, maxSelectionCount: 4, matching: .images) {
                Image(systemName: "plus")
            }
            .buttonStyle(IconButtonStyle())
            .disabled(controller.attachments.count >= 8)
            .accessibilityLabel("Add photos")
        } else {
            Button {
                app.showToast("This model can't see images. Choose a model with vision to add photos.", icon: "photo")
            } label: {
                Image(systemName: "plus")
                    .opacity(0.5)
            }
            .buttonStyle(IconButtonStyle())
            .accessibilityLabel("Add photos")
            .accessibilityHint("Not available with this model")
        }
    }

    private func loadImages(_ items: [PhotosPickerItem]) {
        guard !items.isEmpty else { return }
        pickerItems = []
        let target = controller
        Task { @MainActor in
            for item in items {
                if target.attachments.count >= 8 { break }
                guard let data = try? await item.loadTransferable(type: Data.self) else { continue }
                let encoded = await Task.detached(priority: .userInitiated) {
                    ImageEncoder.encode(data)
                }.value
                if let encoded {
                    target.attachments.append(ImageEncoder.attachment(from: encoded))
                }
            }
        }
    }
}

/// Picked photos as 56 pt rounded thumbnails, each with a remove button.
private struct AttachmentStrip: View {
    let controller: ChatController

    var body: some View {
        ScrollView(.horizontal, showsIndicators: false) {
            HStack(spacing: Theme.Space.xs) {
                ForEach(controller.attachments) { attachment in
                    thumbnail(attachment)
                }
            }
            .padding(.top, 6)
            .padding(.trailing, 6)
        }
    }

    private func thumbnail(_ attachment: ImageAttachment) -> some View {
        Image(uiImage: attachment.thumbnail)
            .resizable()
            .scaledToFill()
            .frame(width: 56, height: 56)
            .clipShape(RoundedRectangle(cornerRadius: Theme.Radius.card, style: .continuous))
            .overlay(
                RoundedRectangle(cornerRadius: Theme.Radius.card, style: .continuous)
                    .strokeBorder(Theme.border, lineWidth: 1)
            )
            .overlay(alignment: .topTrailing) {
                Button {
                    controller.attachments.removeAll { $0.id == attachment.id }
                } label: {
                    Image(systemName: "xmark")
                        .font(.system(size: 10, weight: Theme.iconWeight))
                        .foregroundStyle(Theme.text)
                        .frame(width: 20, height: 20)
                        .background(Circle().fill(Theme.surfaceRaised))
                        .overlay(Circle().strokeBorder(Theme.borderStrong, lineWidth: 1))
                        // A 44 pt touch area around the small badge.
                        .padding(12)
                        .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                // The padding moved the badge 12 pt inwards; this keeps it on the corner.
                .offset(x: 18, y: -18)
                .accessibilityLabel("Remove photo")
            }
    }
}

/// The model picker button inside the composer (ghost style).
private struct ModelButton: View {
    @Environment(AppModel.self) private var app

    var body: some View {
        Button {
            app.showModelPicker = true
        } label: {
            HStack(spacing: 4) {
                Text(label)
                    .font(.footnote.weight(.medium))
                    .lineLimit(1)
                    .truncationMode(.tail)
                if app.isModelLoading, let status = app.status {
                    Text(Format.percent(status.model.progress))
                        .font(Theme.Typeface.meta)
                        .monospacedDigit()
                        .foregroundStyle(Theme.warning)
                }
                Image(systemName: "chevron.down")
                    .font(.caption2.weight(Theme.iconWeight))
            }
            .foregroundStyle(Theme.textSecondary)
            .padding(.horizontal, Theme.Space.xs)
            .frame(maxWidth: 190, minHeight: 44)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel("Model: \(label)")
        .accessibilityHint("Choose a model")
    }

    private var label: String {
        let name = app.currentModelName
        return name.isEmpty ? "Choose model" : name
    }
}

/// Send (accent circle) or Stop (light circle with a dark square) while a reply is being written.
private struct SendButton: View {
    @Environment(AppModel.self) private var app
    let controller: ChatController

    var body: some View {
        if controller.isGenerating {
            Button {
                Task { @MainActor in await controller.stop() }
            } label: {
                ZStack {
                    Circle().fill(Theme.text)
                    RoundedRectangle(cornerRadius: 2, style: .continuous)
                        .fill(Theme.bg)
                        .frame(width: 10, height: 10)
                }
                .frame(width: 32, height: 32)
                .frame(width: 44, height: 44)
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityLabel("Stop")
        } else {
            Button {
                Task { @MainActor in await controller.send() }
            } label: {
                ZStack {
                    Circle().fill(isEnabled ? Theme.accent : Theme.active)
                    Image(systemName: "arrow.up")
                        .font(.system(size: 15, weight: Theme.iconWeight))
                        .foregroundStyle(isEnabled ? Theme.onAccent : Theme.textTertiary)
                }
                .frame(width: 32, height: 32)
                .frame(width: 44, height: 44)
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .disabled(!isEnabled)
            .animation(Theme.Motion.quick, value: isEnabled)
            .accessibilityLabel("Send")
        }
    }

    private var isEnabled: Bool {
        controller.canSend && app.hasModel
    }
}

/// The quiet line under the composer: model loading progress, a hint, or the privacy note.
private struct ComposerNote: View {
    @Environment(AppModel.self) private var app
    let controller: ChatController

    var body: some View {
        Group {
            if app.isModelLoading, let status = app.status {
                VStack(spacing: 6) {
                    Text("Loading \(status.model.displayName) · \(Format.percent(status.model.progress))")
                        .font(.caption)
                        .monospacedDigit()
                        .foregroundStyle(Theme.textTertiary)
                        .lineLimit(1)
                    ProgressLine(value: status.model.progress, color: Theme.warning)
                        .frame(maxWidth: 220)
                }
            } else if !app.hasModel {
                Button {
                    app.showModelPicker = true
                } label: {
                    Text("Choose a model to start chatting.")
                        .font(.caption)
                        .foregroundStyle(Theme.textSecondary)
                        .underline()
                }
                .buttonStyle(.plain)
            } else if controller.isEmpty {
                Text("Runs privately on your PC.")
                    .font(.caption)
                    .foregroundStyle(Theme.textTertiary)
            }
        }
        .frame(maxWidth: .infinity)
        .animation(Theme.Motion.menu, value: app.isModelLoading)
    }
}
