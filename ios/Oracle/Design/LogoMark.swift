import SwiftUI

/// Oracle's mark: a thin round ring with one short vertical "falling glyph" stroke, right of
/// centre, that enters through the top of the ring and fades out before the middle. Same geometry
/// as packaging/make_icons.py (MarkStyle) and oracle/web/icons/favicon.svg.
struct LogoMark: View {
    var size: CGFloat = 28
    var color: Color = Theme.accent

    var body: some View {
        Canvas { context, canvasSize in
            LogoMark.draw(in: &context, size: canvasSize, color: color)
        }
        .frame(width: size, height: size)
        .accessibilityHidden(true)
    }

    /// Geometry relative to the ring's outer diameter D.
    private struct Style {
        let ring: CGFloat       // ring stroke width / D
        let glyph: CGFloat      // glyph stroke width / ring stroke width
        let offset: CGFloat     // glyph x right of the ring centre / D
        let overshoot: CGFloat  // how far the glyph starts above the ring's top centreline / D
        let reach: CGFloat      // where the fade ends, relative to the ring centre / D (negative: above)
    }

    private static let full = Style(ring: 0.095, glyph: 0.7, offset: 0.142, overshoot: 0.064, reach: -0.13)
    private static let small = Style(ring: 0.12, glyph: 0.7, offset: 0.142, overshoot: 0.07, reach: -0.1)
    private static let tiny = Style(ring: 0.14, glyph: 0.8, offset: 0.142, overshoot: 0.07, reach: -0.06)

    /// Draws the mark centred in a square of `size`.
    static func draw(in context: inout GraphicsContext, size: CGSize, color: Color) {
        let side = min(size.width, size.height)
        let style: Style = side <= 18 ? tiny : (side < 32 ? small : full)

        // The mark is (D/2 + r + overshoot*D + g/2) tall; fit that height to the square.
        let ringW = style.ring
        let radiusRatio = (1 - ringW) / 2
        let glyphW = ringW * style.glyph
        let heightRatio = 0.5 + radiusRatio + style.overshoot + glyphW / 2
        let diameter = side / heightRatio
        let ringWidth = ringW * diameter
        let radius = radiusRatio * diameter
        let glyphWidth = glyphW * diameter
        let topExtent = radius + style.overshoot * diameter + glyphWidth / 2
        let markHeight = topExtent + diameter / 2
        let centerX = size.width / 2
        let centerY = (size.height - markHeight) / 2 + topExtent

        // Ring.
        let ringRect = CGRect(x: centerX - radius, y: centerY - radius, width: radius * 2, height: radius * 2)
        context.stroke(Path(ellipseIn: ringRect), with: .color(color), lineWidth: ringWidth)

        // Falling glyph: solid until it crosses the ring's centreline, then fading out.
        let glyphX = centerX + style.offset * diameter
        let glyphTop = centerY - radius - style.overshoot * diameter - glyphWidth / 2
        let glyphBottom = centerY + style.reach * diameter
        let length = glyphBottom - glyphTop
        guard length > 0 else { return }
        let dx = glyphX - centerX
        let crossY = centerY - (max(0, radius * radius - dx * dx)).squareRoot()
        let solidUntil = max(0, min(1, (crossY - glyphTop) / length))
        let fadeMid = solidUntil + (1 - solidUntil) * 0.5
        let gradient = Gradient(stops: [
            Gradient.Stop(color: color, location: 0),
            Gradient.Stop(color: color, location: solidUntil),
            Gradient.Stop(color: color.opacity(0.43), location: fadeMid),
            Gradient.Stop(color: color.opacity(0), location: 1),
        ])
        let glyphRect = CGRect(x: glyphX - glyphWidth / 2, y: glyphTop, width: glyphWidth, height: length)
        context.fill(
            Path(roundedRect: glyphRect, cornerRadius: glyphWidth / 2),
            with: .linearGradient(
                gradient,
                startPoint: CGPoint(x: glyphX, y: glyphTop),
                endPoint: CGPoint(x: glyphX, y: glyphBottom)
            )
        )
    }
}

/// The mark plus the "Oracle" wordmark in the monospace face.
struct BrandLockup: View {
    var body: some View {
        HStack(spacing: Theme.Space.xs) {
            LogoMark(size: 18)
            Text("Oracle")
                .font(Theme.Typeface.wordmark)
                .tracking(0.3)
                .foregroundStyle(Theme.text)
        }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("Oracle")
    }
}

/// What the logo in place of a status dot says about Oracle. The same states, shapes and speeds as on
/// the web page (oracle/web/assets/ui/statusmarkstate.js): change both. Each has a shape of its own, so
/// it can be told without its colour and while nothing moves.
enum StatusLook: Equatable, CaseIterable {
    /// Oracle answers, also when the model isn't in memory: it loads with the next message.
    case ready
    /// A reply is being written.
    case working
    /// Connecting, llama.cpp is starting, or the model is loading.
    case starting
    /// The connection dropped and is tried again.
    case retrying
    /// The model couldn't load, or llama.cpp stopped.
    case problem
    /// No model is chosen.
    case empty

    struct Motion {
        let turn: Double      // seconds for one clockwise turn
        let colors: Double    // seconds once through the colours (0: the state's own colour)
        let blink: Double     // seconds for one blink
        let low: Double       // how dark a blink gets
        let glow: Double      // how strong the light behind the logo is at its brightest
        let fps: Double
    }

    /// nil: this state stands still.
    var motion: Motion? {
        switch self {
        case .ready:
            return Motion(turn: 8, colors: 24, blink: 4, low: 0.55, glow: 0.45, fps: 12)
        case .working:
            return Motion(turn: 1.6, colors: 6, blink: 1, low: 0.45, glow: 0.8, fps: 24)
        case .starting:
            return Motion(turn: 2.4, colors: 0, blink: 1.6, low: 0.45, glow: 0.4, fps: 24)
        case .retrying:
            return Motion(turn: 5, colors: 0, blink: 1.2, low: 0.5, glow: 0.3, fps: 12)
        case .problem, .empty:
            return nil
        }
    }

    var color: Color {
        switch self {
        case .ready, .working:
            return Theme.accent
        case .starting, .retrying:
            return Theme.warning
        case .problem:
            return Theme.danger
        case .empty:
            return Theme.textTertiary
        }
    }

    // Green, teal, blue, violet and back. Never amber or red: those mean something.
    private static let colors: [[Double]] = [
        [61, 214, 140], [63, 208, 201], [91, 184, 245], [161, 140, 247], [91, 184, 245], [63, 208, 201],
    ]

    /// The colour at a place in the cycle (0 to 1), as red, green and blue from 0 to 255.
    static func colorAt(_ place: Double) -> [Double] {
        let x = (place - place.rounded(.down)) * Double(colors.count)
        let index = Int(x) % colors.count
        let part = x - x.rounded(.down)
        let next = colors[(index + 1) % colors.count]
        return zip(colors[index], next).map { $0 + ($1 - $0) * part }
    }

    struct Frame {
        var angle: Double = 0   // degrees clockwise
        var color: Color
        var light: Double = 1
        var glow: Double = 0
    }

    /// Where the movement stands: each part runs from 0 to 1 and starts again.
    struct Place: Equatable {
        var turn: Double = 0
        var color: Double = 0
        var blink: Double = 0
    }

    /// The next place after `seconds`. It goes on from where it was, so a change of state never jumps.
    func advance(_ place: Place, by seconds: Double) -> Place {
        guard let motion else { return Place() }
        let step = max(0, min(0.25, seconds)) // (after a pause it goes on, it doesn't catch up)
        var next = place
        next.turn = (place.turn + step / motion.turn).truncatingRemainder(dividingBy: 1)
        if motion.colors > 0 {
            next.color = (place.color + step / motion.colors).truncatingRemainder(dividingBy: 1)
        }
        next.blink = (place.blink + step / motion.blink).truncatingRemainder(dividingBy: 1)
        return next
    }

    /// What to draw there. At the start of all three it is upright and evenly lit (Reduce Motion).
    func frame(at place: Place) -> Frame {
        guard let motion else { return Frame(color: color) }
        let bright = 0.5 + 0.5 * cos(place.blink * 2 * Double.pi)
        var shade = color
        if motion.colors > 0 {
            let rgb = StatusLook.colorAt(place.color)
            shade = Color(red: rgb[0] / 255, green: rgb[1] / 255, blue: rgb[2] / 255)
        }
        return Frame(
            angle: place.turn * 360,
            color: shade,
            light: motion.low + (1 - motion.low) * bright,
            glow: motion.glow * (0.25 + 0.75 * bright)
        )
    }
}

/// Keeps where a logo's movement stands between two pictures. Not observed: the timeline asks for the
/// next picture, not a change in here.
@MainActor
private final class StatusMotion {
    private var place = StatusLook.Place()
    private var last: Date?

    /// Held (the closed drawer), it goes on later exactly where it stood. With Reduce Motion, and in a
    /// state that stands still, it starts again from upright.
    func frame(for look: StatusLook, at date: Date, held: Bool, upright: Bool) -> StatusLook.Frame {
        if upright || look.motion == nil {
            place = StatusLook.Place()
            last = nil
            return look.frame(at: place)
        }
        if held {
            last = nil
            return look.frame(at: place)
        }
        place = look.advance(place, by: last.map { date.timeIntervalSince($0) } ?? 0)
        last = date
        return look.frame(at: place)
    }
}

/// Oracle's logo in place of a status dot: it turns clockwise, glows, blinks and goes through its
/// colours. It holds still with Reduce Motion, and while `isVisible` is false (the closed drawer).
struct StatusMark: View {
    var look: StatusLook
    var size: CGFloat = 16
    var isVisible = true
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @State private var movement = StatusMotion()

    var body: some View {
        let fps = look.motion?.fps ?? 1
        let paused = reduceMotion || !isVisible || look.motion == nil
        TimelineView(.animation(minimumInterval: 1 / fps, paused: paused)) { timeline in
            let frame = movement.frame(for: look, at: timeline.date, held: !isVisible, upright: reduceMotion)
            Canvas { context, canvasSize in
                StatusMark.draw(in: context, size: canvasSize, look: look, frame: frame, isSmall: size < 14)
            }
        }
        // The glow needs room around the logo, but takes none in the row.
        .frame(width: size * 1.75, height: size * 1.75)
        .padding(-size * 0.375)
        .accessibilityHidden(true)
    }

    private static func draw(in context: GraphicsContext, size: CGSize, look: StatusLook, frame: StatusLook.Frame, isSmall: Bool) {
        let side = min(size.width, size.height)
        var logo = context
        logo.translateBy(x: size.width / 2, y: size.height / 2)
        if frame.glow > 0 {
            let radius = side / 2
            let light = Gradient(colors: [frame.color.opacity(frame.glow), frame.color.opacity(0)])
            logo.fill(
                Path(ellipseIn: CGRect(x: -radius, y: -radius, width: side, height: side)),
                with: .radialGradient(light, center: .zero, startRadius: 0, endRadius: radius)
            )
        }
        // From here on in the web page's units: 48 across the logo, the middle of the ring at 0, 0.
        let scale = side / 1.75 / 48
        logo.scaleBy(x: scale, y: scale)
        logo.rotate(by: .degrees(frame.angle))
        logo.opacity = frame.light
        // One layer: dimmed one by one, ring and notch would show through each other where they cross.
        logo.drawLayer { layer in
            drawShape(in: layer, look: look, color: frame.color, isSmall: isSmall)
        }
    }

    private static func drawShape(in logo: GraphicsContext, look: StatusLook, color: Color, isSmall: Bool) {
        let ink = GraphicsContext.Shading.color(color)
        let width: CGFloat = look == .empty ? 3 : 5
        let round = StrokeStyle(lineWidth: width, lineCap: .round)
        let ringRadius: CGFloat = 16.5
        let whole = CGRect(x: -ringRadius, y: -ringRadius, width: ringRadius * 2, height: ringRadius * 2)

        switch look {
        case .starting:
            var arc = Path()
            arc.addArc(center: .zero, radius: ringRadius, startAngle: .degrees(0), endAngle: .degrees(252), clockwise: false)
            logo.stroke(arc, with: ink, style: round)
        case .retrying:
            let around = 2 * CGFloat.pi * ringRadius
            let pieces = StrokeStyle(lineWidth: width, dash: [around * 0.12, around * 0.13])
            logo.stroke(Path(ellipseIn: whole), with: ink, style: pieces)
        case .ready, .working, .problem, .empty:
            logo.stroke(Path(ellipseIn: whole), with: ink, style: round)
        }

        if look == .problem {
            var mark = Path()
            mark.move(to: CGPoint(x: 0, y: -8))
            mark.addLine(to: CGPoint(x: 0, y: 1.5))
            mark.move(to: CGPoint(x: 0, y: 8.4))
            mark.addLine(to: CGPoint(x: 0, y: 8.5))
            logo.stroke(mark, with: ink, style: round)
        } else {
            var glyph = Path()
            glyph.move(to: CGPoint(x: 5.5, y: -21.2))
            glyph.addLine(to: CGPoint(x: 5.5, y: -14))
            logo.stroke(glyph, with: ink, style: StrokeStyle(lineWidth: 3.6, lineCap: .round))
            // It fades on its way in, as in the logo.
            var fade = Path()
            fade.move(to: CGPoint(x: 5.5, y: -14))
            fade.addLine(to: CGPoint(x: 5.5, y: -7))
            logo.stroke(fade, with: .color(color.opacity(0.5)), style: StrokeStyle(lineWidth: 3.6))
        }
        if look == .working {
            let core: CGFloat = isSmall ? 6.5 : 4.6 // (small, a finer dot can't be seen)
            logo.fill(Path(ellipseIn: CGRect(x: -core, y: -core, width: core * 2, height: core * 2)), with: ink)
        }
    }
}
