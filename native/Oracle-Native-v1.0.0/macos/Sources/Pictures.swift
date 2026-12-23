import Foundation
import ImageIO
import UniformTypeIdentifiers

/// A single, metadata-free JPEG retained in memory only until the draft is sent.
struct Picture: Identifiable {
    let id = UUID()
    let jpeg: Data

    static func load(_ url: URL) throws -> Picture {
        let info = try url.resourceValues(forKeys: [.isSymbolicLinkKey, .isRegularFileKey, .fileSizeKey])
        guard url.isFileURL, info.isSymbolicLink != true, info.isRegularFile == true,
              let amount = info.fileSize, amount > 0, amount <= 25 * 1024 * 1024 else {
            throw ClientIssue("Choose an image file up to 25 MB.")
        }
        let input = try Data(contentsOf: url, options: .mappedIfSafe)
        guard input.count <= 25 * 1024 * 1024,
              let source = CGImageSourceCreateWithData(input as CFData, [kCGImageSourceShouldCache: false] as CFDictionary),
              let type = CGImageSourceGetType(source) as String?,
              [UTType.jpeg.identifier, UTType.png.identifier, UTType.heic.identifier, UTType.webP.identifier].contains(type),
              let fields = CGImageSourceCopyPropertiesAtIndex(source, 0, nil) as? [CFString: Any],
              let w = fields[kCGImagePropertyPixelWidth] as? Int, let h = fields[kCGImagePropertyPixelHeight] as? Int,
              w > 0, h > 0, w <= 32000, h <= 32000, w * h <= 50_000_000 else {
            throw ClientIssue("Choose a valid JPEG, PNG, HEIC or WebP picture up to 50 megapixels.")
        }
        let options: [CFString: Any] = [
            kCGImageSourceCreateThumbnailFromImageAlways: true, kCGImageSourceThumbnailMaxPixelSize: 1600,
            kCGImageSourceCreateThumbnailWithTransform: true, kCGImageSourceShouldCacheImmediately: true
        ]
        let data = NSMutableData()
        guard let image = CGImageSourceCreateThumbnailAtIndex(source, 0, options as CFDictionary),
              let dest = CGImageDestinationCreateWithData(data as CFMutableData, UTType.jpeg.identifier as CFString, 1, nil) else {
            throw ClientIssue("Couldn’t read this image. Try a different picture.")
        }
        CGImageDestinationAddImage(dest, image, [kCGImageDestinationLossyCompressionQuality: 0.87] as CFDictionary)
        guard CGImageDestinationFinalize(dest), data.length <= 4 * 1024 * 1024 else {
            throw ClientIssue("Couldn’t prepare this image. Try a smaller picture.")
        }
        return Picture(jpeg: data as Data)
    }
}

extension Conversation {
    func markdown() -> String {
        var lines = ["# " + title, ""]
        for turn in exchanges {
            lines.append("## You")
            if turn.usedImage == true { lines.append("[Picture omitted]") }
            lines += ["", turn.question, "", "## Oracle · " + turn.model, "", turn.answer]
            if turn.state != .complete { lines.append("[" + turn.state.rawValue + "]") }
            for (index, source) in (turn.sources ?? []).enumerated() where source.url != nil {
                lines.append("\n[\(index + 1)] \(source.title) — \(source.address)")
            }
            lines.append("")
        }
        return lines.joined(separator: "\n")
    }
}

