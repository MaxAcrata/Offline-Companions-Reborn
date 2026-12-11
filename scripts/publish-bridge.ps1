# publish-bridge.ps1 -- single publish path for the MartinBridge contract/build.
# CTX02 is the only editable MartinBridge source tree. This script:
#   1) builds MartinBridge + Companions (Release)
#   2) syncs MartinBridge sources + CompanionOrders + contract into Martin Unified
#   3) copies scripts/bridge-contract.json into Martin-Bridge-Mock
#   4) optionally deploys DLLs to the Valheim profile / Steam BepInEx
#   5) runs check-bridge-contract.ps1 on every target
#
# Usage (PowerShell 5.1):
#   .\scripts\publish-bridge.ps1
#   .\scripts\publish-bridge.ps1 -Deploy
#   .\scripts\publish-bridge.ps1 -SkipBuild
#
# Never copies DLLs while valheim.exe is running (user-mapped section).

param(
    [switch]$Deploy,
    [switch]$SkipBuild,
    [string]$UnifiedRoot = 'D:\Projects\Martin Unified',
    [string]$MockRoot = 'D:\Projects\Martin-Bridge-Mock',
    [string]$ProfilePlugins = 'C:\Users\Admin\AppData\Roaming\r2modmanPlus-local\Valheim\profiles\New\BepInEx\plugins',
    [string]$SteamPlugins = 'D:\Steam\steamapps\common\Valheim\BepInEx\plugins'
)

$ErrorActionPreference = 'Stop'
$ctx02 = Split-Path -Parent $PSScriptRoot
$contract = Join-Path $PSScriptRoot 'bridge-contract.json'
$check = Join-Path $PSScriptRoot 'check-bridge-contract.ps1'

Write-Host "=== publish-bridge ==="
Write-Host "CTX02:   $ctx02"
Write-Host "Unified: $UnifiedRoot"
Write-Host "Mock:    $MockRoot"

if (-not (Test-Path -LiteralPath $contract)) {
    throw "missing contract: $contract"
}

# --- 1) build ---
if (-not $SkipBuild) {
    Write-Host "`n--- build ---"
    dotnet build (Join-Path $ctx02 'MartinBridge\MartinBridge.csproj') -c Release --nologo
    if ($LASTEXITCODE -ne 0) { throw 'MartinBridge build failed' }
    dotnet build (Join-Path $ctx02 'src\Companions\Companions.csproj') -c Release --nologo
    if ($LASTEXITCODE -ne 0) { throw 'Companions build failed' }
} else {
    Write-Host "`n--- build skipped ---"
}

$mbBuilt = Join-Path $ctx02 'MartinBridge\bin\Release\net472\MartinBridge.dll'
$cpBuilt = Join-Path $ctx02 'src\Companions\bin\Release\net472\Companions.dll'
if (-not (Test-Path -LiteralPath $mbBuilt)) { throw "missing $mbBuilt" }
if (-not (Test-Path -LiteralPath $cpBuilt)) { throw "missing $cpBuilt" }

# --- 2) sync sources CTX02 -> Martin Unified ---
if (Test-Path -LiteralPath $UnifiedRoot) {
    Write-Host "`n--- sync MartinBridge sources -> Martin Unified ---"
    $src = Join-Path $ctx02 'MartinBridge'
    $dst = Join-Path $UnifiedRoot 'MartinBridge'
    $ok = 0; $copied = 0
    Get-ChildItem -LiteralPath $src -Recurse -Include *.cs,*.csproj |
        Where-Object { $_.FullName -notmatch '\\(bin|obj)\\' } |
        ForEach-Object {
            $rel = $_.FullName.Substring($src.Length + 1)
            $target = Join-Path $dst $rel
            $dir = Split-Path -Parent $target
            if (-not (Test-Path -LiteralPath $dir)) {
                New-Item -ItemType Directory -Force -Path $dir | Out-Null
            }
            if ((Test-Path -LiteralPath $target) -and
                ((Get-FileHash -LiteralPath $_.FullName -Algorithm SHA256).Hash -eq
                 (Get-FileHash -LiteralPath $target -Algorithm SHA256).Hash)) {
                $ok++
            } else {
                Copy-Item -LiteralPath $_.FullName -Destination $target -Force
                $copied++
            }
        }
    Write-Host "MartinBridge sync: unchanged=$ok copied=$copied"

    # CompanionOrders + CompanionOrders test harness
    foreach ($pair in @(
        @('src\Companions\Companion\CompanionOrders.cs', 'src\Companions\Companion\CompanionOrders.cs'),
        @('tests\Companions.CompanionOrders.Tests\Fakes.cs', 'tests\Companions.CompanionOrders.Tests\Fakes.cs'),
        @('tests\Companions.CompanionOrders.Tests\Program.cs', 'tests\Companions.CompanionOrders.Tests\Program.cs')
    )) {
        $from = Join-Path $ctx02 $pair[0]
        $to = Join-Path $UnifiedRoot $pair[1]
        $dir = Split-Path -Parent $to
        if (-not (Test-Path -LiteralPath $dir)) { New-Item -ItemType Directory -Force -Path $dir | Out-Null }
        Copy-Item -LiteralPath $from -Destination $to -Force
    }
    Write-Host "CompanionOrders + test harness synced"

    Copy-Item -LiteralPath $contract -Destination (Join-Path $UnifiedRoot 'MartinBridge\bridge-contract.json') -Force
    Write-Host "contract -> Martin Unified\MartinBridge\bridge-contract.json"
} else {
    Write-Host "SKIP Unified root missing: $UnifiedRoot"
}

# --- 3) contract -> Martin-Bridge-Mock ---
if (Test-Path -LiteralPath $MockRoot) {
    Write-Host "`n--- contract -> Martin-Bridge-Mock ---"
    $mockContractDir = Join-Path $MockRoot 'martin_mock'
    Copy-Item -LiteralPath $contract -Destination (Join-Path $mockContractDir 'bridge-contract.json') -Force
    Write-Host "contract -> martin_mock\bridge-contract.json"
} else {
    Write-Host "SKIP Mock root missing: $MockRoot"
}

# --- 4) deploy DLLs ---
if ($Deploy) {
    Write-Host "`n--- deploy DLLs ---"
    $valheim = Get-Process -Name valheim -ErrorAction SilentlyContinue
    if ($valheim) {
        Write-Host "WARN  valheim.exe is running (PID $($valheim.Id)) -- skip profile deploy to avoid user-mapped section" -ForegroundColor Yellow
    } else {
        foreach ($dest in @(
            (Join-Path $ProfilePlugins 'MartinBridge\MartinBridge.dll'),
            (Join-Path $ProfilePlugins 'OfflineCompanionsReborn\Companions.dll')
        )) {
            if (Test-Path -LiteralPath $dest) {
                $stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
                Copy-Item -LiteralPath $dest -Destination "$dest.backup-$stamp" -Force
            }
            $dir = Split-Path -Parent $dest
            if (-not (Test-Path -LiteralPath $dir)) { New-Item -ItemType Directory -Force -Path $dir | Out-Null }
        }
        Copy-Item -LiteralPath $mbBuilt -Destination (Join-Path $ProfilePlugins 'MartinBridge\MartinBridge.dll') -Force
        Copy-Item -LiteralPath $cpBuilt -Destination (Join-Path $ProfilePlugins 'OfflineCompanionsReborn\Companions.dll') -Force
        Write-Host "profile New: MartinBridge + Companions deployed"
    }

    if (Test-Path -LiteralPath $SteamPlugins) {
        try {
            Copy-Item -LiteralPath $mbBuilt -Destination (Join-Path $SteamPlugins 'MartinBridge\MartinBridge.dll') -Force
            Copy-Item -LiteralPath $cpBuilt -Destination (Join-Path $SteamPlugins 'OfflineCompanionsReborn\Companions.dll') -Force
            Write-Host "Steam BepInEx: MartinBridge + Companions deployed"
        } catch {
            Write-Host "WARN  Steam deploy failed: $($_.Exception.Message)" -ForegroundColor Yellow
        }
    }
} else {
    Write-Host "`n--- deploy skipped (pass -Deploy) ---"
}

# --- 5) contract checks on every target ---
Write-Host "`n--- check-bridge-contract ---"
$failed = $false
foreach ($root in @($ctx02, $UnifiedRoot, $MockRoot)) {
    if (-not (Test-Path -LiteralPath $root)) {
        Write-Host "SKIP $root"
        continue
    }
    Write-Host ""
    Write-Host "check: $root"
    & $check -RepoRoot $root -ContractPath $contract
    if ($LASTEXITCODE -ne 0) { $failed = $true }
}

Write-Host ""
if ($failed) {
    Write-Host "publish-bridge finished WITH contract failures" -ForegroundColor Red
    exit 1
}
Write-Host "publish-bridge OK" -ForegroundColor Green
exit 0
