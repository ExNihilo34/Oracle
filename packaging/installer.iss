; Inno Setup script for Oracle (per-user install, no admin rights needed).
; Build after PyInstaller, from the repository root:
;   iscc /DAppVersion=3.11.0 packaging\installer.iss
; Output: dist\Oracle-Setup-v<version>.exe

#ifndef AppVersion
  #define AppVersion "3.11.0"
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
; Setup closes a running Oracle itself before files are replaced: see StopOracle in [Code].
; Deliberately no AppMutex: with it Setup (and the uninstaller) would stop at "Oracle is
; currently running. Please close all instances of it now", before any of this script runs,
; and Oracle's only window is its icon next to the clock. CloseApplications stays as a second
; line of defence for anything else that holds a file open.
CloseApplications=force
; Inno Setup 6.7 turns on Windows' RedirectionGuard for Setup by default. Setup that runs without
; admin rights (as this one does) passes it on to everything it starts, so the Oracle it reopens
; after an update, and the llama.cpp that Oracle starts, couldn't follow folder links (junctions)
; the owner made: llama.cpp stopped with "untrusted mount point" when a model folder had been moved
; to another drive and linked back (2026-12-20). A per-user install gains nothing from it.
RedirectionGuard=no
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
; "Oracle" may already open something else, which an update leaves as it is. The one exception is the
; native Oracle for Windows app, once: see OneOracle in [Code].
Name: "{userprograms}\Oracle"; Filename: "{app}\Oracle.exe"; Comment: "Your private AI"; AppUserModelID: "ExNihilo34.Oracle"; Check: ShortcutIsFree('{userprograms}\Oracle.lnk')
Name: "{userdesktop}\Oracle"; Filename: "{app}\Oracle.exe"; Comment: "Your private AI"; AppUserModelID: "ExNihilo34.Oracle"; Tasks: desktopicon; Check: ShortcutIsFree('{userdesktop}\Oracle.lnk')

[Registry]
; Oracle registers "start with Windows" itself (Settings → General). Remove it on uninstall.
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: none; ValueName: "Oracle"; Flags: uninsdeletevalue

[Run]
Filename: "{app}\Oracle.exe"; Description: "Open Oracle now"; Flags: nowait postinstall skipifsilent
; Oracle updating itself (oracle/selfupdate.py) runs this Setup with /VERYSILENT /RELAUNCH=window
; (the owner clicked "Install") or /RELAUNCH=tray (installed by itself while Oracle wasn't busy):
; start the new Oracle again, with its window or quietly next to the clock.
Filename: "{app}\Oracle.exe"; Flags: nowait; Check: RelaunchWanted('window')
Filename: "{app}\Oracle.exe"; Parameters: "--no-window"; Flags: nowait; Check: RelaunchWanted('tray')

[UninstallRun]
; Entries run in this order, before any file is removed.
; Stop Oracle (and with it llama.cpp) before its files are removed: first ask it to quit, as
; "Quit Oracle" does (it saves what it was doing; returns once it has gone, or after 20 seconds),
; then make sure. taskkill does nothing when Oracle has already gone.
Filename: "{app}\Oracle.exe"; Parameters: "--quit"; Flags: runhidden waituntilterminated skipifdoesntexist; RunOnceId: "QuitOracle"
Filename: "{sys}\taskkill.exe"; Parameters: "/IM Oracle.exe /F"; Flags: runhidden waituntilterminated; RunOnceId: "StopOracle"
; Then (so a running Oracle can't share itself again) remove the Tailscale Serve share that remote
; access set up: it outlives Oracle. Oracle.exe removes it only if it points at Oracle's own port
; (never anything else shared through Tailscale) and does nothing if Tailscale isn't installed.
; Its exit code is ignored: the uninstall goes on either way.
Filename: "{app}\Oracle.exe"; Parameters: "--cleanup-remote"; Flags: runhidden waituntilterminated skipifdoesntexist; RunOnceId: "RemoveTailscaleShare"

; Your chats, settings and downloaded models stay in %LOCALAPPDATA%\Oracle and the
; Hugging Face cache, so reinstalling keeps them. Delete those folders to remove them.

[Code]
const
  { The mutex a running Oracle holds (oracle/winsys.py, single_instance). }
  OracleMutex = 'Local\OracleLocalAI';

function OracleRunning(): Boolean;
begin
  Result := CheckForMutexes(OracleMutex);
end;

{ Waits until the running Oracle has gone, for Seconds at most. }
procedure WaitUntilOracleStops(Seconds: Integer);
var
  I: Integer;
begin
  for I := 1 to Seconds * 10 do
  begin
    if not OracleRunning() then
      Break;
    Sleep(100);
  end;
end;

{ Oracle starts with Windows and lives next to the clock, so it is nearly always running when
  a newer Setup is started. Close it for the owner: ask it to quit, as "Quit Oracle" does
  (Oracle.exe --quit returns once it has gone, or after 20 seconds), then make sure with
  taskkill, which also covers version 1.0.0 (it doesn't know --quit). Ending Oracle ends
  llama.cpp with it. }
procedure StopOracle();
var
  Exe: String;
  ResultCode: Integer;
begin
  if not OracleRunning() then
    Exit;
  Exe := ExpandConstant('{app}\Oracle.exe');
  if FileExists(Exe) then
    Exec(Exe, '--quit', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  WaitUntilOracleStops(2);
  if not OracleRunning() then
    Exit;
  Exec(ExpandConstant('{sys}\taskkill.exe'), '/IM Oracle.exe /F', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  WaitUntilOracleStops(10);
end;

var
  { Set once the new files are in place (the [Run] entries then start Oracle). }
  FilesInstalled: Boolean;
  { Setup closed a running Oracle (so it must start one again, whatever happens). }
  StoppedOracle: Boolean;

{ /RELAUNCH=window or /RELAUNCH=tray: Oracle started this Setup to update itself. }
function RelaunchWanted(How: String): Boolean;
begin
  Result := CompareText(ExpandConstant('{param:relaunch|}'), How) = 0;
end;

{ False when the shortcut opens another program that exists. True when there is no such shortcut,
  when it opens this Oracle already, or when it leads nowhere. }
function ShortcutIsFree(Name: String): Boolean;
var
  Shell, Link: Variant;
  Target: String;
begin
  Result := True;
  Name := ExpandConstant(Name);
  if not FileExists(Name) then
    Exit;
  try
    Shell := CreateOleObject('WScript.Shell');
    Link := Shell.CreateShortcut(Name);
    Target := Link.TargetPath;
    if (Target <> '') and FileExists(Target) then
      Result := CompareText(Target, ExpandConstant('{app}\Oracle.exe')) = 0;
  except
    Log('Could not read ' + Name + ': ' + GetExceptionMessage);
  end;
end;

{ Runs after "Install" is clicked and before any file is replaced. }
function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  StoppedOracle := OracleRunning();
  StopOracle();
  Result := '';
end;

{ The native Oracle for Windows app (Oracle-Windows-v4.x.exe, up to 4.7.1) gave its shortcuts the
  name "Oracle" too. Since 3.10 this Oracle is the one for Windows again: those shortcuts open it,
  and the native app, which stays installed, gets "Oracle native app" in the Start menu. That
  shortcut is also the mark that this was done: whoever points "Oracle" back at the native app
  afterwards keeps it that way. }
function NativeTarget(Shell: Variant; Name: String): String;
var
  Link: Variant;
  Target, Exe: String;
begin
  Result := '';
  if not FileExists(Name) then
    Exit;
  Link := Shell.CreateShortcut(Name);
  Target := Link.TargetPath;
  Exe := Lowercase(ExtractFileName(Target));
  if (Pos('oracle-windows-v', Exe) = 1) and (ExtractFileExt(Exe) = '.exe') and FileExists(Target) then
    Result := Target;
end;

procedure PointShortcut(Shell: Variant; Name, Target, Comment: String);
var
  Link: Variant;
begin
  Link := Shell.CreateShortcut(Name);
  Link.TargetPath := Target;
  Link.Arguments := '';
  Link.WorkingDirectory := ExtractFileDir(Target);
  Link.IconLocation := Target + ',0';
  Link.Description := Comment;
  Link.Save();
end;

procedure OneOracle();
var
  Shell: Variant;
  Names: array of String;
  Mark, Target: String;
  I: Integer;
begin
  Mark := ExpandConstant('{userprograms}\Oracle native app.lnk');
  if FileExists(Mark) then
    Exit;
  SetArrayLength(Names, 3);
  Names[0] := ExpandConstant('{userprograms}\Oracle.lnk');
  Names[1] := ExpandConstant('{userdesktop}\Oracle.lnk');
  Names[2] := ExpandConstant('{userappdata}\Microsoft\Internet Explorer\Quick Launch\User Pinned\TaskBar\Oracle.lnk');
  try
    Shell := CreateOleObject('WScript.Shell');
    for I := 0 to 2 do
    begin
      Target := NativeTarget(Shell, Names[I]);
      if Target <> '' then
      begin
        { The way back first: without it nothing is changed. }
        if not FileExists(Mark) then
          PointShortcut(Shell, Mark, Target, 'The native Oracle for Windows app');
        PointShortcut(Shell, Names[I], ExpandConstant('{app}\Oracle.exe'), 'Your private AI');
      end;
    end;
  except
    Log('Could not change the shortcuts: ' + GetExceptionMessage);
  end;
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssPostInstall then
  begin
    FilesInstalled := True;
    OneOracle();
  end;
end;

{ Safe rollback for self-updates: when Setup stops before the new files are in place (Inno Setup
  then puts the old files back), start the Oracle that was there before, so an update that fails
  never leaves the owner without Oracle. }
procedure DeinitializeSetup();
var
  Exe: String;
  Params: String;
  ResultCode: Integer;
begin
  if FilesInstalled or not StoppedOracle then
    Exit;
  if not (RelaunchWanted('window') or RelaunchWanted('tray')) then
    Exit;
  Exe := ExpandConstant('{app}\Oracle.exe');
  if not FileExists(Exe) then
    Exit;
  Params := '';
  if RelaunchWanted('tray') then
    Params := '--no-window';
  Exec(Exe, Params, '', SW_SHOWNORMAL, ewNoWait, ResultCode);
end;
