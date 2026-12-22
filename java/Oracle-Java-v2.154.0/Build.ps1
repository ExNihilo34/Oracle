[CmdletBinding()]
param(
    [string] $Jdk = $env:JAVA_HOME,
    [string] $Runtime,
    [ValidateRange(1,4)] [int] $Jobs = 3,
    [switch] $Test,
    [switch] $LiveTest
)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
if (!$Runtime) { $Runtime = Join-Path $PSScriptRoot '..\java-tools\jre1.8.0_321' }
Push-Location -LiteralPath $PSScriptRoot
try {
    if (!$Jdk) {
        $command = Get-Command javac.exe -ErrorAction SilentlyContinue
        if ($command) { $Jdk = Split-Path -Parent (Split-Path -Parent $command.Source) }
        else { throw 'No JDK on PATH. Set JAVA_HOME or supply -Jdk with your JDK folder.' }
    }
    $compiler = Join-Path $Jdk 'bin\javac.exe'
    $packer = Join-Path $Jdk 'bin\jar.exe'
    if (!(Test-Path -LiteralPath $compiler)) { throw 'Specify a JDK with -Jdk. A runtime alone cannot compile the project.' }
    $dependencies = @{
        'lib\gson-2.11.0.jar' = '57928D6E5A6EDEB2ABD3770A8F95BA44DCE45F3B23B7A9DC2B309C581552A78B'
        'lib\pdfbox-app-2.0.35.jar' = '06037B10784665590EE472D6FC15E04E537D3A1762B93BBBFF88A6D3E1364127'
    }
    foreach ($dependency in $dependencies.GetEnumerator()) {
        if (!(Test-Path -LiteralPath $dependency.Key -PathType Leaf)) { throw 'Run Restore-Libraries.ps1 to fetch the two required libraries.' }
        if ((Get-FileHash -LiteralPath $dependency.Key).Hash -ne $dependency.Value) { throw "Unexpected dependency file: $($dependency.Key)" }
    }
    $jar = 'Oracle-Java-v2.154.0.jar'
    $out = Join-Path ([IO.Path]::GetTempPath()) ('oracle-compile-' + [Guid]::NewGuid().ToString('N'))
    $classes = Join-Path $out 'classes'
    $testClasses = Join-Path $out 'tests'
    New-Item -ItemType Directory -Path $classes,$testClasses | Out-Null
    $target = @('--release','8','-Xlint:-options')
    if ((Get-Content -LiteralPath (Join-Path $Jdk 'release') | Select-String '^JAVA_VERSION="1\.8\.')) {
        $target = @('-source','1.8','-target','1.8')
    }
    $sources = @(Get-ChildItem -Path 'src\oracle\*.java' -File | ForEach-Object { $_.FullName })
    & $compiler @target -encoding UTF-8 -cp 'lib/*' -d $classes @sources
    if ($LASTEXITCODE -ne 0) { throw 'Oracle compilation failed.' }
    $class = [IO.File]::ReadAllBytes((Join-Path $classes 'oracle\Oracle.class'))
    if ($class[6] -ne 0 -or $class[7] -ne 52) { throw 'Expected Java 8 bytecode.' }
    & $packer cfm $jar MANIFEST.MF -C $classes . web
    if ($LASTEXITCODE -ne 0) { throw 'Could not create executable JAR.' }
    Write-Output "Built $jar for Java 8."
    if ($Test -or $LiveTest) {
        $java = Join-Path $Runtime 'bin\java.exe'
        & $java -jar $jar --check-runtime
        if ($LASTEXITCODE -ne 0) { throw 'Testing requires Oracle Java 8u321 x64.' }
        $tests = @(Get-ChildItem -Path 'tests\*Test.java' -File | Sort-Object Name)
        $testFiles = @($tests | ForEach-Object { $_.FullName }) + @("$PSScriptRoot\tests\TestRunner.java")
        & $compiler @target -encoding UTF-8 -cp "$jar;lib/*" -d $testClasses @testFiles
        if ($LASTEXITCODE -ne 0) { throw 'Test compilation failed.' }
        $suiteNames = @($tests | ForEach-Object { $_.BaseName })
        & $java "-Djava.io.tmpdir=$out" '-Dfile.encoding=UTF-8' -cp "$testClasses;$jar;lib/*" oracle.TestRunner $Jobs @suiteNames
        if ($LASTEXITCODE -ne 0) { throw 'An offline test did not pass. See output above.' }
        Write-Output "Passed $($tests.Count) test suites."
        if ($LiveTest) {
            Write-Output 'Testing automatic model selection and loading with temporary data.'
            & $java '-Xmx1024m' '-Dfile.encoding=UTF-8' -cp "$testClasses;$jar;lib/*" oracle.EngineTest --live-defaults
            if ($LASTEXITCODE -ne 0) { throw 'Live model test failed.' }
        }
    }
} finally {
    Pop-Location
    if ((Get-Variable -Name out -ErrorAction SilentlyContinue) -and $out -and (Test-Path -LiteralPath $out)) {
        $tmpRoot = [IO.Path]::GetFullPath([IO.Path]::GetTempPath()).TrimEnd('\')
        $actual = (Resolve-Path -LiteralPath $out).Path
        if ((Split-Path -Parent $actual) -eq $tmpRoot -and (Split-Path -Leaf $actual) -match '^oracle-compile-[a-f0-9]{32}$') {
            Remove-Item -LiteralPath $actual -Recurse -Force
        }
    }
}
