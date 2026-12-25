import SwiftUI

/// The three choices behind "Permissions" in the "+" sheet, what the chosen one means, and the
/// person's own list of what is always asked about. Nothing changes before the button is tapped.
/// A PC with an Oracle from before 3.8 has the first two choices and no list.
struct PermissionsView: View {
    @Environment(AppModel.self) private var app
    @Environment(\.dismiss) private var dismiss
    @State private var choice: Permissions.Mode
    @State private var list: String
    @State private var saving = false

    init(status: OracleStatus?) {
        _choice = State(initialValue: Permissions.mode(status))
        _list = State(initialValue: status?.approvals?.alwaysAsk ?? "")
    }

    var body: some View {
        List {
            Section {
                ForEach(Permissions.choices(app.status)) { mode in
                    row(mode)
                }
            } footer: {
                if !choice.note.isEmpty {
                    Text(verbatim: choice.note)
                        .font(.footnote)
                        .foregroundStyle(choice == .bypass ? Theme.text : Theme.textSecondary)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            .listRowBackground(Theme.surface)

            if Permissions.hasBypass(app.status) {
                Section {
                    TextField(Permissions.listExample, text: $list, axis: .vertical)
                        .font(.body)
                        .foregroundStyle(Theme.text)
                        .autocorrectionDisabled()
                        .textInputAutocapitalization(.never)
                        .accessibilityLabel(Permissions.list)
                } header: {
                    Text(Permissions.list)
                        .font(.caption.weight(.medium))
                        .foregroundStyle(Theme.textTertiary)
                } footer: {
                    Text(Permissions.listHelp)
                        .font(.footnote)
                        .foregroundStyle(Theme.textSecondary)
                }
                .listRowBackground(Theme.surface)
            }
        }
        .listStyle(.insetGrouped)
        .scrollContentBackground(.hidden)
        .background(Theme.bg)
        .navigationTitle(Permissions.title)
        .navigationBarTitleDisplayMode(.inline)
        .safeAreaInset(edge: .bottom, spacing: 0) {
            saveButton
        }
    }

    private func row(_ mode: Permissions.Mode) -> some View {
        Button {
            Haptics.selection()
            choice = mode
        } label: {
            HStack(spacing: Theme.Space.sm) {
                VStack(alignment: .leading, spacing: 2) {
                    Text(mode.name)
                        .font(.body)
                        .foregroundStyle(Theme.text)
                    Text(mode.help)
                        .font(.footnote)
                        .foregroundStyle(Theme.textSecondary)
                        .fixedSize(horizontal: false, vertical: true)
                }
                Spacer(minLength: Theme.Space.xs)
                if choice == mode {
                    Image(systemName: "checkmark")
                        .font(.body.weight(.semibold))
                        .foregroundStyle(Theme.accent)
                }
            }
            .frame(minHeight: 52)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityAddTraits(choice == mode ? [.isSelected] : [])
    }

    private var saveButton: some View {
        let now = Permissions.mode(app.status)
        return Button {
            save()
        } label: {
            Text(choice == now ? Permissions.Mode.ask.confirm : choice.confirm)
        }
        .buttonStyle(PrimaryButtonStyle())
        .disabled(saving)
        .padding(.horizontal, Theme.Space.md)
        .padding(.vertical, Theme.Space.sm)
        .background(Theme.bg)
    }

    private func save() {
        guard let change = Permissions.change(to: choice, list: list, from: app.status) else {
            dismiss()
            return
        }
        saving = true
        Task { @MainActor in
            let done = await app.setApprovals(change)
            saving = false
            if done { dismiss() }
        }
    }
}
