; Inno Setup script for Oracle (per-user install, no admin rights needed).
; Build after PyInstaller, from the repository root:
;   iscc /DAppVersion=1.0.0 packaging\installer.iss
; Output: dist\Oracle-Setup-v<version>.exe

#ifndef AppVersion
  #define AppVersion "1.0.0"
#endif

[Setup]
AppId={{6F1C2B7E-4D3A-4E8B-9C51-0A7D2E9F3B64}
AppName=Oracle
AppVersion={#AppVersion}
AppVerName=Oracle {#AppVersion}
AppPublisher=ExNihilo34
AppPublisherURL=https://github.com/ExNihilo34/Oracle
AppSupportURL=https://github.com/ExNihilo34/Oracle
VersionInfoVersion={#AppVersion}
DefaultDirName={localappdata}\Programs\Oracle
DisableDirPage=yes
DisableProgramGroupPage=yes
DisableReadyPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
OutputDir=..\dist
OutputBaseFilename=Oracle-Setup-v{#AppVersion}
SetupIconFile=oracle.ico
UninstallDisplayIcon={app}\Oracle.exe
UninstallDisplayName=Oracle
WizardStyle=modern
Compression=lzma2/ultra64
SolidCompression=yes
; Ask a running Oracle to close before files are replaced.
AppMutex=OracleLocalAI,Local\OracleLocalAI
CloseApplications=force
RestartApplications=no

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Shortcuts:"

[Files]
Source: "..\dist\Oracle\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[InstallDelete]
; Remove files of the previous version so old modules never linger.
Type: filesandordirs; Name: "{app}\_internal"

[Icons]
Name: "{userprograms}\Oracle"; Filename: "{app}\Oracle.exe"; Comment: "Your private AI"
Name: "{userdesktop}\Oracle"; Filename: "{app}\Oracle.exe"; Comment: "Your private AI"; Tasks: desktopicon

[Registry]
; Oracle registers "start with Windows" itself (Settings → General). Remove it on uninstall.
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: none; ValueName: "Oracle"; Flags: uninsdeletevalue

[Run]
Filename: "{app}\Oracle.exe"; Description: "Open Oracle now"; Flags: nowait postinstall skipifsilent

[UninstallRun]
; Entries run in this order, before any file is removed.
; Stop Oracle (and with it llama.cpp) before its files are removed.
Filename: "{sys}\taskkill.exe"; Parameters: "/IM Oracle.exe /F"; Flags: runhidden waituntilterminated; RunOnceId: "StopOracle"
; Then (so a running Oracle can't share itself again) remove the Tailscale Serve share that remote
; access set up: it outlives Oracle. Oracle.exe removes it only if it points at Oracle's own port
; (never anything else shared through Tailscale) and does nothing if Tailscale isn't installed.
; Its exit code is ignored: the uninstall goes on either way.
Filename: "{app}\Oracle.exe"; Parameters: "--cleanup-remote"; Flags: runhidden waituntilterminated skipifdoesntexist; RunOnceId: "RemoveTailscaleShare"

; Your chats, settings and downloaded models stay in %LOCALAPPDATA%\Oracle and the
; Hugging Face cache, so reinstalling keeps them. Delete those folders to remove them.
