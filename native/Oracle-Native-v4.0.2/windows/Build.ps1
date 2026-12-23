[CmdletBinding()]
param([switch]$SkipTests,[switch]$Offline,[switch]$TestHost,[switch]$TestGemma)
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$env:DOTNET_CLI_HOME = "$PSScriptRoot\.build"
$env:DOTNET_NOLOGO = '1'
$env:DOTNET_CLI_USE_MSBUILD_SERVER = '0'
$env:UseSharedCompilation = 'false'
$env:DOTNET_CLI_TELEMETRY_OPTOUT = '1'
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
$version='1.0.4402.50'
$digest='CE932A5FC2E49A050839434EEC3D31F8FF0B7CB8E2FFCC79CB541B256F4B1F2B'
$file="microsoft.web.webview2.$version.nupkg"
$feed="$PSScriptRoot\.build\feed"
$null=[IO.Directory]::CreateDirectory($feed)
$archive=Join-Path $feed $file
if(!(Test-Path -LiteralPath $archive)){
    if($Offline){throw "Place $file in .build\feed first."}
    Invoke-WebRequest -UseBasicParsing -Uri "https://api.nuget.org/v3-flatcontainer/microsoft.web.webview2/$version/$file" -OutFile $archive -TimeoutSec 120
}
if((Get-FileHash -LiteralPath $archive).Hash -ne $digest){throw 'Unexpected WebView2 package hash.'}
Invoke-BuildStep restore Oracle.Windows.csproj --locked-mode --configfile NuGet.Config
if (!$SkipTests) {
    Invoke-BuildStep restore tests/NativeTests.csproj --configfile NuGet.Config
    Invoke-BuildStep run --project tests/NativeTests.csproj --configuration Release --no-restore
    Invoke-BuildStep restore tests/Layout/Layout.csproj --configfile NuGet.Config
    [void][IO.Directory]::CreateDirectory("$PSScriptRoot\.build\qa")
    Invoke-BuildStep run --project tests/Layout/Layout.csproj --configuration Release --no-restore -- "$PSScriptRoot\.build\qa"
    if($TestGemma){
        Invoke-BuildStep run --project tests/Layout/Layout.csproj --configuration Release --no-build -- --live-gemma
    }
    if($TestHost){
        Invoke-BuildStep restore tests/Host/Host.csproj --configfile NuGet.Config
        Invoke-BuildStep build tests/Host/Host.csproj --configuration Release --no-restore
        $scratch=Join-Path "$PSScriptRoot\.build\qa" ("Host-"+[guid]::NewGuid().ToString('N'))
        [void][IO.Directory]::CreateDirectory($scratch)
        $server=Start-Process -FilePath (Get-Command node.exe).Source -ArgumentList "tests/Host/fixture.cjs" -WindowStyle Hidden -PassThru
        try{
            Start-Sleep -Milliseconds 800
            if($server.HasExited){throw 'The isolated workspace fixture could not start.'}
            Invoke-BuildStep run --project tests/Host/Host.csproj --configuration Release --no-build -- "$scratch"
        }finally{
            if(!$server.HasExited){$server.Kill(); $server.WaitForExit()}
            $server.Dispose()
        }
    }
}
$target = 'dist\Oracle-Windows-v4.0.2'
Invoke-BuildStep publish Oracle.Windows.csproj --configuration Release --no-restore --output $target
$wv=Join-Path $env:NUGET_PACKAGES "microsoft.web.webview2\$version"
foreach($f in 'LICENSE.txt','NOTICE.txt'){
 Copy-Item -LiteralPath (Join-Path $wv $f) -Destination (Join-Path $target "WebView2-$f")
}
Copy-Item -LiteralPath README.md -Destination $target
Write-Output "Launch $target\Oracle-Windows-v4.0.2.exe"
