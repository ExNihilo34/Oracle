[CmdletBinding()]
param([switch]$SkipTests)
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$env:DOTNET_CLI_HOME = "$PSScriptRoot\.build"
$env:DOTNET_NOLOGO = '1'
$env:DOTNET_CLI_USE_MSBUILD_SERVER = '0'
$env:UseSharedCompilation = 'false'
$env:DOTNET_CLI_TELEMETRY_OPTOUT = '1'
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
Invoke-BuildStep restore Oracle.Windows.csproj --configfile NuGet.Config
if (!$SkipTests) {
    Invoke-BuildStep restore tests/NativeTests.csproj --configfile NuGet.Config
    Invoke-BuildStep run --project tests/NativeTests.csproj --configuration Release --no-restore
    Invoke-BuildStep restore tests/Layout/Layout.csproj --configfile NuGet.Config
    Invoke-BuildStep run --project tests/Layout/Layout.csproj --configuration Release --no-restore
}
$target = 'dist\Oracle-Windows-v1.0.0-preview.1'
Invoke-BuildStep publish Oracle.Windows.csproj --configuration Release --no-restore --output $target
Copy-Item -LiteralPath README.md -Destination $target
Write-Output "Launch $target\Oracle-Windows-v1.0.0-preview.1.exe"
