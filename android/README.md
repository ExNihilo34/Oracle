# Oracle for Android

The Android app for Oracle, made for Google Pixel phones (any phone with Android 10 or newer
works). It is a window onto Oracle on your PC: the models run on the PC and the chats are stored
there, so the phone, the iPhone and the PC all see the same history.

## Install it on your Pixel

You need Oracle 2.2 or newer running on your PC (2.3 for the Council), and Tailscale for using it
away from home.

1. **Tailscale.** Install **Tailscale** from the Play Store on the phone and sign in with the same
   account as on the PC. (At home on the same Wi-Fi you can skip this and use the PC's address.)
   In Oracle on the PC, **Settings → Remote access** should say Tailscale is on.
2. **Download the app.** On the phone, open
   [the releases page](https://github.com/ExNihilo34/Oracle/releases), find the newest release
   called **Oracle for Android**, and tap **Oracle-Android-vX.Y.Z.apk** under **Assets**.
3. **Open it.** Tap the download when it finishes. The first time, Android asks to allow your
   browser to install apps: tap **Settings**, switch on **Allow from this source**, go back, and
   tap **Install**. (Play Protect may say it doesn't know the app; tap **More details → Install
   anyway**. It is new and not from the Play Store, that's all.)
4. **Connect.** On the PC, open Oracle → **Settings → Connect iPhone** (the same page works for
   Android). On the phone, open Oracle and tap **Scan QR code**, then point the camera at the code
   on the PC. Or type the address and the 8-letter code shown there.

That's it. The app keeps itself up to date: it checks this repository a few times a day and
installs a new version by itself when the phone isn't in use (Settings → **Updates for this app**).
The first update asks you once to allow Oracle to install apps.

## What's in it

Chats with live replies, photos, web search, Thinking levels, the Council, editing and versions,
retry, feedback, Read aloud, voice typing, voice conversations, Projects with files, switching and
unloading models, and a stop button for screen control. A Pixel Fold or tablet shows your chats
beside the open chat.

## For developers

* `core/`: plain Kotlin, no Android: the HTTP client, the chat, project, voice and Council logic,
  and their rules. `gradle -p android/core test` runs its tests on any computer; set
  `ORACLE_PREVIEW_URL=http://127.0.0.1:18484` with `python tools/ui_preview.py --remote --port
  18484 --voice ready` running to include the tests against the PC's stand-in.
* `app/`: the Jetpack Compose app (needs the Android SDK; `./gradlew :app:assembleRelease`).
* The version is in `VERSION`. [`.github/workflows/android.yml`](../.github/workflows/android.yml)
  builds and tests every change, looks at the real app on an emulator (screenshots in the run's
  artifacts), and publishes `android-vX.Y.Z` when a push to main raises the version. Release
  notes are in `RELEASE_NOTES.md`. More in [docs/dev/ANDROID.md](../docs/dev/ANDROID.md).
* Signing: see [signing/README.md](signing/README.md).
