param(
    [Parameter(Mandatory=$true)][string]$ChasmSource,
    [Parameter(Mandatory=$true)][string]$LlamaServer,
    [Parameter(Mandatory=$true)][string]$Model,
    [string]$Python = 'D:\Projects\Offline-Companions-Reborn\MartinVoice\.venv\Scripts\python.exe',
    [int]$ChasmPort = 7341,
    [int]$LlmPort = 5001,
    [int]$GpuLayers = 0
)
$ErrorActionPreference = 'Stop'
$project = Split-Path $PSScriptRoot -Parent
$sourceRoot = (Resolve-Path -LiteralPath $ChasmSource).Path
$llamaExe = (Resolve-Path -LiteralPath $LlamaServer).Path
$modelFile = (Resolve-Path -LiteralPath $Model).Path
$chasmExe = Join-Path $sourceRoot 'target\release\chasm.exe'
$expected = 'd740b9742869e436576d93180f7b5886afdfa9db'
$actual = (& git -C $sourceRoot rev-parse HEAD)
if ($LASTEXITCODE -ne 0 -or $actual -ne $expected) { throw 'Chasm source SHA mismatch' }
if ((& git -C $sourceRoot status --porcelain --untracked-files=no)) { throw 'Chasm tracked source has changes' }
if (!(Test-Path -LiteralPath $chasmExe)) { throw 'Build the pinned source first: cargo build --release --locked -p chasm' }
if ($ChasmPort -lt 1024 -or $ChasmPort -gt 65535 -or $LlmPort -lt 1024 -or $LlmPort -gt 65535 -or $ChasmPort -eq $LlmPort) { throw 'Invalid ports' }
# Reject occupied ports so an existing service is never accidentally reused.
foreach ($port in @($ChasmPort, $LlmPort)) {
    $probe = [Net.Sockets.TcpListener]::new([Net.IPAddress]::Loopback, $port)
    try { $probe.Start() } finally { $probe.Stop() }
}
$runtime = Join-Path $project ('.chasm-runs\' + [guid]::NewGuid().ToString('N'))
$oldEnvironment = @{}
$keys = @('CHASM_ROOT','CHASM_HOME','CHASM_DATA_ROOT','CHASM_SETTINGS','CHASM_PROFILES_DIR',
          'CHASM_BRIDGE_ROOT','CHASM_ENGINES_DIR','CHASM_VOICES_DIR','CHASM_EMBED_DIR',
          'CHASM_LLM_MODELS_DIR','CHASM_FNV_BRIDGE','CHASM_LLM_ENDPOINT','CHASM_BIND_ADDR')
foreach ($key in $keys) { $oldEnvironment[$key] = [Environment]::GetEnvironmentVariable($key, 'Process') }
$llamaProcess = $null
$chasmProcess = $null
Push-Location $project
try {
    & $Python -m martin_ai.prepare_chasm $runtime
    if ($LASTEXITCODE -ne 0) { throw 'Runtime preparation failed' }
    $env:CHASM_ROOT = $sourceRoot
    $env:CHASM_HOME = $runtime
    $env:CHASM_DATA_ROOT = Join-Path $runtime 'data'
    $env:CHASM_SETTINGS = Join-Path $runtime 'chasm.settings.json'
    $env:CHASM_PROFILES_DIR = Join-Path $runtime 'profiles'
    $env:CHASM_BRIDGE_ROOT = Join-Path $runtime 'bridge'
    $env:CHASM_ENGINES_DIR = Join-Path $runtime 'engines'
    $env:CHASM_VOICES_DIR = Join-Path $runtime 'voices'
    $env:CHASM_EMBED_DIR = Join-Path $runtime 'embed-cache'
    $env:CHASM_LLM_MODELS_DIR = Join-Path $runtime 'models'
    $env:CHASM_FNV_BRIDGE = '0'
    $env:CHASM_LLM_ENDPOINT = "http://127.0.0.1:$LlmPort"
    $env:CHASM_BIND_ADDR = "127.0.0.1:$ChasmPort"
    $llamaArgs = @('-m', ('"' + $modelFile + '"'), '--host', '127.0.0.1', '--port', "$LlmPort",
                   '-c', '4096', '-ngl', "$GpuLayers", '--parallel', '1')
    $llamaProcess = Start-Process -FilePath $llamaExe -ArgumentList $llamaArgs -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $runtime 'llama.stdout.log') -RedirectStandardError (Join-Path $runtime 'llama.stderr.log')
    $chasmProcess = Start-Process -FilePath $chasmExe -WorkingDirectory $sourceRoot -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $runtime 'chasm.stdout.log') -RedirectStandardError (Join-Path $runtime 'chasm.stderr.log')
    Write-Host "Runtime: $runtime"
    Write-Host "In another PowerShell, cd to: $project"
    Write-Host "Set MARTINBRIDGE_TOKEN in that shell, then:"
    Write-Host "& '$Python' -m martin_ai.chasm_text --runtime-dir '$runtime' --chasm-port $ChasmPort"
    Write-Host 'No speech or FNV bridge started. Keep this terminal open. Ctrl+C stops both child processes.'
    while (!$chasmProcess.HasExited -and !$llamaProcess.HasExited) { Start-Sleep -Seconds 1 }
    throw 'A backend process exited; see the runtime logs.'
} finally {
    foreach ($process in @($chasmProcess, $llamaProcess)) {
        if ($null -ne $process -and !$process.HasExited) { Stop-Process -Id $process.Id }
    }
    foreach ($key in $keys) { [Environment]::SetEnvironmentVariable($key, $oldEnvironment[$key], 'Process') }
    Pop-Location
}
