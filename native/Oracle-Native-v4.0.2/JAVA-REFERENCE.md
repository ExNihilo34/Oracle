# Oracle Java reference for native releases

The reference implementation is Oracle Java v2.157.0. Oracle Native 4.0.2 is the primary Windows client and follows the existing Oracle workspace for interaction design. Treat Java as a compatibility and regression reference. Keep the 3.x service and its independent history available while the native workspace uses it.

| Behavior to preserve | Maintenance check |
| --- | --- |
| Correct model and helper choice | Verify the destination, model identity, available memory and opt-in state. Exercise same-model overflow with one helper offline. Do not substitute a different model silently. |
| Private prompts and images | Show the search terms before transmission. Confirm that image requests skip public search. Test saved chat size limits and recovery from a malformed file. |
| Model downloads and launch | Check disk capacity, integrity, partial download recovery and error handling. Stopping the client must leave independently started services alone. |
| Machine access | Keep pairing, memory lending and conversation routing distinct. Verify permissions per device. Do not assume screen or microphone access from a successful service health check. |
| Integration | Retain the optional Java API on port 18484 while dependent installations still use it. Test Trinity refinement with the configured Oracle connection before retiring that adapter. |
| UI | Compare the active workspace and a synthetic fixture at compact and ultrawide sizes. Check keyboard navigation, title and prompt focus, history switching, project controls and the expandable monitor. |

## Recovery

Keep versioned, checksum-verified program archives apart from personal data. To inspect an older release, extract its folder beside the current version in an isolated location, supply its documented runtime and use synthetic data. Never replace a newer profile with an older bundled default. Chats, helper credentials, downloaded models, generation outputs and runtime caches are outside the release backups. A successful ZIP verification confirms the program files only.
