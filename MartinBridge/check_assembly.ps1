param([string]$CompanionsAssemblyPath = "")
# Assembly metadata check for MartinBridge.dll (build-time tooling, NOT plugin code).
# Confirms: net472 target, expected references only, no copied game/plugin assemblies.

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$dll = Join-Path $PSScriptRoot "bin\Release\net472\MartinBridge.dll"
if (-not (Test-Path $dll)) { throw "MartinBridge.dll not found at $dll" }

$asm = [System.Reflection.Assembly]::ReflectionOnlyLoadFrom($dll)
$asmName = $asm.GetName()
Write-Host "assembly: $($asmName.Name) v$($asmName.Version)"
Write-Host "location: $dll"

# References the plugin MUST carry (they are exercised by the code).
$required = @(
  "BepInEx", "Companions", "assembly_valheim", "assembly_utils",
  "UnityEngine.CoreModule", "UnityEngine.InputLegacyModule", "mscorlib"
)

# Superset allowed in metadata (mirror reference list + framework). Anything else is a red flag.
$allowed = $required + @(
  "0Harmony", "assembly_guiutils", "Splatform", "Unity.TextMeshPro",
  "UnityEngine", "UnityEngine.UI", "UnityEngine.UIModule",
  "UnityEngine.PhysicsModule", "UnityEngine.AnimationModule", "UnityEngine.AIModule",
  "UnityEngine.JSONSerializeModule", "UnityEngine.IMGUIModule", "UnityEngine.TextRenderingModule",
  "System", "System.Core"
)

$failed = $false
$refs = $asm.GetReferencedAssemblies()
Write-Host "references:"
foreach ($r in ($refs | Sort-Object Name)) {
  $ok = $allowed -contains $r.Name
  Write-Host ("  [{0}] {1} v{2}" -f $(if ($ok) { "OK" } else { "!!" }), $r.Name, $r.Version)
  if (-not $ok) { $failed = $true }
}

foreach ($name in $required) {
  if (-not ($refs | Where-Object { $_.Name -eq $name })) {
    Write-Host "  [!!] missing required reference: $name"
    $failed = $true
  }
}

Write-Host "companion assemblies next to MartinBridge.dll (must be NONE):"
$bad = Get-ChildItem (Split-Path $dll) -Filter "*.dll" | Where-Object { $_.Name -ne "MartinBridge.dll" -and ($_.Name -like "Companions*" -or $_.Name -like "UnityEngine*" -or $_.Name -like "assembly_*" -or $_.Name -eq "0Harmony.dll" -or $_.Name -eq "BepInEx.dll") }
if ($bad) { $bad | ForEach-Object { Write-Host "  [!!] $($_.Name)"; $failed = $true } } else { Write-Host "  none" }

Write-Host "Companions.dll reference source hash (identity of the compiled-against binary):"
$companions = if ($CompanionsAssemblyPath) { $CompanionsAssemblyPath } else { Join-Path $root "src\Companions\bin\Release\net472\Companions.dll" }
if (Test-Path $companions) {
  $sha = (Get-FileHash $companions -Algorithm SHA256).Hash
  Write-Host "  $companions"
  Write-Host "  SHA-256: $sha"
} else {
  Write-Host "  [!!] not found: $companions"
  $failed = $true
}

if ($failed) { Write-Host "ASSEMBLY CHECK FAILED"; exit 1 }
Write-Host "ASSEMBLY CHECK OK"
exit 0
