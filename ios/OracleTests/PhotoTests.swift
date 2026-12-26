import UIKit
import XCTest
@testable import Oracle

/// Photos for a message: what is sent, and what happens to one that can't be read.
final class PhotoTests: XCTestCase {
    private func picture(_ width: CGFloat, _ height: CGFloat) -> UIImage {
        let format = UIGraphicsImageRendererFormat()
        format.scale = 1
        return UIGraphicsImageRenderer(size: CGSize(width: width, height: height), format: format).image { context in
            UIColor.red.setFill()
            context.fill(CGRect(x: 0, y: 0, width: width, height: height))
        }
    }

    private func sent(_ encoded: EncodedImage) throws -> UIImage {
        let prefix = "data:image/jpeg;base64,"
        XCTAssertTrue(encoded.dataURL.hasPrefix(prefix))
        let data = try XCTUnwrap(Data(base64Encoded: String(encoded.dataURL.dropFirst(prefix.count))))
        return try XCTUnwrap(UIImage(data: data))
    }

    func testABigPhotoIsMadeSmallerAndASmallOneKeepsItsSize() throws {
        let big = try XCTUnwrap(ImageEncoder.encode(try XCTUnwrap(picture(4000, 3000).pngData())))
        XCTAssertEqual(try sent(big).size, CGSize(width: 1600, height: 1200))
        let small = try XCTUnwrap(ImageEncoder.encode(try XCTUnwrap(picture(300, 200).pngData())))
        XCTAssertEqual(try sent(small).size, CGSize(width: 300, height: 200))
    }

    func testAPhotoTakenUprightStaysUpright() throws {
        let stored = try XCTUnwrap(picture(2000, 1000).cgImage)
        let turned = try XCTUnwrap(UIImage(cgImage: stored, scale: 1, orientation: .right).jpegData(compressionQuality: 0.8))
        let encoded = try XCTUnwrap(ImageEncoder.encode(turned))
        XCTAssertEqual(try sent(encoded).size, CGSize(width: 800, height: 1600))
    }

    func testAFileThatIsNoPictureIsRefused() {
        XCTAssertNil(ImageEncoder.encode(Data("not a picture".utf8)))
    }

    @MainActor
    func testPhotosKeepTheirOrderAndTheLimitAndABrokenOneIsLeftOut() async throws {
        let chat = ChatController()
        let good = try XCTUnwrap(picture(20, 10).pngData())
        await chat.addPhotos([{ good }, { nil }, { good }])
        XCTAssertEqual(chat.attachments.count, 2)
        XCTAssertEqual(chat.loadingPhotos, 0)
        await chat.addPhotos(Array(repeating: { good }, count: 9))
        XCTAssertEqual(chat.attachments.count, ChatController.maxPhotos)
        XCTAssertEqual(chat.photoRoom, 0)
    }
}
