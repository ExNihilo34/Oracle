import SwiftUI

/// The Context button of the message box, before Thinking (PCs that list "context"): the context
/// size of the current model. Its icon is accent when a size other than Auto is chosen; the sheet
/// lists Auto, the sizes the model takes and Max. Choosing one reloads the model.
struct ContextButton: View {
    @Environment(AppModel.self) private var app
    @State private var showSheet = false

    var body: some View {
        let model = app.status?.model ?? CurrentModel()
        let live = (model.state == "loaded" || model.state == "sleeping") ? model.contextSize : nil
        let word = ContextSize.buttonLabel(setting: model.contextSetting, max: model.contextMax, live: live)
        Button {
            showSheet = true
        } label: {
            Image(systemName: "doc.plaintext")
                .font(.footnote.weight(Theme.iconWeight))
                .foregroundStyle(model.contextSetting == ContextSize.auto ? Theme.textSecondary : Theme.accent)
                .padding(.horizontal, 4)
                .frame(minWidth: 44, minHeight: 44)
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel("Context size: \(word). Change")
        .sheet(isPresented: $showSheet) {
            ContextSheet()
                .environment(app)
        }
    }
}

private struct ContextSheet: View {
    @Environment(AppModel.self) private var app
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        let model = app.status?.model ?? CurrentModel()
        let current = ContextSize.checked(setting: model.contextSetting, max: model.contextMax)
        NavigationStack {
            List {
                Section {
                    ForEach(ContextSize.rows(setting: model.contextSetting, max: model.contextMax), id: \.value) { row in
                        Button {
                            dismiss()
                            if row.value != current {
                                Task { @MainActor in await app.setContextSize(row.value) }
                            }
                        } label: {
                            HStack(spacing: Theme.Space.sm) {
                                VStack(alignment: .leading, spacing: 2) {
                                    Text(row.label)
                                        .font(.body)
                                        .foregroundStyle(Theme.text)
                                    Text(row.help)
                                        .font(.footnote)
                                        .foregroundStyle(Theme.textSecondary)
                                }
                                Spacer(minLength: Theme.Space.xs)
                                if row.value == current {
                                    Image(systemName: "checkmark")
                                        .font(.body.weight(Theme.iconWeight))
                                        .foregroundStyle(Theme.accent)
                                }
                            }
                            .frame(minHeight: 44)
                            .contentShape(Rectangle())
                        }
                        .buttonStyle(.plain)
                        .accessibilityAddTraits(row.value == current ? [.isSelected] : [])
                    }
                } footer: {
                    Text(ContextSize.footnote)
                        .font(.footnote)
                        .foregroundStyle(Theme.textTertiary)
                }
                .listRowBackground(Theme.surface)
            }
            .listStyle(.insetGrouped)
            .scrollContentBackground(.hidden)
            .navigationTitle(model.displayName.isEmpty ? ContextSize.title : "\(ContextSize.title) · \(model.displayName)")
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
        .presentationDetents([.medium, .large])
        .presentationDragIndicator(.visible)
        .presentationBackground(Theme.bg)
    }
}
