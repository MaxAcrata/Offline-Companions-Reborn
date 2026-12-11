# check-bridge-contract.ps1 -- verify the 14-command contract against code/docs.
# Usage:
#   .\scripts\check-bridge-contract.ps1                          # CTX02 (default)
#   .\scripts\check-bridge-contract.ps1 -RepoRoot 'D:\Projects\Martin Unified'
#   .\scripts\check-bridge-contract.ps1 -RepoRoot 'D:\Projects\Martin-Bridge-Mock'
#   .\scripts\check-bridge-contract.ps1 -ContractPath <json>     # override contract file
#
# Exit 0 = all checks pass. Exit 1 = mismatch (each failure is printed).
# PowerShell 5.1 compatible. No && chaining.

param(
    [string]$RepoRoot = (Split-Path -Parent $PSScriptRoot),
    [string]$ContractPath = (Join-Path $PSScriptRoot 'bridge-contract.json')
)

$ErrorActionPreference = 'Stop'
$failures = New-Object System.Collections.Generic.List[string]

function Fail([string]$msg) {
    $script:failures.Add($msg)
    Write-Host "FAIL  $msg" -ForegroundColor Red
}
function Pass([string]$msg) {
    Write-Host "PASS  $msg" -ForegroundColor Green
}

if (-not (Test-Path -LiteralPath $ContractPath)) {
    Write-Host "FAIL  contract file missing: $ContractPath"
    exit 1
}
if (-not (Test-Path -LiteralPath $RepoRoot)) {
    Write-Host "FAIL  repo root missing: $RepoRoot"
    exit 1
}

$contract = Get-Content -LiteralPath $ContractPath -Raw -Encoding UTF8 | ConvertFrom-Json
$contractIds = @($contract.commands | ForEach-Object { $_.id } | Sort-Object)
$contractCount = $contractIds.Count
Write-Host "Contract: $ContractPath"
Write-Host "RepoRoot: $RepoRoot"
Write-Host "Expected command ids: $contractCount"
if ($contractCount -ne 14) {
    Fail "contract must declare exactly 14 commands (got $contractCount)"
}

# --- 1) MartinBridge allowlist (source of truth in CTX02 / synced copy in Unified) ---
$store = Join-Path $RepoRoot 'MartinBridge\Http\HttpCommandStore.cs'
if (Test-Path -LiteralPath $store) {
    $text = Get-Content -LiteralPath $store -Raw
    $m = [regex]::Match($text, 'AllowedCommands\s*=\s*new\s*HashSet<string>\s*\{([^}]+)\}')
    if (-not $m.Success) {
        Fail "HttpCommandStore.cs: AllowedCommands block not found"
    } else {
        $codeIds = @([regex]::Matches($m.Groups[1].Value, '"([a-z0-9_]+)"') | ForEach-Object { $_.Groups[1].Value } | Sort-Object -Unique)
        $missing = @($contractIds | Where-Object { $codeIds -notcontains $_ })
        $extra   = @($codeIds | Where-Object { $contractIds -notcontains $_ })
        if ($missing.Count -eq 0 -and $extra.Count -eq 0 -and $codeIds.Count -eq $contractCount) {
            Pass "HttpCommandStore allowlist == contract ($contractCount ids)"
        } else {
            if ($missing.Count) { Fail "allowlist missing: $($missing -join ', ')" }
            if ($extra.Count)   { Fail "allowlist extra: $($extra -join ', ')" }
            if ($codeIds.Count -ne $contractCount) { Fail "allowlist count $($codeIds.Count) != $contractCount" }
        }
    }
    if ($text -notmatch 'legacy_toggle_contract') {
        Fail "HttpCommandStore.cs: legacy_toggle_contract missing from Health()"
    } else {
        Pass "HttpCommandStore Health advertises legacy_toggle_contract"
    }
} else {
    Write-Host "SKIP  no MartinBridge/Http/HttpCommandStore.cs under repo root"
}

# --- 2) MartinBridge README must list every command id ---
$readme = Join-Path $RepoRoot 'MartinBridge\README.md'
if (Test-Path -LiteralPath $readme) {
    $rtext = Get-Content -LiteralPath $readme -Raw
    $missingDocs = @($contractIds | Where-Object { $rtext -notmatch [regex]::Escape('`' + $_ + '`') })
    if ($missingDocs.Count -eq 0) {
        Pass "MartinBridge/README.md documents all $contractCount command ids"
    } else {
        Fail "README missing command ids: $($missingDocs -join ', ')"
    }
} else {
    Write-Host "SKIP  no MartinBridge/README.md"
}

# --- 3) MartinAI catalog (if present): ENTRIES / ALLOWED_COMMAND_IDS ---
$catalog = Join-Path $RepoRoot 'MartinAI\martin_integration\catalog.py'
if (Test-Path -LiteralPath $catalog) {
    $ctext = Get-Content -LiteralPath $catalog -Raw
    $catIds = @()
    foreach ($id in $contractIds) {
        if ($ctext -match ('command_id\s*=\s*"' + [regex]::Escape($id) + '"') -or
            $ctext -match ('"' + [regex]::Escape($id) + '"\s*,') -or
            $ctext -match ("'" + [regex]::Escape($id) + "'")) {
            $catIds += $id
        } elseif ($ctext -match ('^\s*"' + [regex]::Escape($id) + '",?\s*$', 'Multiline')) {
            $catIds += $id
        } else {
            # also allow _toggle("id", / _stance("id", helper form
            if ($ctext -match ('_toggle\(\s*"' + [regex]::Escape($id) + '"') -or
                $ctext -match ('_stance\(\s*"' + [regex]::Escape($id) + '"')) {
                $catIds += $id
            } else {
                Fail "catalog.py missing command id: $id"
            }
        }
    }
    if (@($catIds | Sort-Object -Unique).Count -eq $contractCount) {
        Pass "MartinAI catalog.py covers all $contractCount command ids"
    }
} else {
    Write-Host "SKIP  no MartinAI/martin_integration/catalog.py"
}

# --- 4) MartinAI client _COMMANDS (if present) ---
$client = Join-Path $RepoRoot 'MartinAI\martin_ai\client.py'
if (Test-Path -LiteralPath $client) {
    $cltext = Get-Content -LiteralPath $client -Raw
    $m2 = [regex]::Match($cltext, '_COMMANDS\s*=\s*\{([^}]+)\}')
    if ($m2.Success) {
        $clientIds = @([regex]::Matches($m2.Groups[1].Value, '"([a-z0-9_]+)"') | ForEach-Object { $_.Groups[1].Value } | Sort-Object -Unique)
        $missing = @($contractIds | Where-Object { $clientIds -notcontains $_ })
        $extra   = @($clientIds | Where-Object { $contractIds -notcontains $_ })
        if ($missing.Count -eq 0 -and $extra.Count -eq 0) {
            Pass "martin_ai.client._COMMANDS == contract"
        } else {
            if ($missing.Count) { Fail "client._COMMANDS missing: $($missing -join ', ')" }
            if ($extra.Count)   { Fail "client._COMMANDS extra: $($extra -join ', ')" }
        }
    }
}

# --- 5) Martin-Bridge-Mock ALLOWED_COMMANDS ---
$mockServer = Join-Path $RepoRoot 'martin_mock\server.py'
if (Test-Path -LiteralPath $mockServer) {
    $mtext = Get-Content -LiteralPath $mockServer -Raw
    $m3 = [regex]::Match($mtext, 'ALLOWED_COMMANDS\s*(?::\s*[^=]+)?=\s*(?:frozenset\(|\{)([^}]+)\}')
    if (-not $m3.Success) {
        Fail "mock server.py: ALLOWED_COMMANDS not found"
    } else {
        $mockIds = @([regex]::Matches($m3.Groups[1].Value, '"([a-z0-9_]+)"') | ForEach-Object { $_.Groups[1].Value } | Sort-Object -Unique)
        $missing = @($contractIds | Where-Object { $mockIds -notcontains $_ })
        $extra   = @($mockIds | Where-Object { $contractIds -notcontains $_ })
        if ($missing.Count -eq 0 -and $extra.Count -eq 0 -and $mockIds.Count -eq $contractCount) {
            Pass "martin_mock.server.ALLOWED_COMMANDS == contract ($contractCount ids)"
        } else {
            if ($missing.Count) { Fail "mock missing: $($missing -join ', ')" }
            if ($extra.Count)   { Fail "mock extra: $($extra -join ', ')" }
            if ($mockIds.Count -ne $contractCount) { Fail "mock count $($mockIds.Count) != $contractCount" }
        }
    }
} else {
    Write-Host "SKIP  no martin_mock/server.py"
}

Write-Host ""
if ($failures.Count -eq 0) {
    Write-Host "bridge-contract OK ($contractCount commands)" -ForegroundColor Green
    exit 0
}
Write-Host "bridge-contract FAILED ($($failures.Count) issue(s))" -ForegroundColor Red
exit 1
