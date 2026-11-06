param([string]$ValheimDir = "", [string]$CompanionsAssemblyPath = "", [switch]$NoRestore)
# Stage A-0 build entrypoint for MartinBridge.
# Fixes a stripped-shell quirk first: NuGet's XPlatMachineWideSetting crashes with
# "Value cannot be null (Parameter 'path1')" when ProgramFiles/ALLUSERSPROFILE & co are empty.
# Then builds the plugin and the automatic checks, and runs them.

$ErrorActionPreference = "Stop"

if (-not $env:ProgramFiles)          { $env:ProgramFiles = "C:\Program Files" }
if (-not ${env:ProgramFiles(x86)})   { ${env:ProgramFiles(x86)} = "C:\Program Files (x86)" }
if (-not $env:CommonProgramFiles)    { $env:CommonProgramFiles = "C:\Program Files\Common Files" }
if (-not ${env:CommonProgramFiles(x86)}) { ${env:CommonProgramFiles(x86)} = "C:\Program Files (x86)\Common Files" }
if (-not $env:ALLUSERSPROFILE)       { $env:ALLUSERSPROFILE = "C:\ProgramData" }

$root = Split-Path -Parent $PSScriptRoot
$pluginProj = Join-Path $PSScriptRoot "MartinBridge.csproj"
$testsProj = Join-Path $root "MartinBridge.Tests\MartinBridge.Tests.csproj"

Write-Host "== build plugin (net472) =="
$buildArgs = @("build", $pluginProj, "-c", "Release", "--nologo")
if ($ValheimDir) { $buildArgs += "-p:ValheimDir=$ValheimDir" }
if ($CompanionsAssemblyPath) { $buildArgs += "-p:CompanionsAssemblyPath=$CompanionsAssemblyPath" }
if ($NoRestore) { $buildArgs += "--no-restore" }
dotnet @buildArgs
if ($LASTEXITCODE -ne 0) { throw "plugin build failed" }

Write-Host "== build + run automatic checks =="
$testArgs = @("run", "--project", $testsProj, "-c", "Release", "--no-launch-profile")
if ($NoRestore) { $testArgs += "--no-restore" }
$testArgs += @("--", $PSScriptRoot)
dotnet @testArgs
if ($LASTEXITCODE -ne 0) { throw "automatic checks failed" }

Write-Host "== assembly metadata check =="
& (Join-Path $PSScriptRoot "check_assembly.ps1") -CompanionsAssemblyPath $CompanionsAssemblyPath
if ($LASTEXITCODE -ne 0) { throw "assembly check failed" }

$dll = Join-Path $PSScriptRoot "bin\Release\net472\MartinBridge.dll"
Write-Host ""
Write-Host "BUILD OK: $dll"
Write-Host "Not deployed anywhere on purpose (Stage A-0 constraint)."
