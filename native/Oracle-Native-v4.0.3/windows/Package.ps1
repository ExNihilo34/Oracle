#requires -Version 7.2
[CmdletBinding()]
param([string]$OutputRoot)
$ErrorActionPreference='Stop'
Set-StrictMode -Version Latest

$native='Oracle-Native-v4.0.3'
$program='Oracle-Windows-v4.0.3'
$source=[IO.Path]::GetDirectoryName($PSScriptRoot)
$sourceParent=[IO.Path]::GetDirectoryName($source)
if([IO.Path]::GetFileName($source) -cne $native -or [IO.Path]::GetFileName($PSScriptRoot) -cne 'windows'){
    throw 'Run Package.ps1 from the windows directory of Oracle-Native-v4.0.3.'
}
if(!$OutputRoot){$OutputRoot=$sourceParent}
if(![IO.Path]::IsPathFullyQualified($OutputRoot)){throw 'Supply an absolute path for -OutputRoot.'}
$root=[IO.Path]::TrimEndingDirectorySeparator([IO.Path]::GetFullPath($OutputRoot))
if($root -eq $source -or $root.StartsWith("$source\",[StringComparison]::OrdinalIgnoreCase)){
    throw 'Choose an output folder outside the source tree.'
}
$published=Join-Path $PSScriptRoot "dist\$program"
$release=Join-Path $root "releases\$native"
$backup=Join-Path $root "backups\$native"
$installed=Join-Path $root $program
$app="$program-x64.zip"

function Assert-PlainDirectory([string]$Path){
    $item=Get-Item -LiteralPath $Path -Force
    if(!$item.PSIsContainer -or $item.Attributes.HasFlag([IO.FileAttributes]::ReparsePoint)){
        throw "Expected a regular directory at $Path."
    }
}

function Assert-NewTargets {
    foreach($folder in $root,(Join-Path $root 'releases'),(Join-Path $root 'backups')){
        if(Test-Path -LiteralPath $folder){Assert-PlainDirectory $folder}
    }
    foreach($path in $release,$backup,$installed){
        if(Test-Path -LiteralPath $path){throw "Preserving existing $path. Choose a new version or output folder."}
    }
}

# Enumerate only these directories. Never descend through .build (including its
# publication checkout), bin, obj, dist, profiles or caches in search of sources.
function Get-ReleaseSources {
    $folders=[ordered]@{
        '.'='^(?:[^\\]+\.md|\.gitignore)$'
        'examples'='^[^\\]+\.png$'
        'windows'='^(?:[^\\]+\.(?:cs|xaml|md)|Oracle\.Windows\.csproj|Build\.ps1|Package\.ps1|NuGet\.Config|packages\.lock\.json)$'
        'windows\assets'='^Oracle\.(?:ico|png)$'
        'windows\assets\fonts'='^(?:[^\\]+\.ttf|OFL-[a-z]+\.txt)$'
        'windows\src'='^[^\\]+\.cs$'
        'windows\tests'='^[^\\]+\.(?:cs|csproj|cjs)$'
        'windows\tests\Layout'='^[^\\]+\.(?:cs|csproj|cjs)$'
        'windows\tests\Host'='^[^\\]+\.(?:cs|csproj|cjs)$'
    }
    $seen=@{}
    foreach($key in $folders.Keys){
        $folder=if($key -eq '.'){$source}else{Join-Path $source $key}
        if($key -eq 'examples' -and !(Test-Path -LiteralPath $folder)){continue}
        Assert-PlainDirectory $folder
        foreach($file in (Get-ChildItem -LiteralPath $folder -File -Force)){
            if($file.Name -notmatch $folders[$key]){continue}
            if($file.Attributes.HasFlag([IO.FileAttributes]::ReparsePoint)){throw "Linked source file in $folder."}
            $seen[[IO.Path]::GetRelativePath($source,$file.FullName)]=$true
            $file
        }
    }
    foreach($name in @(
        'README.md','JAVA-REFERENCE.md','windows\README.md','windows\Build.ps1','windows\Package.ps1',
        'windows\Oracle.Windows.csproj','windows\packages.lock.json','windows\NuGet.Config',
        'windows\App.xaml','windows\App.xaml.cs','windows\MainWindow.xaml','windows\MainWindow.xaml.cs',
        'windows\Workbench.cs','windows\WorkspaceHostChrome.cs','windows\OracleService.cs',
        'windows\src\Workspace.cs','windows\src\Gateway.cs','windows\assets\Oracle.png','windows\assets\Oracle.ico',
        'windows\assets\fonts\ChakraPetch-Regular.ttf','windows\assets\fonts\ChakraPetch-SemiBold.ttf',
        'windows\assets\fonts\ShareTechMono-Regular.ttf','windows\assets\fonts\OFL-chakrapetch.txt',
        'windows\assets\fonts\OFL-sharetechmono.txt','windows\tests\NativeTests.csproj','windows\tests\Program.cs',
        'windows\tests\Layout\Layout.csproj','windows\tests\Layout\Program.cs',
        'windows\tests\Host\Host.csproj','windows\tests\Host\Program.cs','windows\tests\Host\fixture.cjs'
    )){
        if(!$seen.ContainsKey($name)){throw "Missing source file $name."}
    }
}

function Get-ReleaseApplication {
    $expected=@(
        "$program.exe","$program.dll","$program.deps.json","$program.runtimeconfig.json",
        'Microsoft.Web.WebView2.Core.dll','Microsoft.Web.WebView2.WinForms.dll','Microsoft.Web.WebView2.Wpf.dll',
        'WebView2Loader.dll','runtimes\win-x64\native\WebView2Loader.dll','WebView2-LICENSE.txt','WebView2-NOTICE.txt',
        'README.md','assets\fonts\OFL-chakrapetch.txt','assets\fonts\OFL-sharetechmono.txt'
    )
    $dirs=@('.','assets','assets\fonts','runtimes','runtimes\win-x64','runtimes\win-x64\native')
    Assert-PlainDirectory ([IO.Path]::GetDirectoryName($published))
    $seen=@{}
    foreach($key in $dirs){
        $folder=if($key -eq '.'){$published}else{Join-Path $published $key}
        Assert-PlainDirectory $folder
        foreach($file in (Get-ChildItem -LiteralPath $folder -Force)){
            $relative=[IO.Path]::GetRelativePath($published,$file.FullName)
            if($file.Attributes.HasFlag([IO.FileAttributes]::ReparsePoint)){throw "Linked item in $folder."}
            if($file.PSIsContainer){
                if($relative -cnotin $dirs){throw "Unexpected published folder $relative."}
                continue
            }
            if($relative -cnotin $expected -or $file.Length -eq 0){throw "Unexpected or empty published file $relative."}
            $seen[$relative]=$true
            $file
        }
    }
    foreach($name in $expected){
        if(!$seen.ContainsKey($name)){throw "Missing published file $name."}
    }
    $expectedVersion = [regex]::Escape($program.Substring('Oracle-Windows-v'.Length))
    foreach($ext in 'exe','dll'){
        if((Get-Item -LiteralPath "$published\$program.$ext").VersionInfo.ProductVersion -notmatch ('^'+$expectedVersion+'(?:\+[a-z0-9.-]+)?$')){
            throw "Rebuild $program.$ext before packaging."
        }
    }
    if((Get-FileHash -LiteralPath "$published\README.md").Hash -ne (Get-FileHash -LiteralPath "$PSScriptRoot\README.md").Hash){
        throw 'The published README is stale. Run Build.ps1 again.'
    }
}

function Write-ProgramArchive([string]$Path,[string]$BaseDirectory,[string]$Prefix,[object[]]$Files){
    $hashes=@{}
    $zip=[IO.Compression.ZipFile]::Open($Path,'Create')
    try{
        foreach($file in $Files){
            $entry=[IO.Path]::GetRelativePath($BaseDirectory,$file.FullName).Replace('\','/')
            if(!$entry.StartsWith("$Prefix/",[StringComparison]::Ordinal) -or $entry.Split('/') -contains '..' -or
                $hashes.ContainsKey($entry) -or $file.Attributes.HasFlag([IO.FileAttributes]::ReparsePoint)){
                throw "Unexpected archive path $entry."
            }
            $hashes[$entry]=(Get-FileHash -LiteralPath $file.FullName).Hash
            [void][IO.Compression.ZipFileExtensions]::CreateEntryFromFile($zip,$file.FullName,$entry,'Optimal')
        }
    }finally{$zip.Dispose()}
    $zip=[IO.Compression.ZipFile]::OpenRead($Path)
    try{
        if($zip.Entries.Count -ne $hashes.Count){throw 'File count mismatch.'}
        foreach($entry in $zip.Entries){
            $stream=$entry.Open()
            try{$actual=[Convert]::ToHexString([Security.Cryptography.SHA256]::HashData($stream))}finally{$stream.Dispose()}
            if($actual -ne $hashes[$entry.FullName]){throw "Archive verification failed for $($entry.FullName)"}
            $hashes.Remove($entry.FullName)
        }
        if($hashes.Count){throw 'An archive entry was not verified.'}
    }finally{$zip.Dispose()}
    $sum=(Get-FileHash -LiteralPath $Path).Hash.ToLowerInvariant()
    "$sum  $([IO.Path]::GetFileName($Path))" | Set-Content -LiteralPath "$Path.sha256" -Encoding ascii
    Write-Output "Verified $($Files.Count) files in $Path"
}

# Validate inventories before creating output folders. Build and verify all
# three deliverables together in a new directory on the destination volume.
Assert-NewTargets
$sourceFiles=@(Get-ReleaseSources | Sort-Object FullName)
$appFiles=@(Get-ReleaseApplication | Sort-Object FullName)
$stage=Join-Path $root (".$native-"+[guid]::NewGuid().ToString('N'))
$stagedBackup=Join-Path $stage 'backup'
$stagedApp=Join-Path $stage $program
if(Test-Path -LiteralPath $stage){throw 'Unexpected staging directory collision.'}
[void][IO.Directory]::CreateDirectory($stagedBackup)
try{
    Write-ProgramArchive "$stage\$app" ([IO.Path]::GetDirectoryName($published)) $program $appFiles
    Write-ProgramArchive "$stagedBackup\$native-source.zip" $sourceParent $native $sourceFiles
    foreach($name in $app,"$app.sha256"){
        Copy-Item -LiteralPath "$stage\$name" -Destination $stagedBackup
        if((Get-FileHash -LiteralPath "$stage\$name").Hash -ne (Get-FileHash -LiteralPath "$stagedBackup\$name").Hash){
            throw "Program backup mismatch for $name."
        }
    }
    [IO.Compression.ZipFile]::ExtractToDirectory("$stage\$app",$stage,$false)
    foreach($file in $appFiles){
        $relative=[IO.Path]::GetRelativePath($published,$file.FullName)
        if((Get-FileHash -LiteralPath "$stagedApp\$relative").Hash -ne (Get-FileHash -LiteralPath $file.FullName).Hash){
            throw "Extracted file mismatch in $relative."
        }
    }
    # Rename only our checked staging directories. Directory.Move never
    # replaces an existing destination. A prior release remains untouched.
    [void][IO.Directory]::CreateDirectory((Join-Path $root 'releases'))
    [void][IO.Directory]::CreateDirectory((Join-Path $root 'backups'))
    Assert-NewTargets
    foreach($folder in $stage,$stagedBackup,$stagedApp){
        Assert-PlainDirectory $folder
        $resolved=(Resolve-Path -LiteralPath $folder).ProviderPath
        if($resolved -ne [IO.Path]::GetFullPath($folder) -or !$resolved.StartsWith("$stage",[StringComparison]::OrdinalIgnoreCase)){
            throw 'Staging directory changed while packaging.'
        }
    }
    [IO.Directory]::Move($stagedBackup,$backup)
    [IO.Directory]::Move($stagedApp,$installed)
    [IO.Directory]::Move($stage,$release)
}catch{
    Write-Warning "Packaging stopped. Inspect staging at $stage before retrying."
    throw
}
Write-Output "Verified application at $installed"
Write-Output "Windows ZIP and SHA-256 at $release"
Write-Output "Compressed source and application backups at $backup"
