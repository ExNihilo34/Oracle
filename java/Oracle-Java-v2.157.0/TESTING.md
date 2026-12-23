# Oracle Java v2.157.0 setup and verification

[Back to the user guide](README.md)

## Restore the program

1. Close any running Oracle Java version. Extract the versioned folder from the backup. Keep `lib`, the launcher and `Oracle-Java-v2.157.0.jar` together.
2. The Windows launcher looks for the 64-bit `jre1.8.0_321` runtime in the adjacent `java-tools` folder, then inside this release, then under `%ProgramFiles%\Java`. The launcher leaves the system Java selection unchanged.
3. Keep the separately installed llama.cpp engine, GGUF weights and any matching vision projector available. By default Oracle finds the latest matching Windows engine under `%USERPROFILE%\AppData\Local\Oracle\engine`. A different executable can be specified below.
4. Double-click **Oracle.exe**. To use the command-line launcher, open **Start Oracle Java v2.157.0.cmd**. If the port is busy, close the other Java version. The default data folder is shared across Oracle Java v1 and v2 releases. For a separate profile, specify a new dedicated folder with `-Doracle.data`.

The program folder excludes the runtime, inference engine, model weights, personal data and Trinity. If backing up chats, close Oracle first and back up the data directory separately. Keep that archive private.

## Building from source

The Git source folder excludes compiled files. The Windows package includes the JARs and launcher. In Windows PowerShell, run `.\Restore-Libraries.ps1` once. It retrieves Gson and Apache PDFBox from Maven Central, checks the exact SHA-256 digests and leaves any existing files intact. The local archive includes the two libraries. Use `.\Build.ps1 -Test -Jdk 'C:\path\to\jdk' -Runtime 'C:\path\to\jre1.8.0_321'` to build the application and run its offline tests. The launcher finds the runtime in the locations listed above.

The JDK and runtime are separate. The build checks for a JDK on the path or in `JAVA_HOME`. If you only have Java 8 Update 321 installed as a runtime, use a JDK that supports `--release 8` to compile. Keep all inputs from trusted sources.

### Windows icon and launcher

To change the artwork, edit `web/icons/favicon.svg` and keep the shape in `web/device/device.html` in sync. Run `node tests/BuildIcons.cjs` with Playwright and Chrome installed before rebuilding the JAR. It writes ten icon sizes into `Oracle-v2.157.0.ico` and creates the matching desktop and browser images.

After building the JAR, run `powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\windows\Build-Launcher.ps1` from this folder. This optional step uses the 64-bit .NET Framework 4 compiler to build Oracle.exe and checks the Java runtime. The command-line launcher works independently.

The three font files and their licenses live under `web/assets/fonts`. Both desktop and browser use the same files. No font installation or external font service is needed.

## Verification

Run from PowerShell in the release folder. Close the program before rebuilding.

~~~powershell
& '.\Start Oracle Java v2.157.0.cmd' --check-runtime
.\Build.ps1 -Test
~~~

The launcher and JAR check for 64-bit Java 8 Update 321. The build checks the bundled libraries, targets Java 8 bytecode and runs tests in temporary directories. To rebuild, use a JDK 8 compiler or a later compiler supporting `--release 8`. The build tries `JAVA_HOME`, the system compiler in that order. The `-Jdk` and `-Runtime` parameters accept different installation directories.

The offline suites use temporary profiles and local stand-ins. Each suite starts a separate JVM and gets a 120-second time limit. The default is at most three test processes at once. Pass `-Jobs 1` to run in order on a smaller computer. The build disables public searches during these tests. On the earlier v1.2 build, separate checks exercised a live three-step Council review on CPU, a web-assisted answer with two sources, spoken audio in memory, a local vision proposal over synthetic shapes and the installed Tailscale identity service. No physical input or real screen content was needed.

The default GPU Council attempt timed out under memory pressure. The CPU retry used a 4096-token context and vision off in a temporary profile. This did not change your saved settings. In the vision test the model proposed a point ten pixels from the center of a synthetic yellow circle. Manual review is essential. See [Voice and Screen](VOICE-SCREEN.md).

In an earlier v1.2 live run with the installed Gemma 4 E4B Q4_K_M model and an 8,192-token context, Oracle Java streamed a reply, answered a question about a test image and stopped a running request. This verified the local engine connection. It did not measure answer quality.

See the [release review](RELEASE-REVIEW.md) for current checks and limits and the [earlier review](GENERATION-REVIEW.md) for results through v2.17.0.

## Sharing checks

The offline tests use synthetic loopback peers and disposable preferences. The Machines test holds one local response open, verifies that a second reply uses an already loaded exact match, then verifies that the first request finishes locally. Tests cover disabled helpers and stale settings, missing builds, loaded and unloaded models, split sizes, large contexts and cancellation.

For a live check, pair the helper with the original app and enable lending. Open Machines in Oracle Java. Confirm the build and available capacity, then load a model larger than local GPU memory. Look for the helper in the active list. Test with a synthetic greeting and monitor the helper's memory use. To check overflow separately, load identical model identifiers and quantizations on the two computers, turn off web search and send two overlapping test questions in separate chats. Check the second reply's model and machine. A different quantization must keep that chat local when same-model sharing is selected.

The loopback API uses GET and PUT /api/machines and POST /api/machines/refresh. PUT requires the current version, enabled, mode (off, same or any), pool (off, auto or all) and disabled (an array of helper ids). A stale version returns 409. Local clients that intentionally support helper replies can set `oracle_helpers` to true in a chat completions request and list remote selections with GET /api/models. Other clients use local selections only. No request enables borrowing by itself.

| Suites | Coverage |
| --- | --- |
| Artifacts, Chats, Library | Conversation history, images, streaming, queued replies, cancellation, chat search, feedback, reminders, projects, notes, documents, versioning and restart |
| Engine, Gateway, Monitor | Stalled stream cancellation, local request validation, packaged web pages, absence of generation routes, preferences and hardware counters |
| DesktopFlow, NativeDesktop | Chat controls, search, retry, rain preference, window sizes, draft picture previews, type checks and local file handling |
| NativeMonitor, NativeSettings, NativeTranscript | Polling lifecycle, custom model settings, stale saves, text formatting, scrolling, gallery previews and actions |
| TrinityLauncher | Missing installation, exact sibling path, working directory and launch arguments using temporary files without starting Trinity |
| Council, Voice, Screen | Six Council styles, shutdown and cancellation, spoken drafts, single-action approval, stale screen handling |
| Pairing, WebSearch | Explicit approvals, isolation, expiry, revocation, search filtering, provider fallback and source checking |

Warnings about unreadable records during the Library test come from intentional damaged-file fixtures. The release JAR was also checked for the absence of rendering classes and media web assets. The modified browser scripts passed syntax checks.

For a separate live test, use `.\Build.ps1 -LiveTest`. This repeats the offline tests, loads the automatically selected local model with a temporary profile, checks streamed text and cancellation, and asks about the bundled Oracle icon if the model reports vision support. It requires enough available memory to load the model.

## Local controls

Pass `--browser` to open the browser companion, `--no-browser` for the local server alone or `--no-tray` to skip the tray icon. Running the JAR directly with `--compatible-java8` permits a later 64-bit Java 8 update and prints a warning. Put JVM properties before `-jar`.

| Property | Use |
| --- | --- |
| `-Doracle.port=18484` | Change the listening port on this PC |
| `-Doracle.data=...` | Choose an independent Oracle Java data directory |
| `-Doracle.llama=...` | Specify the full path to a trusted local llama-server executable |
| `-Doracle.models=...` | Replace the default GGUF scan locations with one local folder |
| `-Doracle.backend=http://127.0.0.1:PORT` | Connect to a separately managed compatible local model server |

Oracle listens on `127.0.0.1`. Local clients can use `GET /v1/models` and `POST /v1/chat/completions` without signing in. Keep this port private and use trusted models and documents. Java 8u321 is an older runtime. See [Oracle’s archive notice](https://www.oracle.com/java/technologies/javase/javase8u211-later-archive-downloads.html).

## Libraries

- [Gson 2.11.0](https://github.com/google/gson/blob/gson-parent-2.11.0/LICENSE) handles JSON under Apache License 2.0. The license text also appears at the start of the PDFBox license file.
- [Apache PDFBox App 2.0.35](https://pdfbox.apache.org/) extracts PDF text. See the [license](LICENSE-PDFBox.txt) and [notices](NOTICE-PDFBox.txt).
- The desktop uses Java Swing. The optional browser companion retains the Oracle chat and project interface.

## Browser appearance

From this folder, run **node tests/ThemeBrowserTest.cjs** with Node 20 or newer and Playwright available. On Windows the test uses a temporary Chrome profile. Set ORACLE_BROWSER to choose another installed Chromium channel. This optional test serves the packaged interface from disk with synthetic replies and checks four themes, persistence, keyboard search and composer placement from a phone-sized viewport to ultrawide. No live profile or model is needed.
