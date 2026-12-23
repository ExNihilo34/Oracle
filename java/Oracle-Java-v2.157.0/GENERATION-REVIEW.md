# Oracle Java v2.17.0 engineering review

[User guide](README.md) · [Build and test](TESTING.md) · [Desktop view](examples/desktop.png) · [Compact view](examples/compact.png)

The Windows desktop edition began at Java v1.2.0. Each pass carried forward its predecessor. The original application folders, Mac service and agent settings were left in place. The desktop uses the existing Java profile by default. To try a clean profile, follow the setup guide.

## Test record

Each row counts offline suites. These counts include regression checks from previous builds. Local ZIP backups contain the runnable JAR and the two verified libraries. The public repository contains the final source package, tests and application assets.

| Version | Main change | Suites |
| --- | --- | ---: |
| 2.0.0 | Portable source build, checked dependency restore and version-aware Trinity launch | 17 |
| 2.1.0 | Exact public query preview, per-draft search choice and Unicode-safe search truncation | 18 |
| 2.2.0 | Responsive desktop layout, collapsible sidebar, model toolbar and connection state | 19 |
| 2.3.0 | Expandable composer, accessible status details and responsive Oracle home artwork | 20 |
| 2.4.0 | Editable chat titles, starred conversations, custom instructions and stale-edit guard | 20 |
| 2.5.0 | Local full-message search, ranked result picker and transcript navigation | 20 |
| 2.6.0 | UTF-8 text export of an entire chat branch without hidden data or replacing files | 21 |
| 2.7.0 | Native project creation, browsing, project chat startup and privacy guidance | 22 |
| 2.8.0 | Navigate saved reply versions and restore linked follow-up messages on desktop | 23 |
| 2.9.0 | Skip unchanged history reads and transfer just the active reply during desktop generation | 24 |
| 2.10.0 | Draft undo and selection isolation, same-chat search and bounded parallel suite runner | 25 |
| 2.11.0 | Thinking effort on the next message or retry with model-aware defaults | 26 |
| 2.12.0 | Searchable keyboard action picker and first-use shortcut help | 27 |
| 2.13.0 | Explicit local or public retry choice and server guard against changed search terms | 27 |
| 2.14.0 | Block stale model selections and sending during switches, retain a new chat after failed sends | 27 |
| 2.15.0 | Six editable prompt starters with selected placeholders and no automatic submission | 28 |
| 2.16.0 | Prevent undo of rejected drafts and test packaged version, runtime, web cache and libraries | 29 |
| 2.17.0 | Untitled search results, minimum-width capture, source setup guide and release review | 29 |

## What was checked

- The build targets Java 8 class version 52. Tests run under 64-bit Java 8 Update 321. Offline model, provider and chat fixtures use disposable profiles. The package test checks the launcher, JAR entry point, dependency paths, cache name and release version.
- The desktop layout tests cover 790 × 568 through 3440 × 1440. The screenshots come from real Swing panels with an empty test profile. Keyboard navigation, draft separation, version selection, project lists, public query exclusions, export integrity and control boundaries have automated coverage.
- Unchanged desktop polls return a small idle marker. While a reply streams, updates can carry just the current reply. A changed conversation revision requests a full snapshot. The tests check idle reuse, active updates, stale IDs and the 150-message display window. This is a transfer reduction, with no claim about model speed.
- During the v2.5.0 pass, an isolated live model check streamed a short answer, returned a description for the bundled application icon and cancelled another request. The local engine reported an 8,192-token context and vision support. No inference-quality score was measured.
- The restore procedure checks SHA-256, extracts each archive into a new directory, compares each file to the release folder, checks the extracted JAR runtime and rebuilds the tests against that copy.

## Findings and limits

The packaging review found that replacing a version everywhere could change unrelated test names and a dependency filename. The upgrade script now changes only application version markers. The corrected builds passed before archiving.

This review did not connect other devices, use the microphone, control a physical screen or deploy to a Mac. The screen and voice suites use test data. Model and GPU performance will vary. Web search starts enabled and may send the displayed public terms to Bing or Wikipedia. Review them before sending. Local profile files and text exports are unencrypted. A trusted local installation is required for companion programs.
