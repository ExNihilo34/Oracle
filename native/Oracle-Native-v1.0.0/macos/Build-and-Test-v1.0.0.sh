#!/bin/bash
# Apple Silicon developer build. Tests create disposable synthetic history only.
set -euo pipefail
cd "$(dirname "$0")"
version="1.0.0"
name="Oracle-Native-v$version"
if [[ "$(uname -s)" != Darwin || "$(uname -m)" != arm64 ]]; then
    echo "Run this build natively on Apple Silicon macOS 14 or later." >&2
    exit 1
fi
if [[ $# -gt 1 ]] || [[ $# -eq 1 && "$1" != "--test-only" ]]; then
    echo "Usage: bash $0 [--test-only]" >&2
    exit 2
fi
root="$PWD"
mkdir -p "$root/build"
tmp="$(mktemp -d "$root/build/.oracle-build.XXXXXXXX")"
cleanup() {
    if [[ -d "$tmp" && "$tmp" == "$root"/build/.oracle-build.* && ! -e "$tmp/previous.app" ]]; then
        rm -rf "$tmp"
    fi
}
trap cleanup EXIT

compiler="$(xcrun --sdk macosx --find swiftc)"
sdk="$(xcrun --sdk macosx --show-sdk-path)"
args=(-target arm64-apple-macosx14.0 -swift-version 5 -sdk "$sdk" -parse-as-library -module-cache-path "$tmp/modules")
echo "Building $name for arm64 with $compiler"
"$compiler" "${args[@]}" Sources/OracleCore.swift Sources/WorkspacePolicy.swift Sources/Pictures.swift Sources/PublicSearch.swift Sources/Loopback.swift Sources/ChatStore.swift Tests/CoreTests.swift -o "$tmp/CoreTests"
"$tmp/CoreTests"
if [[ $# -eq 1 ]]; then
    "$compiler" "${args[@]}" -typecheck Sources/*.swift
    echo "SwiftUI source type check passed."
    exit 0
fi

app="$tmp/$name.app"
resources="$app/Contents/Resources"
mkdir -p "$app/Contents/MacOS" "$resources/Fonts"
"$compiler" "${args[@]}" -O -framework AppKit -framework SwiftUI -framework WebKit -framework AVFoundation -framework ImageIO Sources/*.swift -o "$app/Contents/MacOS/OracleNative"
cp Info.plist "$app/Contents/Info.plist"
/usr/bin/plutil -lint "$app/Contents/Info.plist"
cp Resources/mark-192.png "$resources/"
cp Resources/Fonts/*.ttf Resources/Fonts/*.txt "$resources/Fonts/"

iconset="$tmp/Oracle.iconset"
mkdir -p "$iconset"
for point in 16 32 128 256 512; do
    for scale in 1 2; do
        px=$((point * scale))
        suffix=""
        if [[ $scale -eq 2 ]]; then suffix="@2x"; fi
        /usr/bin/sips -z "$px" "$px" Resources/icon-512.png --out "$iconset/icon_${point}x$point$suffix.png" >/dev/null
    done
done
/usr/bin/iconutil -c icns "$iconset" -o "$resources/Oracle.icns"
/usr/bin/codesign --force --sign - --timestamp=none "$app"
/usr/bin/codesign --verify --strict "$app"

destination="$root/build/$name.app"
if [[ -e "$destination" || -L "$destination" ]]; then
    if [[ ! -d "$destination" || -L "$destination" || ! -f "$destination/Contents/MacOS/OracleNative" ]]; then
        echo "Refusing to replace a non-Oracle build at $destination" >&2
        exit 1
    fi
    mkdir -p "$root/Backups"
    zip="$root/Backups/$name-$(date -u +%Y%m%dT%H%M%SZ)-$$.zip"
    /usr/bin/ditto -c -k --keepParent "$destination" "$zip"
    /usr/bin/unzip -tq "$zip" >/dev/null
    echo "Previous local build backed up at $zip"
    mv "$destination" "$tmp/previous.app"
fi
if ! mv "$app" "$destination"; then
    if [[ -d "$tmp/previous.app" && ! -e "$destination" ]]; then mv "$tmp/previous.app" "$destination"; fi
    exit 1
fi
if [[ -d "$tmp/previous.app" ]]; then mv "$tmp/previous.app" "$tmp/archived.app"; fi
echo "Verified app at $destination"
echo "No app launched or installed."

