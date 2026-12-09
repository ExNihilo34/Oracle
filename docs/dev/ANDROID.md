# The Android app: how it is built

Oracle for Android (`android/`) is a client of the PC's HTTP API ([docs/API.md](../API.md)), like
the iPhone app, and follows the iPhone app's behaviour closely: its core is a port of the Swift
controllers (ChatController, Projects, Dictation, Speaker, TalkController, the rules files).

## Modules

* **core** (Kotlin/JVM, no Android): `ApiClient` (OkHttp, bearer token, SSE), `Session` (pairing,
  status stream, chat list, models, settings), `ChatController` (send, stream, typewriter, queue,
  retry, edit, versions, reactions, Council, Thinking, web switch), `Projects` (list, project,
  uploads in pieces with resume), `Dictation` and `Talk` (voice typing and voice conversations over
  `/api/dictation` and `/api/speech`), `Speaker`, `AppUpdates` (GitHub releases check and verified
  download), `Markdown`, and the rules objects (`Rules.kt`, `TalkRules.kt`, `Council.kt`). The
  platform is behind small interfaces (`Store`, `Platform`, `Microphone`, `AudioOut`,
  `ConversationAudio`) so the tests can fake them.
* **app** (Compose, Material 3 with Oracle's own colours): screens in `ui/`, Android pieces in
  `platform/` (encrypted token storage with the Android Keystore, AudioRecord/AudioTrack with echo
  cancellation, the self-updater with PackageInstaller and WorkManager).

## Self-update (docs/dev/SELF_UPDATE.md, Android flavour)

* Releases are tagged `android-vX.Y.Z` and carry `Oracle-Android-vX.Y.Z.apk` and `SHA256SUMS.txt`.
  They are never "Latest"; the Windows app's updater ignores tags that aren't `vX.Y.Z`.
* The app checks `GET /repos/ExNihilo34/Oracle/releases` (ETag) on start and every 6 hours
  (WorkManager), downloads only from github.com / *.githubusercontent.com, checks the size, the
  SHA-256 in `SHA256SUMS.txt` and GitHub's asset digest, and that the APK is signed with the same
  key as the installed app, then installs it with a PackageInstaller session. On Android 12+ an
  update installs without asking once the person has allowed Oracle to install apps.
* Modes: auto (default; waits until no reply, dictation or conversation is running), ask, off.
  A version can be skipped.

## Testing

* `core` tests: rules, Markdown, and integration tests against `tools/ui_preview.py`.
* CI (`.github/workflows/android.yml`) also installs the release APK on an Android 15 emulator,
  pairs it with the stand-in through the `pairing` intent extra (which only fills in the Connect
  screen), sends a message and opens Settings (`android/tools/emulator_check.py`).
