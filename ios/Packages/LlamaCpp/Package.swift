// swift-tools-version: 5.10
//
// llama.cpp for the iPhone app's offline mode: the official prebuilt XCFramework from
// github.com/ggml-org/llama.cpp (MIT licence), with Metal for the iPhone's graphics chip.
// Xcode downloads it by itself the first time the project is opened (about 70 MB).
//
// To move to a newer llama.cpp: change the tag in both places below, and the checksum to that
// release's (the GitHub release page lists it as the zip's sha256; or run
// `swift package compute-checksum llama-<tag>-xcframework.zip`).
import PackageDescription

let package = Package(
    name: "LlamaCpp",
    platforms: [.iOS(.v17)],
    products: [
        .library(name: "LlamaCpp", targets: ["llama"]),
    ],
    targets: [
        .binaryTarget(
            name: "llama",
            url: "https://github.com/ggml-org/llama.cpp/releases/download/b12939/llama-b12939-xcframework.zip",
            checksum: "1c4054d74c44ab9749efe86671a3b61c8cf15507ea21a3c57071fd97e8b106f5"
        ),
    ]
)
