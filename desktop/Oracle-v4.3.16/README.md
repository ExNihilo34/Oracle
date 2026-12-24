# Oracle 4.3.16

Oracle’s Windows desktop application renders its own chat, history, projects, models, tools and Delphi views in C# with WPF on .NET 10. General chats is the default sidebar. Project conversations remain available from Projects, All chats and search. Shared data stays with the local service. The Windows application uses structured HTTP responses and can also run a local model directly.

![Oracle home with sample conversations](examples/unified.png)

[Windows guide](windows/README.md) · [Engineering notes](DESIGN-RESEARCH.md) · [Release checks](REVIEW.md) · [Earlier history](JAVA-REFERENCE.md)

![Delphi panel with simulated readings](examples/delphi.png)

## Build

Use Windows x64, PowerShell 7.2 or newer and the .NET 10 SDK with its Windows desktop targeting pack. No third-party UI packages are needed.

```powershell
Set-Location windows
.\Build.ps1 -Offline
python -I -B tests/test_delphi_host.py
.\Package.ps1
```

The build runs isolated tests and publishes to `dist\Oracle-Windows-v4.3.16`. Packaging verifies files and checksums, then creates versioned application, release and separate backup folders next to the source tree. It refuses to overwrite existing releases. Choose a new empty destination with `-OutputRoot` for a packaging rehearsal.

Testing a particular local Gemma installation is optional. The opt-in `-TestGemma` fixture requires matching model files and an approved engine hash. The read-only integration check `dotnet run --project tests/CoreTests.csproj -c Release -- --live-library` prints counts and flags only.

## Service approval integration test

After building on Windows, run this optional check from the repository root with the service test dependencies installed. It uses a mock model, two reads of a temporary chat and the Windows request parser and answer builder. Only the isolated test service receives the answer. The approved example calculates 17 times 23. Its second run verifies denial. Three further checks verify the same file edit with a folder-qualified, short or Windows-style path in an isolated work folder. Network transport and live profiles are excluded.

```powershell
$env:ORACLE_NO_LIVE_INFO='1'
python -m pytest -p tests.conftest -q desktop/Oracle-v4.3.16/windows/tests/service_roundtrip.py
```

## Delphi helper

The optional `windows/DelphiHost.py` is a one-shot settings helper. The administrator installs it on Delphi under `~/Library/Application Support/Oracle/Control-v4.1.0/` with private permissions. The local Windows file `%LOCALAPPDATA%\Oracle-Windows-v4\DelphiHost.txt` names the verified non-root SSH user and private IPv4 destination in user@address form. Both files stay outside the application package. No keys, passwords, pairing secrets or actual host addresses belong in this source tree.

The app uses the system SSH client with strict host verification and non-interactive authentication. No helper listens for incoming connections. The helper verifies the Mac name and Oracle service before reading or updating the three startup preferences. Login and wake settings do not guarantee service availability before a user signs in.
