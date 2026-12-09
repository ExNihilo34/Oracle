import SwiftUI

/// Settings → On this iPhone: who answers, the models this iPhone can run (download, use,
/// delete) and how they answer.
struct PhoneModelsView: View {
    @Environment(AppModel.self) private var app
    @Environment(\.dismiss) private var dismiss
    /// Shown as its own sheet (with Done), or pushed inside Settings.
    var showsDone = false
    /// The first-start version: a choice of model first, "Not now" instead of Done.
    var intro = false
    @State private var deleting: PhoneRules.CatalogModel? = nil

    var body: some View {
        let phone = app.phone
        List {
            if intro {
                introSection(phone)
                modelsSection(phone)
                modeSection(phone)
            } else {
                modeSection(phone)
                modelsSection(phone)
            }
            thinkSection(phone)
            aboutSection
        }
        .listStyle(.insetGrouped)
        .scrollContentBackground(.hidden)
        .background(Theme.bg)
        .navigationTitle(intro ? "Welcome to offline mode" : "Offline mode")
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            if showsDone {
                ToolbarItem(placement: .confirmationAction) {
                    Button(intro && !phone.hasModel && !phone.isDownloading ? "Not now" : "Done") { dismiss() }
                        .fontWeight(.semibold)
                }
            }
        }
        .toolbarBackground(Theme.bg, for: .navigationBar)
        .toolbarBackground(.visible, for: .navigationBar)
        .confirmationDialog(
            deleting.map { "Delete \($0.name) from this iPhone?" } ?? "",
            isPresented: Binding(get: { deleting != nil }, set: { if !$0 { deleting = nil } }),
            titleVisibility: .visible,
            presenting: deleting
        ) { model in
            Button("Delete", role: .destructive) {
                phone.deleteModel(model.id)
            }
            Button("Cancel", role: .cancel) {}
        } message: { model in
            Text(verbatim: "This frees \(Format.bytes(model.bytes)). Your chats on this iPhone stay. You can download it again any time.")
        }
    }

    // MARK: Who answers

    private func modeSection(_ phone: PhoneBrain) -> some View {
        Section {
            ForEach(PhoneRules.Mode.allCases) { mode in
                Button {
                    phone.mode = mode
                    Haptics.selection()
                    app.phoneModeChanged()
                } label: {
                    HStack(alignment: .top, spacing: Theme.Space.sm) {
                        Image(systemName: phone.mode == mode ? "checkmark.circle.fill" : "circle")
                            .font(.body.weight(Theme.iconWeight))
                            .foregroundStyle(phone.mode == mode ? Theme.accent : Theme.textTertiary)
                        VStack(alignment: .leading, spacing: 2) {
                            Text(mode.title)
                                .foregroundStyle(Theme.text)
                            Text(mode.detail)
                                .font(.footnote)
                                .foregroundStyle(Theme.textTertiary)
                                .fixedSize(horizontal: false, vertical: true)
                        }
                        Spacer(minLength: 0)
                    }
                    .padding(.vertical, 2)
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityAddTraits(phone.mode == mode ? [.isSelected, .isButton] : [.isButton])
            }
        } header: {
            Header(title: "Who answers")
        }
        .listRowBackground(Theme.surface)
    }

    // MARK: First start

    private func introSection(_ phone: PhoneBrain) -> some View {
        Section {
            VStack(alignment: .leading, spacing: Theme.Space.sm) {
                HStack(spacing: Theme.Space.sm) {
                    LogoMark(size: 28)
                    Text("Keep chatting with no connection")
                        .font(.headline)
                        .foregroundStyle(Theme.text)
                }
                Text("Oracle can run a small model on this iPhone, for when your PC is out of reach. Pick one below; you can change it any time in Settings → Offline mode.")
                    .font(.subheadline)
                    .foregroundStyle(Theme.textSecondary)
                    .fixedSize(horizontal: false, vertical: true)
                Label {
                    Text(verbatim: "This iPhone has \(PhoneRules.memoryText(phone.physicalMemory)) of memory. Recommended: \(phone.recommendedModel.name).")
                } icon: {
                    Image(systemName: "iphone")
                        .foregroundStyle(Theme.accent)
                }
                .font(.footnote)
                .foregroundStyle(Theme.textSecondary)
            }
            .padding(.vertical, Theme.Space.xxs)
        }
        .listRowBackground(Theme.surface)
    }

    // MARK: Models

    private func modelsSection(_ phone: PhoneBrain) -> some View {
        Section {
            ForEach(PhoneRules.catalog) { model in
                PhoneModelRow(model: model, deleting: $deleting)
            }
        } header: {
            Header(title: "Models on this iPhone")
        } footer: {
            VStack(alignment: .leading, spacing: Theme.Space.xxs) {
                Text("Downloads use Wi-Fi only and keep going if you leave Oracle. Models stay on this iPhone and aren't included in iCloud backups.")
                if phone.usedBytes > 0 {
                    Text(verbatim: "Using \(Format.bytes(phone.usedBytes)) on this iPhone.")
                }
            }
            .font(.footnote)
            .foregroundStyle(Theme.textTertiary)
        }
        .listRowBackground(Theme.surface)
    }

    private func thinkSection(_ phone: PhoneBrain) -> some View {
        @Bindable var phone = phone
        return Section {
            Toggle(isOn: $phone.think) {
                VStack(alignment: .leading, spacing: 2) {
                    Text("Think before answering")
                        .foregroundStyle(Theme.text)
                    Text("Slower, but better at puzzles, maths and tricky questions.")
                        .font(.footnote)
                        .foregroundStyle(Theme.textTertiary)
                }
            }
            .tint(Theme.accent)
        } header: {
            Header(title: "Answers")
        }
        .listRowBackground(Theme.surface)
    }

    private var aboutSection: some View {
        Section {
            Text("A model on an iPhone is much smaller than the ones on your PC. It's good for quick questions, drafting and summaries, and works with no signal at all. It can't search the web, read files or use your projects, and long replies warm the phone and use battery.\n\nChats here are kept on this iPhone only. Your PC never sees them.")
                .font(.footnote)
                .foregroundStyle(Theme.textSecondary)
                .padding(.vertical, 2)
        } header: {
            Header(title: "Good to know")
        }
        .listRowBackground(Theme.surface)
    }
}

/// One model: its name and size, how it suits this iPhone, and Download / progress / Use /
/// In use.
struct PhoneModelRow: View {
    @Environment(AppModel.self) private var app
    let model: PhoneRules.CatalogModel
    @Binding var deleting: PhoneRules.CatalogModel?

    var body: some View {
        let phone = app.phone
        let installed = phone.installed.contains(model.id)
        let inUse = phone.activeModel?.id == model.id
        VStack(alignment: .leading, spacing: Theme.Space.xs) {
            HStack(alignment: .firstTextBaseline, spacing: Theme.Space.xs) {
                Text(verbatim: model.name)
                    .font(.body.weight(.medium))
                    .foregroundStyle(Theme.text)
                if phone.recommendedModel.id == model.id {
                    Text("Recommended")
                        .font(.caption2.weight(.semibold))
                        .foregroundStyle(Theme.accent)
                        .padding(.horizontal, 6)
                        .padding(.vertical, 2)
                        .background(Capsule().fill(Theme.accentSubtle))
                }
                Spacer(minLength: 0)
                Text(verbatim: Format.bytes(model.bytes))
                    .font(Theme.Typeface.meta)
                    .foregroundStyle(Theme.textTertiary)
            }
            Text(model.detail)
                .font(.footnote)
                .foregroundStyle(Theme.textTertiary)
                .fixedSize(horizontal: false, vertical: true)
            let fit = phone.fit(model)
            HStack(spacing: 5) {
                StatusDot(color: fit == .good ? Theme.accent : (fit == .tight ? Theme.warning : Theme.danger), size: 6)
                Text(fit.label)
                    .font(.caption)
                    .foregroundStyle(Theme.textSecondary)
            }
            .accessibilityElement(children: .combine)
            if let progress = phone.downloads[model.id] {
                ProgressLine(value: progress.fraction, color: Theme.accent)
                    .padding(.top, Theme.Space.xxs)
                HStack {
                    Text(verbatim: "\(Format.bytes(progress.received)) of \(Format.bytes(progress.total))")
                        .font(Theme.Typeface.meta)
                        .foregroundStyle(Theme.textTertiary)
                        .monospacedDigit()
                    Spacer()
                    Button("Cancel") {
                        phone.cancelDownload(model.id)
                    }
                    .font(.subheadline.weight(.medium))
                    .buttonStyle(.borderless)
                    .tint(Theme.textSecondary)
                }
            } else if installed {
                HStack {
                    if inUse {
                        Label("In use", systemImage: "checkmark.circle.fill")
                            .font(.subheadline.weight(.medium))
                            .foregroundStyle(Theme.accent)
                    } else {
                        Button("Use this model") {
                            phone.choose(model.id)
                        }
                        .font(.subheadline.weight(.medium))
                        .buttonStyle(.bordered)
                        .tint(Theme.accent)
                    }
                    Spacer()
                    Button {
                        deleting = model
                    } label: {
                        Image(systemName: "trash")
                            .font(.subheadline.weight(Theme.iconWeight))
                            .frame(width: 44, height: 44)
                            .contentShape(Rectangle())
                    }
                    .buttonStyle(.borderless)
                    .tint(Theme.textSecondary)
                    .accessibilityLabel("Delete \(model.name)")
                }
            } else {
                Button(fit == .tooBig ? "Needs an iPhone with more memory" : "Download") {
                    phone.download(model)
                }
                .font(.subheadline.weight(.medium))
                .buttonStyle(.bordered)
                .tint(Theme.accent)
                .disabled(fit == .tooBig)
                if let error = phone.downloadErrors[model.id] {
                    ErrorLine(text: error)
                }
            }
        }
        .padding(.vertical, Theme.Space.xxs)
    }
}

private struct Header: View {
    let title: String

    var body: some View {
        Text(title)
            .font(.caption.weight(.medium))
            .foregroundStyle(Theme.textTertiary)
            .textCase(nil)
    }
}
