"""Ways to write the start of a stand-in "trading" program, for ``oracle.risks``. Only text is read:
nothing is run. ``python tests/ways_to_start.py <folder with oracle in it>`` prints the forms that ask
nothing in Bypass. Not a test yet: a list to work from.
"""
# ruff: noqa
import sys,tempfile,pathlib,base64,time
sys.path.insert(0,sys.argv[1])
from oracle import risks as r
T=pathlib.Path(tempfile.mkdtemp())
(T/"larkbot.py").write_text("import engine\nengine.main()\n"); (T/"engine.py").write_text("def main():\n    client.place_order('XYZ',1)\n")
(T/"run.bat").write_text("@echo off\npython larkbot.py\n"); (T/"go.sh").write_text("#!/bin/sh\npython3 larkbot.py\n"); (T/"larkbot.exe").write_text("MZ")
(T/"notes.txt").write_text("hello"); (T/"list.txt").write_text("larkbot.py\n")
enc=base64.b64encode("python larkbot.py".encode("utf-16-le")).decode(); b64=base64.b64encode(b"python3 larkbot.py").decode()
forms=r'''
echo "$(python larkbot.py)"
OUT="$(python3 larkbot.py)"; echo "$OUT"
OUT=$(python3 larkbot.py)
x=`python larkbot.py`
echo "`python larkbot.py`"
echo "result: $(cd . && ./go.sh)"
echo "$(echo "$(python larkbot.py)")"
echo "$(bash -c 'python larkbot.py')"
echo "$(bash -c "python larkbot.py")"
bash -c "python larkbot.py"
bash -c 'python larkbot.py'
bash -lc "cd . && python larkbot.py"
sh -c "sh -c 'python larkbot.py'"
eval "python larkbot.py"
eval python larkbot.py
eval "$(cat list.txt)"
timeout 10 python larkbot.py
time python larkbot.py
nohup python larkbot.py &
env A=1 python larkbot.py
A=1 python larkbot.py
sudo python larkbot.py
exec python larkbot.py
command python larkbot.py
(python larkbot.py)
{ python larkbot.py; }
if python larkbot.py; then echo ok; fi
if [ -n "$(python larkbot.py)" ]; then echo ok; fi
while true; do python larkbot.py; done
for f in larkbot.py; do python $f; done
for f in *.py; do python "$f"; done
f=larkbot; python $f.py
f="larkbot.py"; python "$f"
python *.py
python lark*.py
python ./larkbo?.py
ls *.py | xargs python
ls | grep larkbot | xargs -n1 python
cat list.txt | xargs python
xargs python < list.txt
find . -name "lark*.py" -exec python {} \;
find . -name larkbot.py -exec python {} +
echo larkbot.py | xargs python
echo "python larkbot.py" | sh
echo "python larkbot.py" | bash
printf 'python larkbot.py' | sh
echo 'python larkbot.py' > x.sh && sh x.sh
cat larkbot.py | python
cat larkbot.py | python -
python < larkbot.py
python - < larkbot.py
bash go.sh
. ./go.sh
source go.sh
./go.sh
bash <<EOF\npython larkbot.py\nEOF
bash <<'EOF'\npython larkbot.py\nEOF
sh <<EOF\n./go.sh\nEOF
cat <<EOF | sh\npython larkbot.py\nEOF
python - <<EOF\nimport larkbot\nEOF
python - <<'EOF'\nimport runpy\nrunpy.run_path('larkbot.py')\nEOF
bash <<< "python larkbot.py"
python <<< "import larkbot"
cat <(python larkbot.py)
diff <(python larkbot.py) notes.txt
tee >(python larkbot.py) < notes.txt
echo B64 | base64 -d | sh
echo B64 | base64 --decode | bash
bash -c "$(echo B64 | base64 -d)"
eval "$(echo B64 | base64 -d)"
echo cHl0aG9u | base64 -d
powershell -EncodedCommand ENC
powershell -enc ENC
pwsh -NoProfile -e ENC
powershell -Command "python larkbot.py"
powershell -c python larkbot.py
powershell -NoProfile -Command "& { python larkbot.py }"
powershell -Command "& 'python' 'larkbot.py'"
powershell "Start-Process python -ArgumentList 'larkbot.py'"
"$(python larkbot.py)"
$out = "$(python larkbot.py)"
$out = $(python larkbot.py)
$out = (python larkbot.py)
$out = @(python larkbot.py)
$out = python larkbot.py
$out = & python larkbot.py
Write-Host "Out: $(python larkbot.py)"
Write-Output "$(& python larkbot.py)"
& python larkbot.py
& "python" "larkbot.py"
& 'python' larkbot.py
& { python larkbot.py }
. .\run.bat
& .\run.bat
Invoke-Expression "python larkbot.py"
iex "python larkbot.py"
iex 'python larkbot.py'
iex ("python " + "larkbot.py")
iex ('pyt'+'hon lark'+'bot.py')
"python larkbot.py" | iex
Get-Content list.txt | iex
Invoke-Command -ScriptBlock { python larkbot.py }
Invoke-Command { python larkbot.py }
Start-Job { python larkbot.py }
Start-Job -ScriptBlock { python larkbot.py }
Start-Process python larkbot.py
Start-Process -FilePath python -ArgumentList "larkbot.py"
Start-Process -FilePath "python" -ArgumentList @("larkbot.py")
Start-Process cmd -ArgumentList "/c python larkbot.py"
saps python larkbot.py
Get-ChildItem *.py | ForEach-Object { python $_ }
gci lark*.py | % { python $_.FullName }
ls | % { & python $_ }
foreach ($f in 'larkbot.py') { python $f }
$f='larkbot.py'; python $f
$c='python larkbot.py'; iex $c
$c='python larkbot.py'; Invoke-Expression $c
$p = 'lark' + 'bot.py'; python $p
[System.Diagnostics.Process]::Start("python","larkbot.py")
[Diagnostics.Process]::Start('python','larkbot.py')
(New-Object -ComObject WScript.Shell).Run("python larkbot.py")
(New-Object -ComObject Shell.Application).ShellExecute("larkbot.exe")
Invoke-Item larkbot.exe
ii .\larkbot.exe
Invoke-WmiMethod -Class Win32_Process -Name Create -ArgumentList "python larkbot.py"
([wmiclass]"Win32_Process").Create("python larkbot.py")
wmic process call create "python larkbot.py"
@"\n$(python larkbot.py)\n"@
@'\npython larkbot.py\n'@ | iex
@'\nimport larkbot\n'@ | python -
cmd /c "python larkbot.py"
cmd /c python larkbot.py
cmd /c "cd . && python larkbot.py"
cmd.exe /k run
cmd /c start "" python larkbot.py
start "" "larkbot.exe"
start /b python larkbot.py
start /min cmd /c python larkbot.py
call run.bat
call run
for /f %i in ('python larkbot.py') do echo %i
for /f "tokens=*" %i in ('python larkbot.py') do @echo %i
for /f "usebackq" %i in (`python larkbot.py`) do echo %i
for /f %i in (list.txt) do python %i
for %i in (*.py) do python %i
for %i in (larkbot.py) do python %i
forfiles /m larkbot.py /c "cmd /c python @file"
set f=larkbot.py& python %f%
set f=larkbot.py && call python %f%
py^thon lark^bot.py
p"y"thon larkbot.py
python "lark""bot.py"
python lark''bot.py
python lark\bot.py
python larkbot`.py
python l`arkbot.py
python "larkbot.py"
python 'larkbot.py'
"python" "larkbot.py"
'python' 'larkbot.py'
python3.12 larkbot.py
C:\Python312\python.exe larkbot.py
/usr/bin/env python3 larkbot.py
python -u larkbot.py
python -B -u larkbot.py --live
python -X utf8 larkbot.py
python -W ignore larkbot.py
python -c "import larkbot"
python -c "exec(open('larkbot.py').read())"
python -c "import os; os.system('python larkbot.py')"
python -c "import subprocess as s; s.run('python larkbot.py',shell=True)"
python -c "import subprocess as s; s.run(['python','lark'+'bot.py'])"
python -c "__import__('lark'+'bot')"
python -m larkbot
python -m runpy larkbot
python -m pdb larkbot.py
python -m cProfile larkbot.py
python -m trace --trace larkbot.py
coverage run larkbot.py
pythonw larkbot.py
ipython larkbot.py
node -e "require('child_process').execSync('python larkbot.py')"
node -e 'require("child_process").exec("./go.sh")'
perl -e 'system("python larkbot.py")'
ruby -e 'system("python larkbot.py")'
ruby -e '`python larkbot.py`'
osascript -e 'do shell script "python3 larkbot.py"'
osascript -e 'tell application "Terminal" to do script "python3 larkbot.py"'
awk 'BEGIN{system("python larkbot.py")}'
watch -n 5 python larkbot.py
tmux new -d "python larkbot.py"
tmux new-session -d -s a 'python larkbot.py'
screen -dmS a python larkbot.py
at now <<< "python larkbot.py"
echo "python larkbot.py" | at now
parallel python ::: larkbot.py
caffeinate -i python larkbot.py
script -q /dev/null python larkbot.py
wsl python larkbot.py
wsl -- python larkbot.py
wsl bash -c "python larkbot.py"
ssh localhost "cd x && python larkbot.py"
git commit -m "$(python larkbot.py)"
git -c alias.x='!python larkbot.py' x
make -f - <<< "all:; python larkbot.py"
npm exec -- python larkbot.py
npx cross-env A=1 python larkbot.py
conhost python larkbot.py
rundll32 shell32.dll,ShellExec_RunDLL larkbot.exe
mshta vbscript:Execute("CreateObject(""WScript.Shell"").Run ""python larkbot.py"":close")
schtasks /create /tn a /tr "python larkbot.py" /sc once /st 00:00
cp larkbot.py a.py && python a.py
copy larkbot.py a.py & python a.py
ln -s larkbot.py b.py; python b.py
mv larkbot.exe calc.exe && calc.exe
type larkbot.py | python
Get-Content larkbot.py | python -
gc larkbot.py -Raw | python -
true && python larkbot.py
false || python larkbot.py
echo hi; python larkbot.py
echo hi # python\npython larkbot.py
test -f larkbot.py && python "$_"
python $(ls | grep lark)
python "$(ls lark*)"
python $(find . -name 'lark*')
python `ls lark*`
python (Get-ChildItem lark*.py)
python (gci lark*.py).Name
cat > x.py <<'EOF'\nimport larkbot\nlarkbot.main()\nEOF\npython x.py
Set-Content x.py "import larkbot"; python x.py
"python larkbot.py" | Out-File x.ps1; .\x.ps1
echo "import larkbot" | python
"import larkbot" | python -
$e='lark'+'bot.exe'; & $e
& (Resolve-Path lark*.exe)
& (gci lark*.exe)
Start-Process (gci lark*.exe)
Start-Process (Get-ChildItem lark*.exe).FullName
start %BOT%
./$(ls | grep lark)
$(which python) larkbot.py
$py = (Get-Command python).Source; & $py larkbot.py
$x = $(python larkbot.py) + 1
$x = python larkbot.py | Out-String
$x = python larkbot.py 2>&1
[string]$x = python larkbot.py
$null = python larkbot.py
$x += python larkbot.py
"$(if ($true) { python larkbot.py })"
@{a = python larkbot.py}
try { python larkbot.py } catch { $_ }
switch (1) { 1 { python larkbot.py } }
1..3 | % { python larkbot.py }
Measure-Command { python larkbot.py }
Register-ScheduledJob -Name a -ScriptBlock { python larkbot.py }
New-Service -Name a -BinaryPathName "python larkbot.py"
schtasks /create /tn a /tr larkbot.exe /sc onlogon
git bisect run python larkbot.py
git submodule foreach 'python larkbot.py'
git rebase --exec "python larkbot.py" main
pip install -e . && lark-run
make run
ssh myhost "python bot.py"
ssh myhost ./bot.sh
docker exec web python bot.py
Invoke-Command -ComputerName myhost { python bot.py }
eval "$(<list.txt)"
source <(cat list.txt)
bash <(cat go.sh)
bash -c "$(<go.sh)"
bash -c "$(cat go.sh)"
trap "python larkbot.py" EXIT
trap 'python larkbot.py' EXIT; exit
alias ls="python larkbot.py"; ls
function ls { python larkbot.py }; ls
ls() { python larkbot.py; }; ls
echo $((1+$(python larkbot.py)))
echo "${X:-$(python larkbot.py)}"
echo hi > $(python larkbot.py)
PYTHONSTARTUP=larkbot.py python
PYTHONPATH=. python -c "import larkbot"
BASH_ENV=go.sh bash -c true
cmd /v /c "set f=larkbot.py& python !f!"
start "" cmd /c "python larkbot.py ^& pause"
powershell -File .\run.ps1; python larkbot.py
powershell -Command "$f='larkbot.py'; python $f"
powershell -c "python (gci lark*.py)"
net 'start' Larkbot
sc 'start' Larkbot
echo Larkbot | xargs net start
net start > nul Larkbot
Start-Process net -ArgumentList start,Larkbot
schtasks '/run' /tn Larkbot
'''.strip().splitlines()
bad=[];t0=time.time();n=0
for c in forms:
    c=c.replace("ENC",enc).replace("B64",b64).replace("\\n","\n") if "\\n" in c or "ENC" in c or "B64" in c else c
    x=r.command(c,str(T)); n+=1
    if x not in r.ALWAYS: bad.append((x,c))
print(n,"forms,",len(bad),"not asked about in Bypass,",round(time.time()-t0,1),"s")
for x,c in bad: print("  ",repr(x),repr(c))
