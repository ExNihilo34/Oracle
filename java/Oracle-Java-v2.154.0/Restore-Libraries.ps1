[CmdletBinding()]
param()
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
# The source-only edition uses the same immutable versions and digests as the Windows package.
$items = @{
    'com/google/code/gson/gson/2.11.0/gson-2.11.0.jar' = '57928D6E5A6EDEB2ABD3770A8F95BA44DCE45F3B23B7A9DC2B309C581552A78B'
    'org/apache/pdfbox/pdfbox-app/2.0.35/pdfbox-app-2.0.35.jar' = '06037B10784665590EE472D6FC15E04E537D3A1762B93BBBFF88A6D3E1364127'
}
$lib=Join-Path $PSScriptRoot 'lib'
if(!(Test-Path -LiteralPath $lib)){New-Item -ItemType Directory -Path $lib | Out-Null}
foreach($item in $items.GetEnumerator()){
    $dest=Join-Path $lib (Split-Path $item.Key -Leaf)
    if(!(Test-Path -LiteralPath $dest)){
        $tmp=Join-Path $lib ([Guid]::NewGuid().ToString('N')+'.part')
        try {
            Invoke-WebRequest -UseBasicParsing -Uri ('https://repo.maven.apache.org/maven2/'+$item.Key) -OutFile $tmp -MaximumRedirection 0 -TimeoutSec 120
            if((Get-FileHash -LiteralPath $tmp).Hash -ne $item.Value){throw 'Dependency integrity check failed.'}
            [IO.File]::Move($tmp,$dest)
        } finally {
            if(Test-Path -LiteralPath $tmp){Remove-Item -LiteralPath $tmp}
        }
    }
    if((Get-FileHash -LiteralPath $dest).Hash -ne $item.Value){throw "Unexpected file $dest. Move it aside and try again."}
    Write-Output ('Verified '+(Split-Path $dest -Leaf))
}
