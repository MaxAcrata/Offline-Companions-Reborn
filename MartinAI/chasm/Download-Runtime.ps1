param([string]$SevenZip = 'C:\Program Files\7-Zip\7z.exe')
$ErrorActionPreference = 'Stop'
$assets = Get-Content -Raw -LiteralPath (Join-Path $PSScriptRoot 'runtime-assets.json') | ConvertFrom-Json
$destination = Join-Path (Split-Path $PSScriptRoot -Parent) '.runtime-tools'
[void](New-Item -ItemType Directory -Path $destination -Force)
if (!(Test-Path -LiteralPath $SevenZip)) { throw 'Нужен установленный 7-Zip для извлечения Chasm без установки.' }
foreach ($asset in $assets.assets) {
    $file = Join-Path $destination $asset.name
    if (!(Test-Path -LiteralPath $file)) {
        $partial = $file + '.part'
        & curl.exe --fail --location --retry 2 --continue-at - --output $partial $asset.url
        if ($LASTEXITCODE -ne 0) { throw ('Ошибка скачивания: ' + $asset.name) }
        if ((Get-Item -LiteralPath $partial).Length -ne $asset.bytes -or
            (Get-FileHash -Algorithm SHA256 -LiteralPath $partial).Hash.ToLowerInvariant() -ne $asset.sha256) {
            throw ('Ошибка размера/SHA-256: ' + $asset.name)
        }
        Move-Item -LiteralPath $partial -Destination $file
    }
    if ((Get-Item -LiteralPath $file).Length -ne $asset.bytes -or
        (Get-FileHash -Algorithm SHA256 -LiteralPath $file).Hash.ToLowerInvariant() -ne $asset.sha256) {
        throw ('Ошибка размера/SHA-256: ' + $asset.name)
    }
    Write-Host ('SHA-256 OK: ' + $asset.name)
    if ($asset.name.EndsWith('.zip')) {
        Expand-Archive -LiteralPath $file -DestinationPath (Join-Path $destination 'llama-b12110-cuda12.4') -Force
    }
}
# This command extracts files; the installer is never executed.
& $SevenZip x (Join-Path $destination 'chasm-nightly-x64-setup.exe') ('-o' + (Join-Path $destination 'chasm-d740b974')) -y
if ($LASTEXITCODE -ne 0) { throw 'Не удалось извлечь portable Chasm.' }
Write-Host 'Portable-компоненты готовы. Системная установка не выполнялась.'
