import SwiftUI
import AppKit

// Use the original property wrapper on SDKs that also offer a same-named
// SwiftUI macro. Standalone Command Line Tools need no external macro plug-in.
typealias ViewState<Value> = SwiftUI.State<Value>

enum Matrix {
    static let black = rgb(0x0d0f0e)
    static let sidebar = rgb(0x121413)
    static let panel = rgb(0x161b18)
    static let ink = rgb(0xe8e9e8)
    static let quiet = rgb(0xa7b0aa)
    static let green = rgb(0x3dd68c)
    static let selected = rgb(0x1b3026)
    static let edge = rgb(0x303933)
    static let alert = rgb(0xffb397)
    static func rgb(_ value: Int) -> Color {
        Color(red: Double(value >> 16) / 255, green: Double(value >> 8 & 255) / 255, blue: Double(value & 255) / 255)
    }
    static func ui(_ size: CGFloat = 15, bold: Bool = false) -> Font {
        .custom(bold ? "ChakraPetch-SemiBold" : "ChakraPetch-Regular", size: size)
    }
    static func mono(_ size: CGFloat = 13) -> Font { .custom("ShareTechMono-Regular", size: size) }
    static let mark: NSImage? = {
        guard let url = Bundle.main.url(forResource: "mark-192", withExtension: "png") else { return nil }
        return NSImage(contentsOf: url)
    }()
}

struct OracleMark: View {
    var size: CGFloat
    var body: some View {
        Group {
            if let image = Matrix.mark {
                Image(nsImage: image).resizable().interpolation(.high)
            } else {
                Image(systemName: "circle.hexagongrid.fill").resizable().foregroundStyle(Matrix.green)
            }
        }
        .frame(width: size, height: size)
        .accessibilityHidden(true)
    }
}

struct Surface: ViewModifier {
    let fill: Color
    let border: Color
    let radius: CGFloat
    func body(content: Content) -> some View {
        content
            .background(RoundedRectangle(cornerRadius: radius, style: .continuous).fill(fill))
            .overlay(RoundedRectangle(cornerRadius: radius, style: .continuous).stroke(border, lineWidth: 1)
                .allowsHitTesting(false))
    }
}

extension View {
    func panel(_ fill: Color = Matrix.panel, border: Color = Matrix.edge, radius: CGFloat = 12) -> some View {
        modifier(Surface(fill: fill, border: border, radius: radius))
    }
}

struct MatrixButton: ButtonStyle {
    enum Variant { case quiet, standard, accent, stop }
    var variant: Variant = .standard
    @Environment(\.isEnabled) private var enabled
    init(_ variant: Variant = .standard) { self.variant = variant }
    func makeBody(configuration: Configuration) -> some View {
        Styled(content: configuration.label, variant: variant, pressed: configuration.isPressed, enabled: enabled)
    }

    private struct Styled<Content: View>: View {
        let content: Content
        let variant: Variant
        let pressed: Bool
        let enabled: Bool
        @ViewState private var hover = false
        private var active: Bool { enabled && (hover || pressed) }
        var body: some View {
            content
                .font(Matrix.ui(14, bold: true))
                .foregroundStyle(variant == .accent ? Matrix.black : (variant == .stop ? Matrix.alert : (active ? Matrix.green : Matrix.ink)))
                .padding(.horizontal, variant == .quiet ? 7 : 12)
                .frame(minHeight: variant == .quiet ? 29 : 35)
                .contentShape(Rectangle())
                .panel(background, border: outline, radius: 9)
                .opacity(!enabled ? 0.48 : (pressed ? 0.75 : 1))
                .onHover { hover = $0 }
        }
        private var background: Color {
            if variant == .accent { return active ? Matrix.ink : Matrix.green }
            if active { return Matrix.selected }
            return variant == .quiet ? Color.clear : Matrix.panel
        }
        private var outline: Color {
            if variant == .stop { return Matrix.alert.opacity(0.6) }
            if variant == .accent || variant == .quiet { return .clear }
            return active ? Matrix.green : Matrix.edge
        }
    }
}

struct IconAction: View {
    let symbol: String
    let title: String
    let action: () -> Void
    init(_ symbol: String, _ title: String, action: @escaping () -> Void) {
        self.symbol = symbol
        self.title = title
        self.action = action
    }
    var body: some View {
        Button(action: action) {
            Image(systemName: symbol).font(.system(size: 14, weight: .medium)).frame(width: 17)
        }
        .buttonStyle(MatrixButton(.quiet))
        .help(title)
        .accessibilityLabel(title)
    }
}

struct Tagline: View {
    let text: String
    init(_ text: String) { self.text = text }
    var body: some View {
        Text(verbatim: text).font(Matrix.mono(12)).tracking(1.5).foregroundStyle(Matrix.quiet)
    }
}

/// Only the empty chat uses the animated background. A static frame respects Reduce Motion.
struct Rain: View {
    @Environment(\.accessibilityReduceMotion) private var reduce
    @Environment(\.controlActiveState) private var window
    @AppStorage("digitalRain") private var enabled = true
    private var paused: Bool { reduce || window == .inactive }

    var body: some View {
        if enabled {
            TimelineView(.animation(minimumInterval: 1.0 / 8, paused: paused)) { context in
                let time = paused ? 12 : context.date.timeIntervalSinceReferenceDate
                Canvas { canvas, size in
                    guard size.height > 0 else { return }
                    let alphabet = Array("0101110100+<>:≡/01")
                    let symbols = alphabet.map { canvas.resolve(Text(String($0)).font(Matrix.mono(14)).foregroundColor(Matrix.green)) }
                    let span = size.height + 250
                    // Draw only the edges so no glyph moves behind a control.
                    for column in 0..<Int(min(8, size.width / 105)) {
                        let phase = CGFloat(column * 119 + 47) + CGFloat(time * Double(20 + (column % 4) * 8))
                        let base = phase.truncatingRemainder(dividingBy: span)
                        let offset = CGFloat(column * 19 + 15)
                        for side in 0...1 {
                            let x = side == 0 ? offset : size.width - offset
                            let head = (base + CGFloat(side * 193)).truncatingRemainder(dividingBy: span)
                            for row in 0..<14 {
                                let y = head - CGFloat(17 * row)
                                guard y > 0 && y < size.height else { continue }
                                let index = (column * 9 + row * 5 + Int(time / 2) + side) % symbols.count
                                let opacity = (1 - Double(row) / 14) / Double(column + 2)
                                canvas.opacity = opacity * 0.6
                                canvas.draw(symbols[index], at: CGPoint(x: x, y: y))
                            }
                        }
                    }
                }
            }
            .accessibilityHidden(true)
            .allowsHitTesting(false)
        }
    }
}

