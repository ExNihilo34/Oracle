import SwiftUI

/// The Council button of the message box, before the Thinking button (PCs that list "council"
/// and show the Council button, Oracle 2.3): how this chat's replies are written. Off: one model
/// answers. Any other style: several models work on each reply together first.
struct CouncilButton: View {
    @Environment(AppModel.self) private var app
    let controller: ChatController
    @State private var showSheet = false

    var body: some View {
        let style = controller.shownCouncil
        let on = style != "off"
        Button {
            showSheet = true
        } label: {
            Image(systemName: on ? "person.3.fill" : "person.3")
                .font(.footnote.weight(Theme.iconWeight))
                .foregroundStyle(on ? Theme.accent : Theme.textSecondary)
                .frame(minWidth: 44, minHeight: 44)
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel(Text(verbatim: on ? "Council: \(Council.words(style).label). Change" : "Council: Off. Let several models answer together"))
        .sheet(isPresented: $showSheet) {
            CouncilSheet(controller: controller)
                .environment(app)
        }
    }
}

/// The ways to convene a council for this chat, each with one line of help; under them, who sits
/// in the chosen style's seats and where that is set.
private struct CouncilSheet: View {
    @Environment(AppModel.self) private var app
    @Environment(\.dismiss) private var dismiss
    let controller: ChatController

    var body: some View {
        let current = controller.shownCouncil
        let seats = Council.lineupLine(app.councilLineups, style: current)
        NavigationStack {
            List {
                Section {
                    ForEach(Council.styles, id: \.self) { style in
                        Button {
                            choose(style)
                        } label: {
                            HStack(spacing: Theme.Space.sm) {
                                VStack(alignment: .leading, spacing: 2) {
                                    Text(Council.words(style).label)
                                        .font(.body)
                                        .foregroundStyle(Theme.text)
                                    Text(Council.words(style).help)
                                        .font(.footnote)
                                        .foregroundStyle(Theme.textSecondary)
                                }
                                Spacer(minLength: Theme.Space.xs)
                                if style == current {
                                    Image(systemName: "checkmark")
                                        .font(.body.weight(Theme.iconWeight))
                                        .foregroundStyle(Theme.accent)
                                }
                            }
                            .frame(minHeight: 44)
                            .contentShape(Rectangle())
                        }
                        .buttonStyle(.plain)
                        .accessibilityAddTraits(style == current ? [.isSelected] : [])
                    }
                } footer: {
                    VStack(alignment: .leading, spacing: Theme.Space.xs) {
                        if !seats.isEmpty {
                            Text(verbatim: seats)
                                .foregroundStyle(Theme.textSecondary)
                        }
                        Text(Council.footnote)
                        Text(Council.seatsOnPC)
                    }
                    .font(.footnote)
                    .foregroundStyle(Theme.textTertiary)
                    .padding(.top, Theme.Space.xxs)
                }
                .listRowBackground(Theme.surface)
            }
            .listStyle(.insetGrouped)
            .scrollContentBackground(.hidden)
            .navigationTitle(Council.title)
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
        .presentationCornerRadius(Theme.Radius.dialog)
    }

    private func choose(_ style: String) {
        let changed = style != controller.shownCouncil
        dismiss()
        if changed {
            Task { @MainActor in await controller.setCouncil(style) }
        }
    }
}
