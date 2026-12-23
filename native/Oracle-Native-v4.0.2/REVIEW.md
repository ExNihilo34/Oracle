# Release review · Oracle Native for Windows 4.0.2

## Verified before packaging

| Area | Evidence from Windows |
| --- | --- |
| Build | Release build and publish for win-x64. The host build reported zero warnings and errors. |
| Core | 377 synthetic checks for storage, settings, search, routing, network responses, malformed input, streaming and recovery. |
| Local models | 23 engine and model checks including discovery and launch constraints. |
| File handling | 38 plain text import checks. Separate transcript and history tests covered UTF-8, cancelled and locked replacements, failed saves, temporary chats, v1 read-only access and branch independence. |
| Native interface | 49 workflow checks and 49 in-memory conversation checks. Included simulated live cancellation, failed retry, a disappearing model and reopening a chat without resending. |
| Large histories | 11 visible list containers in the 2,500-chat fixture. A search jumped to message 3 in a 245-message thread. Compact and ultrawide rendering and model selection were exercised. |
| Local inference | Gemma 4 E4B Q4_K_M with matched vision on Windows with an RTX 4060. The model answered arithmetic, retried while preserving a draft and named the color of a generated image. All four turns reopened. The child process exited and released its port. |
| Workspace | A real WebView2 control with a loopback fixture exercised section navigation, restricted host access, permission decisions, unavailable service, reconnect and draft retention. |
| Connectivity | Separate metadata-only probe of Oracle 3.6.0 and a public example search. Both succeeded during development. |

## Visual review

The WPF harness includes 36 drag-and-drop and attachment checks, command palette and menu tests, session graph checks, focus and text sizing tests, and model library state checks. A live negative test confirmed a missing replacement file left the loaded Gemma model and its port intact. File validation does not guarantee available memory or model compatibility. The harness exercises 478, 750, 790, 1,280, 1,520 and 3,440 pixel widths, including the short-window sidebar, model selection, code, image input and ordinary chat. It checks the switch between grouped welcome content and full-height reading, and verifies compact touch targets and minimum history space. The ten Windows icon frames and the shared welcome image come from the same offline geometry. The original workspace keeps its own web content and theme.

## Release boundaries

The Windows desktop version is 4.0.2. The service is independently versioned. The distribution uses installed Windows runtimes and is unsigned. It contains no model weights, engine, user profile, credentials, system shortcuts or development caches.

The fixture verifies workspace navigation and error handling. It does not establish that every underlying service action succeeds. No real paired-machine inference, Council sessions, microphone or screen control sessions were performed. Physical Explorer drag gestures, other models and GPUs, a fresh Windows installation, assistive technology and sustained production loads need separate validation. Search availability and answer quality can vary.

Use [the build instructions](README.md) to repeat the checks. See [the Windows guide](windows/README.md) for storage, temporary chats and recovery.
