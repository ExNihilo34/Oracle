@echo off
setlocal
cd /d "%~dp0"
set "RUNTIME=%~dp0..\java-tools\jre1.8.0_321"
if not exist "%RUNTIME%\bin\java.exe" set "RUNTIME=%~dp0jre1.8.0_321"
if not exist "%RUNTIME%\bin\java.exe" set "RUNTIME=%ProgramFiles%\Java\jre1.8.0_321"
if not exist "%RUNTIME%\bin\java.exe" (
  echo Oracle Java requires 64-bit Java 8 Update 321. See README.md.
  pause
  exit /b 2
)
if "%~1"=="" if exist "%RUNTIME%\bin\javaw.exe" (
  start "" "%RUNTIME%\bin\javaw.exe" -Xmx1024m -Dfile.encoding=UTF-8 -Dswing.aatext=true -Dawt.useSystemAAFontSettings=on -jar "%~dp0Oracle-Java-v2.156.0.jar" --desktop-launch
  exit /b
)
"%RUNTIME%\bin\java.exe" -Xmx1024m -Dfile.encoding=UTF-8 -Dswing.aatext=true -Dawt.useSystemAAFontSettings=on -jar "%~dp0Oracle-Java-v2.156.0.jar" %*
if errorlevel 1 (
  echo Check README.md for help starting Oracle Java.
  pause
  exit /b 1
)
endlocal
