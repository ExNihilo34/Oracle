# Oracle for Windows v1.0.0

Extract the complete x64 folder, then open **Oracle-Windows-v1.0.0.exe**. Windows needs the .NET 10 Desktop Runtime and Microsoft Edge WebView2 Runtime. This is an unsigned review package. Verify the download against its SHA-256 file before use.

## Two ways to work

**Workspace** opens your existing Oracle 3.5+ desktop interface on this PC. Start the local Oracle service on port 8484 first, or choose the start option if the existing installation is detected. The native window hosts that interface with WebView2 and a separate browser profile. The local service still owns your projects, chats, settings, models, machines and permissions. Use F6 for workspace navigation. Browsing away from the local workspace is restricted. Review any permission or download dialog carefully.

**Direct chat** opens with Ctrl+Shift+D, the button at the top of the workspace or the --direct startup option. Ctrl+Shift+O returns to Workspace. Direct chat works independently with a local llama.cpp endpoint or the optional Oracle Java connection. Choose a model under settings. You can also start a compatible local server with a GGUF model. No weights or inference engine are bundled.

Direct chat can attach a PNG or JPEG to a vision-capable model. Large photos are resized. Web search is on by default for new text chats. Inspect the proposed search terms before sending them to Bing, skip the search or turn it off. Image requests skip search. Remote model and memory sharing options depend on a compatible service and previously paired devices. Check routing before sending private content.

## Data and recovery

Direct chat stores ordinary unencrypted conversation files, including attachments and web references, in %LOCALAPPDATA%\Oracle-Windows-v1\Direct. Keep sensitive information out of chats. Its history is separate from the service workspace and the earlier preview. Browser data is kept in the adjacent WebView folder. Closing the client does not uninstall the service or erase its history.

If the workspace cannot load, verify the service is running, retry and check that WebView2 is installed. Direct chat remains available. You can reopen your original Oracle desktop at any time.

## Development

Use the .NET 10 SDK and PowerShell 7. Run ./Build.ps1 to verify the pinned WebView2 package, run core and layout checks and publish the folder in dist. Use -Offline with a populated .build/feed. The optional Host test uses a disposable directory and a read-only synthetic fixture on port 19483. In the upstream repository start node tests/Host/fixture.cjs from windows before launching that test. Keep test data separate from personal profiles. The fixture requires the original oracle/web files.

The app includes Chakra Petch and Share Tech Mono under their bundled OFL licenses. See the included WebView2 license and notice files.
