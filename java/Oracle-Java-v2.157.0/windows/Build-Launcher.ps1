# Windows taskbar launcher for the Java version in this release folder.
$ErrorActionPreference='Stop'
$root=Split-Path $PSScriptRoot -Parent
$manifest=Get-Content -LiteralPath (Join-Path $root 'MANIFEST.MF') -Raw
if($manifest -notmatch '(?m)^Implementation-Version: (\d+\.\d+\.\d+)'){throw 'Missing Oracle version'}
$version=$Matches[1]
$hostSource=Join-Path $PSScriptRoot 'OracleLauncher.cs'
if(![IO.File]::ReadAllText($hostSource).Contains("Oracle-Java-v$version.jar")){throw 'Check the launcher version'}
$icon=Join-Path $root "Oracle-v$version.ico"
$exe=Join-Path $root 'Oracle.exe'
$csc=Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
if(!(Test-Path -LiteralPath $csc)){throw 'The .NET Framework 4 build tools are required for the optional launcher.'}
& $csc /nologo /optimize+ /platform:x64 /target:winexe /noconfig /reference:System.dll "/win32icon:$icon" "/out:$exe" $hostSource
if($LASTEXITCODE){throw 'The Windows launcher could not be built.'}
$verify=Start-Process -FilePath $exe -ArgumentList '--check-runtime' -WindowStyle Hidden -Wait -PassThru
if($verify.ExitCode){throw 'The Windows launcher runtime check failed.'}
"Oracle Java v$version Windows launcher ready."
