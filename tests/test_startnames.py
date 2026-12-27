"""What a script starts by a name alone, for the person's "Always ask about" list."""

import contextlib
import json
import time
from pathlib import Path

import pytest

from oracle import risks as r
from oracle import startnames

LISTED = ("larkapp", "lark desk", "d:\\larkhome")

# Scripts that start it. ⏎ is a new line.
STARTS = {
    ".bat": r"""start larkapp
@echo off⏎start "" LarkApp
start "My window" /min larkapp.exe --quiet
start /d C:\tools larkapp
cmd /c start larkapp
cmd /c "start larkapp"
larkapp
call larkapp.cmd
"C:\Program Files\LarkApp\go.exe" --now
if exist x.txt start larkapp
if exist x.txt (start larkapp) else (echo no)
set APP=larkapp⏎start "" %APP%
for %%a in (one larkapp) do start "" %%a
powershell -Command "Start-Process larkapp"
powershell -NoProfile -ExecutionPolicy Bypass -File larkapp.ps1
echo hello & start larkapp
git pull && larkapp
python -m larkapp
python D:\larkhome\run.py
call :go larkapp⏎exit /b⏎:go⏎start "" %1
start "Lark Desk.lnk"
start larkapp://open
sc start larkapp
net start larkapp
schtasks /run /tn larkapp
start "" "D:\larkhome\x.exe"
start python larkapp""",
    ".ps1": r"""Start-Process larkapp
Start-Process -FilePath "larkapp" -ArgumentList "-x"
Start-Process -WorkingDirectory C:\tools -FilePath larkapp.exe
Start-Process "C:\Tools\LarkApp.exe" -Verb RunAs
Start-Process -WindowStyle Hidden larkapp
& "larkapp"
& 'C:\Tools\larkapp.exe' --x
larkapp --x
$app = "larkapp"⏎Start-Process $app
$p = Start-Process larkapp -PassThru
foreach ($a in "one", "larkapp") { Start-Process $a }
$apps = @("one", "larkapp")⏎foreach ($a in $apps) { Start-Process $a }
function Go($n) { Start-Process $n }⏎Go "larkapp"
if ($true) { start larkapp }
Invoke-Item "C:\x\larkapp.lnk"
Invoke-Expression "start larkapp"
[System.Diagnostics.Process]::Start("larkapp")
Start-Process cmd -ArgumentList "/c start larkapp"
Start-Process powershell -ArgumentList "-File", "larkapp.ps1"
(New-Object -ComObject WScript.Shell).Run("larkapp")
Start-Service larkapp
try { larkapp } catch { Write-Host "no" }""",
    ".sh": r"""open -a LarkApp
open -a "Lark Desk"
open /Applications/LarkApp.app
#!/bin/sh⏎larkapp &
nohup larkapp > /dev/null 2>&1 &
sudo -u bob larkapp
exec larkapp "$@"
bash -c "larkapp --x"
APP=larkapp⏎open -a "$APP"
APP=larkapp⏎$APP --go
CMD="open -a LarkApp"⏎$CMD
for a in one larkapp; do open -a "$a"; done
apps=(one larkapp)⏎for a in "${apps[@]}"; do open -a "$a"; done
go() { open -a "$1"; }⏎go larkapp
if true; then larkapp; fi
test -x x && larkapp
x=$(larkapp --version)
echo `larkapp`
timeout 5 larkapp
env A=b larkapp
echo one | xargs -n 1 larkapp
find . -name x -exec larkapp {} \;
python3 -m larkapp
python3 -c "import os; os.system('open -a LarkApp')"
osascript -e 'tell application "LarkApp" to activate'
npx larkapp
uv run larkapp
docker start larkapp
systemctl --user start larkapp
case "$1" in⏎  go) larkapp ;;⏎esac
eval "larkapp"
echo it\'s fine⏎larkapp""",
    ".py": r"""import os⏎os.system('start larkapp')
import os⏎os.startfile("larkapp")
import subprocess⏎subprocess.run(["larkapp"])
import subprocess⏎subprocess.run("larkapp")
import subprocess⏎subprocess.Popen(["open", "-a", "LarkApp"])
import subprocess as sp⏎sp.run(["cmd", "/c", "start", "", "larkapp"])
from subprocess import Popen as P⏎P("start larkapp", shell=True)
import subprocess⏎APP = "larkapp"⏎subprocess.run([APP, "--x"])
import subprocess⏎APP = "larkapp"⏎subprocess.run(f"start {APP}", shell=True)
import subprocess⏎subprocess.run("start " + "larkapp", shell=True)
import subprocess⏎subprocess.run("start %s" % "larkapp", shell=True)
import subprocess⏎subprocess.run("start {}".format("larkapp"), shell=True)
import subprocess⏎for a in ["one", "larkapp"]:⏎    subprocess.run(["open", "-a", a])
import subprocess⏎def go(name):⏎    subprocess.run(["open", "-a", name])⏎go("larkapp")
import subprocess⏎APPS = {"a": "larkapp"}⏎subprocess.run([APPS["a"]])
import subprocess⏎APPS = {"a": "larkapp"}⏎for k, v in APPS.items():⏎    subprocess.run([v])
import subprocess⏎class A:⏎    def __init__(self):⏎        self.app = "larkapp"⏎    def go(self):⏎        subprocess.Popen([self.app])
import subprocess⏎from pathlib import Path⏎subprocess.run([str(Path("C:/x") / "larkapp.exe")])
import subprocess⏎cmd = ["open", "-a"]⏎subprocess.run(cmd + ["LarkApp"])
import subprocess, shlex⏎subprocess.run(shlex.split("open -a LarkApp"))
import subprocess, sys⏎subprocess.run([sys.executable, "-m", "larkapp"])
import subprocess, sys⏎subprocess.run([sys.executable, "D:/larkhome/x.py"])
import os⏎os.execvp("larkapp", ["larkapp"])
import os⏎os.spawnl(os.P_NOWAIT, "/bin/larkapp", "larkapp")
import asyncio⏎async def m():⏎    await asyncio.create_subprocess_exec("larkapp", "--x")
import subprocess⏎subprocess.run(["powershell", "-Command", "Start-Process larkapp"])
import runpy⏎runpy.run_module("larkapp")""",
    ".js": r"""const { exec } = require("child_process");⏎exec("start larkapp");
require("child_process").spawn("larkapp", ["--x"]);
const cp = require("child_process");⏎cp.spawn("open", ["-a", "LarkApp"]);
const { execSync } = require("child_process");⏎const app = "larkapp";⏎execSync(`start ${app}`);""",
    ".vbs": """CreateObject("WScript.Shell").Run "larkapp"⏎Set s = CreateObject("WScript.Shell")⏎s.Run "larkapp", 0""",
    ".ahk": """Run, larkapp⏎Run "larkapp" """,
    ".rb": """system("open -a LarkApp")⏎`larkapp`""",
    ".applescript": """tell application "LarkApp" to activate⏎do shell script "open -a LarkApp" """,
}

# Scripts that only have the word in them.
ONLY_NAMES = {
    ".bat": r"""rem start larkapp
:: start larkapp
@rem larkapp
echo Starting larkapp...
echo larkapp > log.txt
type D:\larkhome\log.txt
copy D:\larkhome\a.txt b.txt
set APP=larkapp
if "%1"=="larkapp" echo yes
tasklist | findstr larkapp
taskkill /im larkapp.exe
start "larkapp report" notepad.exe
start notepad D:\larkhome\log.txt
start D:\larkhome\report.pdf
start https://example.com/larkapp
python tool.py --name larkapp
python report.py D:\larkhome\log.txt
git commit -m "start larkapp"
explorer D:\larkhome
title larkapp
for %%a in (one larkapp) do echo %%a
goto larkapp⏎:larkapp⏎echo x
echo a & rem start larkapp""",
    ".ps1": r"""# Start-Process larkapp
<#⏎Start-Process larkapp⏎#>
Write-Host "Starting larkapp"
Write-Output "a; larkapp; b"
Get-Process larkapp
Stop-Process -Name larkapp
Get-Content D:\larkhome\log.txt
$name = "larkapp"⏎Write-Host $name
if ($name -eq "larkapp") { Write-Host "x" }
$apps = @("one", "larkapp")⏎$apps | ForEach-Object { Write-Host $_ }
$apps = "one", "larkapp"
switch ($x) { "larkapp" { Write-Host 1 } }
Start-Process notepad -ArgumentList "D:\larkhome\log.txt"
Start-Process -WorkingDirectory D:\larkhome notepad
$t = @{ larkapp = 1; b = "larkapp" }
Log "larkapp started"
$x.Contains("larkapp")
$text = @"⏎start larkapp⏎"@⏎Write-Host $text
param([string]$App = "larkapp")⏎Write-Host $App
Test-Path "C:\larkapp.exe"
[Environment]::SetEnvironmentVariable("APP", "larkapp")""",
    ".sh": r"""# open -a LarkApp
#!/bin/sh⏎# larkapp⏎echo hi  # ; larkapp
echo "Starting larkapp"
echo 'a; larkapp; b'
echo "usage:⏎larkapp --x⏎"
printf '%s\n' larkapp
cat D:/larkhome/log.txt
cat <<EOF⏎larkapp --x⏎EOF
cat > note.txt <<'EOF'⏎larkapp isn't it⏎EOF⏎echo done
grep larkapp log.txt | sort
ps aux | grep larkapp
pgrep larkapp || echo no
pkill larkapp
APP=larkapp⏎echo $APP
[ "$1" = larkapp ] && echo yes
[[ $1 == larkapp ]] && echo yes
case "$1" in⏎  larkapp) echo yes ;;⏎  one|larkapp) echo no ;;⏎esac
apps=(one larkapp)⏎echo "${apps[@]}"
for a in one larkapp; do echo "$a"; done
larkapp() { echo hi; }
git commit -m "Fix larkapp"
python3 tool.py --app larkapp
python3 tool.py D:/larkhome/a.csv
open D:/larkhome/report.pdf
open D:/larkhome
log "larkapp is up"
tar czf a.tgz D:/larkhome
curl https://example.com/larkapp
awk '/larkapp/ { print $1; }' log.txt
find . -name larkapp
find . -name larkapp -exec cat {} \;
read -p "larkapp? " x""",
    ".py": r"""# os.system('start larkapp')⏎print(1)
print("starting larkapp")
"\"\"\"start larkapp\"\"\""
import subprocess⏎print("larkapp")⏎subprocess.run(["git", "status"])
import subprocess⏎log = open("D:/larkhome/log.txt").read()⏎subprocess.run(["git", "status"])
import subprocess⏎subprocess.run(["git", "commit", "-m", "start larkapp"])
import subprocess⏎subprocess.run(["grep", "larkapp", "log.txt"])
import subprocess⏎subprocess.run(["echo", "larkapp"])
import subprocess⏎subprocess.run("echo larkapp", shell=True)
import subprocess⏎NAME = "larkapp"⏎print(NAME)⏎subprocess.run(["ls"])
import subprocess⏎if "larkapp" in subprocess.check_output(["tasklist"], text=True):⏎    print("it runs")
import subprocess⏎subprocess.run(["python", "tool.py", "--name", "larkapp"])
import subprocess⏎subprocess.run(["notepad", "D:/larkhome/log.txt"])
import subprocess⏎for a in ["one", "larkapp"]:⏎    print(a)⏎subprocess.run(["ls"])
import re⏎re.compile("larkapp")
import os⏎os.path.exists("larkapp")⏎os.system("ls")
import subprocess⏎subprocess.run(["ls"], cwd="D:/larkhome")""",
    ".js": r"""// exec("start larkapp")⏎console.log(1);
/* exec("larkapp") */
console.log("larkapp");
const { exec } = require("child_process");⏎console.log("larkapp");⏎exec("git status");
/larkapp/.exec(text);
const m = re.exec("larkapp");""",
    ".vbs": """' s.Run "larkapp"⏎MsgBox "larkapp" """,
    ".ahk": """; Run, larkapp⏎MsgBox, larkapp""",
    ".rb": """# system("larkapp")⏎puts "larkapp" """,
    ".applescript": """-- tell application "LarkApp" to activate⏎display dialog "larkapp" """,
}


def rows(table: dict[str, str]) -> list[tuple[str, str]]:
    return [(kind, line.replace("⏎", "\n")) for kind, lines in table.items() for line in lines.split("\n")]


@pytest.mark.parametrize("kind, text", rows(STARTS))
def test_a_script_that_starts_it_by_name(kind, text):
    assert r.is_listed(startnames.names(text, kind), LISTED), startnames.names(text, kind)


@pytest.mark.parametrize("kind, text", rows(ONLY_NAMES))
def test_a_word_in_a_script_is_no_start(kind, text):
    assert not r.is_listed(startnames.names(text, kind), LISTED), startnames.names(text, kind)


def test_a_command_asks_about_what_its_script_starts(tmp_path: Path):
    def risk(line: str) -> str:
        return r.command(line, str(tmp_path), listed=("larkapp",))

    for name, text in {
            "go.bat": "start larkapp", "go.sh": "open -a LarkApp\n", "go.ps1": "Start-Process larkapp", "go.py": "import os\nos.system('start larkapp')",
            "over.bat": "call go.bat", "over.py": "import part\npart.go()\n", "part.py": "import os\ndef go():\n    os.startfile('larkapp')\n",
            "say.bat": "rem start larkapp\necho larkapp", "say.sh": "# larkapp\necho 'start larkapp'\n", "say.ps1": "Write-Host 'larkapp'",
            "say.py": "print('start larkapp')\n", "noend": "#!/bin/sh\nlarkapp\n", "wide.ps1": "",
            "package.json": json.dumps({"scripts": {"start": "node x.js", "lark": "npm run deep", "deep": "start larkapp"}}), "x.js": "console.log('larkapp')",
            "Makefile": "APP = larkapp\nall: one\n\techo larkapp\none:\n\techo 1\nlark: deep\ndeep:\n\topen -a $(APP)\n",
            "settings.json": '{"app": "larkapp"}'}.items():
        (tmp_path / name).write_text(text, encoding="utf-8")
    (tmp_path / "wide.ps1").write_bytes("Start-Process larkapp".encode("utf-16"))
    for line in ("go.bat", "cmd /c go.bat", "sh go.sh", "powershell -File go.ps1", ".\\go.ps1", "python go.py", "over.bat", "python over.py", "sh noend",
                 "powershell -File wide.ps1", "npm run lark", "make lark"):
        assert risk(line) == "listed", line
        assert r.command(line, str(tmp_path)) != "listed"
    for line in ("say.bat", "sh say.sh", "powershell -File say.ps1", "python say.py", "npm start", "make", "make one"):
        assert risk(line) == "", line
    assert r.program("import subprocess\nsubprocess.run(['cmd', '/c', 'go.bat'])\n", str(tmp_path), listed=("larkapp",)) == "listed"


def test_everyday_commands_and_scripts_name_only_programs():
    """Every ordinary command of the fixtures as a script: what stands in quotes, comments and messages isn't named."""
    lines = (Path(__file__).parent / "fixtures" / "commands" / "everyday.txt").read_text(encoding="utf-8").splitlines()
    for line in lines:
        text = line.replace("⏎", "\n").replace("⇥", "\t")
        for kind in (".sh", ".ps1", ".bat", ""):
            assert not r.is_listed(startnames.names(f"echo larkapp\n{text}\n", kind), ("larkapp",)), (kind, line)


@pytest.mark.parametrize("kind", [".sh", ".ps1", ".bat", ".py", ".js", ".vbs", ".ahk", ".applescript", ".rb"])
def test_long_scripts_are_read_quickly(kind):
    for piece in ("larkapp ", "a=(", "for x in ", "case x in ", "'", '"', "`", "$(", "\\", "# ", "/*", "\n", "$a", "a(", "%a%", "x = 'larkapp'\n", "({[", "tell app ", "^"):
        for text in (piece * (200_000 // len(piece)), (piece + "\n") * (100_000 // (len(piece) + 1))):
            began = time.monotonic()
            with contextlib.suppress(TimeoutError):  # (then Oracle asks)
                startnames.names(text, kind)
            assert time.monotonic() - began < 6, (kind, piece)


def test_a_script_that_takes_too_long_to_read_asks(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    (tmp_path / "say.sh").write_text("# larkapp\necho hi\n", encoding="utf-8")
    monkeypatch.setattr(startnames, "SECONDS", -1.0)
    assert r.command("sh say.sh", str(tmp_path), listed=("larkapp",)) == "hidden"
    assert r.command("sh say.sh", str(tmp_path), listed=("other",)) == ""
