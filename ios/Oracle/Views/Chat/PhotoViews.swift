import SwiftUI
import UIKit

/// The photos of one message, and which of them opens first.
struct PhotoSelection: Identifiable {
    let id = UUID()
    let images: [String]
    let index: Int
}

/// Photos on the whole screen: swipe between them, pinch or double tap to zoom, share or save.
struct PhotoViewer: View {
    @Environment(\.dismiss) private var dismiss
    let selection: PhotoSelection
    @State private var index: Int
    private let pictures: [UIImage?]

    init(selection: PhotoSelection) {
        self.selection = selection
        _index = State(initialValue: selection.index)
        pictures = selection.images.enumerated().map { at, url in
            ImageCache.shared.image(for: url, key: "view-\(selection.id)-\(at)")
        }
    }

    var body: some View {
        TabView(selection: $index) {
            ForEach(pictures.indices, id: \.self) { at in
                Group {
                    if let picture = pictures[at] {
                        ZoomablePhoto(image: picture)
                    } else {
                        Text("This photo couldn't be opened.")
                            .foregroundStyle(Theme.textSecondary)
                    }
                }
                .tag(at)
                .accessibilityLabel("Photo \(at + 1) of \(pictures.count)")
            }
        }
        .tabViewStyle(.page(indexDisplayMode: pictures.count > 1 ? .always : .never))
        .ignoresSafeArea()
        .background(Color.black.ignoresSafeArea())
        .overlay(alignment: .top) { bar }
    }

    private var bar: some View {
        HStack {
            Button { dismiss() } label: { symbol("xmark") }
                .accessibilityLabel("Close")
            Spacer()
            if pictures.indices.contains(index), let picture = pictures[index] {
                let shared = Image(uiImage: picture)
                ShareLink(item: shared, preview: SharePreview("Photo", image: shared)) { symbol("square.and.arrow.up") }
                    .accessibilityLabel("Share photo")
            }
        }
        .padding(.horizontal, Theme.Space.md)
        .padding(.top, Theme.Space.xs)
    }

    private func symbol(_ name: String) -> some View {
        Image(systemName: name)
            .font(.body.weight(.semibold))
            .foregroundStyle(Theme.text)
            .frame(width: 44, height: 44)
            .background(Circle().fill(Theme.surface))
    }
}

/// A photo in a scroll view that zooms, as in Photos.
private struct ZoomablePhoto: UIViewRepresentable {
    let image: UIImage

    func makeCoordinator() -> Coordinator { Coordinator() }

    func makeUIView(context: Context) -> UIScrollView {
        let scroll = UIScrollView()
        scroll.delegate = context.coordinator
        scroll.maximumZoomScale = 5
        scroll.showsVerticalScrollIndicator = false
        scroll.showsHorizontalScrollIndicator = false
        scroll.contentInsetAdjustmentBehavior = .never
        let picture = context.coordinator.picture
        picture.image = image
        picture.contentMode = .scaleAspectFit
        picture.frame = scroll.bounds
        picture.autoresizingMask = [.flexibleWidth, .flexibleHeight]
        scroll.addSubview(picture)
        let twice = UITapGestureRecognizer(target: context.coordinator, action: #selector(Coordinator.toggle(_:)))
        twice.numberOfTapsRequired = 2
        scroll.addGestureRecognizer(twice)
        return scroll
    }

    func updateUIView(_ scroll: UIScrollView, context: Context) {
        context.coordinator.picture.image = image
    }

    final class Coordinator: NSObject, UIScrollViewDelegate {
        let picture = UIImageView()

        func viewForZooming(in scrollView: UIScrollView) -> UIView? { picture }

        @objc func toggle(_ tap: UITapGestureRecognizer) {
            guard let scroll = tap.view as? UIScrollView else { return }
            if scroll.zoomScale > 1 {
                scroll.setZoomScale(1, animated: true)
            } else {
                let at = tap.location(in: picture)
                let size = CGSize(width: scroll.bounds.width / 2.5, height: scroll.bounds.height / 2.5)
                scroll.zoom(to: CGRect(x: at.x - size.width / 2, y: at.y - size.height / 2, width: size.width, height: size.height), animated: true)
            }
        }
    }
}

/// The camera, for one photo. `done` gets nil when the person cancels.
struct CameraPicker: UIViewControllerRepresentable {
    let done: (Data?) -> Void

    func makeCoordinator() -> Coordinator { Coordinator(done: done) }

    func makeUIViewController(context: Context) -> UIImagePickerController {
        let picker = UIImagePickerController()
        picker.sourceType = .camera
        picker.delegate = context.coordinator
        return picker
    }

    func updateUIViewController(_ controller: UIImagePickerController, context: Context) {}

    final class Coordinator: NSObject, UIImagePickerControllerDelegate, UINavigationControllerDelegate {
        let done: (Data?) -> Void

        init(done: @escaping (Data?) -> Void) { self.done = done }

        func imagePickerController(_ picker: UIImagePickerController, didFinishPickingMediaWithInfo info: [UIImagePickerController.InfoKey: Any]) {
            done((info[.originalImage] as? UIImage)?.jpegData(compressionQuality: 0.9))
        }

        func imagePickerControllerDidCancel(_ picker: UIImagePickerController) { done(nil) }
    }
}
