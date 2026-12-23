[CmdletBinding()]
param([string]$OutputFolder)
$ErrorActionPreference = 'Stop'
$blocked = '(?i)WebView|WebBrowser|CefSharp|CefGlue|Chromium|electron[.]exe|Microsoft[.]Mshtml|SHDocVw|PresentationHost|Awesomium|DotNetBrowser|Xilium|Trident[.]dll|msedgewebview'
function Get-ApplicationFiles([string]$folder) {
    foreach ($item in Get-ChildItem -LiteralPath $folder -Force) {
        if ($item.Attributes.HasFlag([IO.FileAttributes]::ReparsePoint)) { throw "Unexpected linked source: $($item.Name)" }
        if ($item.PSIsContainer) {
            if ($item.Name -notin '.build','.git','obj','bin','dist','tests','.vs') { Get-ApplicationFiles $item.FullName }
        } elseif ($item.Name -notlike '*_wpftmp.csproj') { $item }
    }
}
$files = Get-ApplicationFiles $PSScriptRoot |
    Where-Object { $_.Extension -in '.cs','.xaml','.csproj','.props','.targets','.html','.js','.htm','.asar' -or $_.Name -eq 'packages.lock.json' }
foreach($file in $files) {
    if ($file.Extension -in '.html','.js','.htm','.asar' -or (Select-String -LiteralPath $file.FullName -Pattern $blocked -Quiet)) {
        throw "Oracle requires a standalone Windows interface. Remove the browser dependency in $($file.Name)."
    }
}
if ($OutputFolder) {
    foreach ($file in Get-ChildItem -LiteralPath $OutputFolder -Recurse -File) {
        if($file.Name -match $blocked -or $file.Extension -in '.html','.js','.htm','.asar') { throw "Unexpected browser component in release: $($file.Name)" }
    }
}
