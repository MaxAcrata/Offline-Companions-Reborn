# install-git-hooks.ps1 -- copy scripts/git-hooks/* into the shared git hooks dir.
# This repository uses worktrees: hooks belong in the common .git/hooks
# (not the per-worktree gitdir). The post-commit hook self-filters to
# MARTIN-BRIDGE-CONTEXT-02 so other worktrees' commits do not sync.
#
# Usage:
#   .\scripts\install-git-hooks.ps1
#   .\scripts\install-git-hooks.ps1 -Force   # overwrite existing

param([switch]$Force)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$hooksSrc = Join-Path $PSScriptRoot 'git-hooks'

$common = & git -C $root rev-parse --git-common-dir
if (-not $common) { throw 'not a git work tree' }
# git may return a relative path
if (-not [System.IO.Path]::IsPathRooted($common)) {
    $common = Join-Path $root $common
}
$hooksDst = Join-Path $common 'hooks'
if (-not (Test-Path -LiteralPath $hooksDst)) {
    New-Item -ItemType Directory -Force -Path $hooksDst | Out-Null
}

Write-Host "hooks src: $hooksSrc"
Write-Host "hooks dst: $hooksDst"

Get-ChildItem -LiteralPath $hooksSrc -File | ForEach-Object {
    $dest = Join-Path $hooksDst $_.Name
    if ((Test-Path -LiteralPath $dest) -and -not $Force) {
        Write-Host "KEEP  $($_.Name) (pass -Force to overwrite)"
        return
    }
    Copy-Item -LiteralPath $_.FullName -Destination $dest -Force
    Write-Host "INSTALL  $($_.Name)"
}

# Ensure LF + executable-ish for git-bash sh hooks
foreach ($name in @('post-commit')) {
    $dest = Join-Path $hooksDst $name
    if (-not (Test-Path -LiteralPath $dest)) { continue }
    $bytes = [System.IO.File]::ReadAllBytes($dest)
    # if CRLF present, rewrite as LF only (git-bash sh can choke on CRLF)
    if ($bytes -contains 0x0D) {
        $text = [System.IO.File]::ReadAllText($dest)
        $text = $text -replace "`r`n", "`n"
        [System.IO.File]::WriteAllText($dest, $text)
        Write-Host "LF     $name"
    }
}

Write-Host "done. After each CTX02 commit: publish-bridge.ps1 -SkipBuild runs automatically."
Write-Host "Set PUBLISH_BRIDGE_BUILD=1 to also rebuild DLLs on commit."
exit 0
