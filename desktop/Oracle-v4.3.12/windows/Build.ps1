[CmdletBinding()]
param([switch]$SkipTests,[switch]$Offline,[switch]$TestGemma)
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$env:DOTNET_CLI_HOME = "$PSScriptRoot\.build"
$env:DOTNET_NOLOGO = '1'
$env:DOTNET_CLI_USE_MSBUILD_SERVER = '0'
$env:UseSharedCompilation = 'false'
$env:DOTNET_CLI_TELEMETRY_OPTOUT = '1'
$env:DOTNET_GENERATE_ASPNET_CERTIFICATE = 'false'
$env:DOTNET_ADD_GLOBAL_TOOLS_TO_PATH = '0'
$env:DOTNET_SKIP_FIRST_TIME_EXPERIENCE = '1'
$env:DOTNET_CLI_WORKLOAD_UPDATE_NOTIFY_DISABLE = '1'
$env:NUGET_PACKAGES = "$PSScriptRoot\.build\packages"
$env:TEMP = "$PSScriptRoot\.build\tmp"
$env:TMP = $env:TEMP
New-Item -ItemType Directory -Path $env:TEMP -Force | Out-Null
function Invoke-BuildStep {
    & dotnet @args
    if ($LASTEXITCODE) { throw "dotnet returned exit code $LASTEXITCODE" }
}
& "$PSScriptRoot\Check-Architecture.ps1"
Invoke-BuildStep restore Oracle.Windows.csproj --locked-mode --configfile NuGet.Config
if (!$SkipTests) {
    Invoke-BuildStep restore tests/CoreTests.csproj --configfile NuGet.Config
    Invoke-BuildStep run --project tests/CoreTests.csproj --configuration Release --no-restore
    Invoke-BuildStep restore tests/Layout/Layout.csproj --configfile NuGet.Config
    [void][IO.Directory]::CreateDirectory("$PSScriptRoot\.build\qa")
    Invoke-BuildStep run --project tests/Layout/Layout.csproj --configuration Release --no-restore -- "$PSScriptRoot\.build\qa"
    if($TestGemma){
        Invoke-BuildStep run --project tests/Layout/Layout.csproj --configuration Release --no-build -- --live-gemma
    }
}
$target = 'dist\Oracle-Windows-v4.3.12'
Invoke-BuildStep publish Oracle.Windows.csproj --configuration Release --no-restore --output $target
& "$PSScriptRoot\Check-Architecture.ps1" -OutputFolder $target
Copy-Item -LiteralPath README.md -Destination $target
if (!$SkipTests) {
    $check = Start-Process -FilePath "$PSScriptRoot\$target\Oracle-Windows-v4.3.12.exe" -ArgumentList '--check' -PassThru -WindowStyle Hidden
    if (!$check.WaitForExit(30000)) { throw 'Oracle installation check did not finish in 30 seconds.' }
    if ($check.ExitCode -ne 0) { throw "Oracle installation check failed with exit code $($check.ExitCode)" }
    Write-Output 'Published executable passed the offline launch check without activating a desktop window.'
}
Write-Output "Launch $target\Oracle-Windows-v4.3.12.exe"
