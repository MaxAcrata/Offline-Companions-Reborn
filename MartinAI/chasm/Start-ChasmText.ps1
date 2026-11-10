param(
    [string]$ChasmSource = 'D:\Projects\chasm-readonly',
    [string]$ChasmBinary,
    [string]$LlamaServer,
    [string]$Model,
    [string]$Python = 'D:\Projects\Offline-Companions-Reborn\MartinVoice\.venv\Scripts\python.exe',
    [ValidateRange(1024,65535)][int]$ChasmPort = 7341,
    [ValidateRange(1024,65535)][int]$LlmPort = 5001,
    [ValidateRange(0,999)][int]$GpuLayers = 99,
    [ValidateRange(512,8192)][int]$ContextSize = 4096,
    [ValidateRange(16,1024)][int]$MaxTokens = 384,
    [ValidateRange(10,600)][int]$ReadyTimeoutSeconds = 180
)
$ErrorActionPreference = 'Stop'
$project = Split-Path $PSScriptRoot -Parent
$downloads = Join-Path $project '.runtime-tools'
$assets = Get-Content -Raw -LiteralPath (Join-Path $PSScriptRoot 'runtime-assets.json') | ConvertFrom-Json
if (!$ChasmBinary) { $ChasmBinary = Join-Path $downloads 'chasm-d740b974\chasm-desktop.exe' }
if (!$LlamaServer) { $LlamaServer = Join-Path $downloads 'llama-b12110-cuda12.4\llama-server.exe' }
if (!$Model) { $Model = Join-Path $downloads 'Qwen3.5-4B-Q4_K_M.gguf' }
$sourceRoot = (Resolve-Path -LiteralPath $ChasmSource).Path
$llamaExe = (Resolve-Path -LiteralPath $LlamaServer).Path
$modelFile = (Resolve-Path -LiteralPath $Model).Path
$chasmExe = (Resolve-Path -LiteralPath $ChasmBinary).Path
[void](Resolve-Path -LiteralPath $Python)
$actual = (& git -C $sourceRoot rev-parse HEAD)
if ($LASTEXITCODE -ne 0 -or $actual -ne $assets.chasm_commit) { throw 'SHA исходников Chasm не соответствует закреплённой версии.' }
if ((& git -C $sourceRoot status --porcelain --untracked-files=no)) { throw 'Исходники Chasm изменены; запуск отменён.' }
if ((Get-FileHash -Algorithm SHA256 -LiteralPath $chasmExe).Hash.ToLowerInvariant() -ne $assets.chasm_portable_exe_sha256) { throw 'SHA-256 portable Chasm не совпадает. Произвольная сборка не допускается.' }
$expectedModel = $assets.assets | Where-Object { $_.name -eq 'Qwen3.5-4B-Q4_K_M.gguf' }
if ((Get-FileHash -Algorithm SHA256 -LiteralPath $modelFile).Hash.ToLowerInvariant() -ne $expectedModel.sha256) { throw 'SHA-256 Qwen3.5-4B не совпадает.' }
$llamaDir = Split-Path $llamaExe -Parent
foreach ($dll in @('llama.dll','ggml.dll','ggml-base.dll','ggml-cuda.dll','cudart64_12.dll','cublas64_12.dll','cublasLt64_12.dll')) {
    if (!(Test-Path -LiteralPath (Join-Path $llamaDir $dll))) { throw ('Отсутствует DLL: '+$dll+'. Выполните Download-Runtime.ps1.') }
}
if (!(Get-ChildItem -LiteralPath $llamaDir -Filter 'ggml-cpu-*.dll')) { throw 'Отсутствуют CPU backend DLL llama.cpp.' }
if ($ChasmPort -eq $LlmPort) { throw 'Порты Chasm и LLM должны различаться.' }
if (Get-Process -Name 'chasm-desktop' -ErrorAction SilentlyContinue) { throw 'Chasm desktop уже запущен. Чужой процесс не будет остановлен.' }
foreach ($port in @($ChasmPort, $LlmPort)) {
    $probe = [Net.Sockets.TcpListener]::new([Net.IPAddress]::Loopback, $port)
    try { $probe.Start() } catch { throw ('Порт '+$port+' занят. Повторная модель не запущена.') } finally { $probe.Stop() }
}

function Read-LocalJson([string]$Url) {
    $request = [Net.WebRequest]::Create($Url)
    $request.Proxy = $null
    $request.Timeout = 2000
    $response = $request.GetResponse()
    try {
        $reader = [IO.StreamReader]::new($response.GetResponseStream())
        try { return ($reader.ReadToEnd() | ConvertFrom-Json) } finally { $reader.Dispose() }
    } finally { $response.Dispose() }
}

function Wait-LocalReady([string]$Url, $Child, [string]$Label) {
    $deadline = [DateTime]::UtcNow.AddSeconds($ReadyTimeoutSeconds)
    while ([DateTime]::UtcNow -lt $deadline) {
        if ($Child.HasExited) { throw ($Label+' завершился. Проверьте runtime-логи; возможны отсутствующие DLL или несовместимый драйвер.') }
        try { return (Read-LocalJson $Url) } catch { Start-Sleep -Milliseconds 500 }
    }
    throw ($Label+': таймаут готовности. Процессы этого запуска будут завершены.')
}

$runtime = Join-Path $project ('.chasm-runs\' + [guid]::NewGuid().ToString('N'))
$oldEnvironment = @{}
$keys = @('CHASM_ROOT','CHASM_HOME','CHASM_DATA_ROOT','CHASM_SETTINGS','CHASM_PROFILES_DIR',
          'CHASM_BRIDGE_ROOT','CHASM_ENGINES_DIR','CHASM_VOICES_DIR','CHASM_EMBED_DIR',
          'CHASM_LLM_MODELS_DIR','CHASM_FNV_BRIDGE','CHASM_LLM_ENDPOINT','CHASM_BIND_ADDR',
          'CHASM_WHISPER_MODELS_DIR','HF_HOME','HF_HUB_CACHE','HF_HUB_OFFLINE',
          'TRANSFORMERS_OFFLINE','WEBVIEW2_USER_DATA_FOLDER','MARTINBRIDGE_TOKEN','NO_PROXY')
foreach ($key in $keys) { $oldEnvironment[$key] = [Environment]::GetEnvironmentVariable($key, 'Process') }
$llamaProcess = $null
$chasmProcess = $null
$deviceCheck = $null
Push-Location $project
try {
    & $Python -m martin_ai.prepare_chasm $runtime --max-tokens $MaxTokens
    if ($LASTEXITCODE -ne 0) { throw 'Не удалось подготовить runtime.' }
    $resourceRoot = Split-Path $chasmExe -Parent
    Copy-Item -LiteralPath (Join-Path $resourceRoot 'static') -Destination (Join-Path $runtime 'static') -Recurse
    $ui = Join-Path $runtime 'crates\chasm-web\ui'
    [void](New-Item -ItemType Directory -Path $ui -Force)
    Copy-Item -LiteralPath (Join-Path $resourceRoot 'crates\chasm-web\ui\dist') -Destination $ui -Recurse
    $env:CHASM_ROOT = $runtime
    $env:CHASM_HOME = $runtime
    $env:CHASM_DATA_ROOT = Join-Path $runtime 'data'
    $env:CHASM_SETTINGS = Join-Path $runtime 'chasm.settings.json'
    $env:CHASM_PROFILES_DIR = Join-Path $runtime 'profiles'
    $env:CHASM_BRIDGE_ROOT = Join-Path $runtime 'bridge'
    $env:CHASM_ENGINES_DIR = Join-Path $runtime 'engines'
    $env:CHASM_VOICES_DIR = Join-Path $runtime 'voices'
    $env:CHASM_EMBED_DIR = Join-Path $runtime 'embed-cache'
    $env:CHASM_LLM_MODELS_DIR = Join-Path $runtime 'models'
    $env:CHASM_WHISPER_MODELS_DIR = Join-Path $runtime 'models\stt'
    $env:HF_HOME = Join-Path $runtime 'hf'
    $env:HF_HUB_CACHE = Join-Path $runtime 'hf\hub'
    [void](New-Item -ItemType Directory -Path $env:HF_HUB_CACHE -Force)
    $env:HF_HUB_OFFLINE = '1'
    $env:TRANSFORMERS_OFFLINE = '1'
    $env:WEBVIEW2_USER_DATA_FOLDER = Join-Path $runtime 'webview2'
    $env:MARTINBRIDGE_TOKEN = $null
    $env:NO_PROXY = '127.0.0.1,localhost,::1'
    $env:CHASM_FNV_BRIDGE = '0'
    $env:CHASM_LLM_ENDPOINT = "http://127.0.0.1:$LlmPort"
    $env:CHASM_BIND_ADDR = "127.0.0.1:$ChasmPort"
    $deviceCheck = Start-Process -FilePath $llamaExe -ArgumentList '--list-devices' -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $runtime 'devices.stdout.log') -RedirectStandardError (Join-Path $runtime 'devices.stderr.log')
    if (!$deviceCheck.WaitForExit(30000)) { throw 'Таймаут проверки CUDA. Процесс проверки будет завершён.' }
    $deviceText = (Get-Content -Raw (Join-Path $runtime 'devices.stdout.log')) + (Get-Content -Raw (Join-Path $runtime 'devices.stderr.log'))
    if ($deviceCheck.ExitCode -ne 0 -or ($GpuLayers -gt 0 -and $deviceText -notmatch 'CUDA0')) { throw 'llama.cpp не подтвердил CUDA GPU. Проверьте DLL/драйвер. CPU fallback не включён автоматически.' }
    $llamaArgs = @('-m', ('"' + $modelFile + '"'), '--host', '127.0.0.1', '--port', "$LlmPort",
                   '-c', "$ContextSize", '-ngl', "$GpuLayers", '--parallel', '1', '-n', "$MaxTokens",
                   '--jinja', '--reasoning', 'off', '--chat-template-file', ('"' + (Join-Path $PSScriptRoot 'qwen35-chasm.jinja') + '"'))
    $llamaProcess = Start-Process -FilePath $llamaExe -ArgumentList $llamaArgs -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $runtime 'llama.stdout.log') -RedirectStandardError (Join-Path $runtime 'llama.stderr.log')
    [void](Wait-LocalReady "http://127.0.0.1:$LlmPort/health" $llamaProcess 'LLM')
    $chasmProcess = Start-Process -FilePath $chasmExe -WorkingDirectory $runtime -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $runtime 'chasm.stdout.log') -RedirectStandardError (Join-Path $runtime 'chasm.stderr.log')
    $health = Wait-LocalReady "http://127.0.0.1:$ChasmPort/health" $chasmProcess 'Chasm'
    if ($health.ok -ne $true -or [IO.Path]::GetFullPath($health.data_root) -ne $env:CHASM_DATA_ROOT) { throw 'Chasm использует неожиданный data root.' }
    [ordered]@{runtime=$runtime;llama_pid=$llamaProcess.Id;chasm_pid=$chasmProcess.Id;llm_port=$LlmPort;chasm_port=$ChasmPort;gpu_layers=$GpuLayers;context=$ContextSize;max_tokens=$MaxTokens} | ConvertTo-Json | Set-Content -Encoding UTF8 (Join-Path $runtime 'processes.json')
    Write-Host "Runtime: $runtime"
    Write-Host 'LLM и Chasm готовы по /health. Реальная генерация проверяется отдельно.'
    Write-Host "В другом PowerShell: cd '$project'"
    Write-Host 'Задайте MARTINBRIDGE_TOKEN только в окне адаптера, затем:'
    Write-Host "& '$Python' -m martin_ai.chasm_text --runtime-dir '$runtime' --chasm-port $ChasmPort"
    Write-Host 'FNV, STT/TTS и игровые команды отключены. Ctrl+C останавливает только дочерние процессы этого запуска.'
    while (!$chasmProcess.HasExited -and !$llamaProcess.HasExited) { Start-Sleep -Seconds 1 }
    throw 'Один из backend-процессов завершился; см. runtime-логи.'
} finally {
    foreach ($child in @($chasmProcess, $llamaProcess, $deviceCheck)) {
        if ($null -ne $child -and !$child.HasExited) { Stop-Process -Id $child.Id -ErrorAction SilentlyContinue }
    }
    foreach ($key in $keys) { [Environment]::SetEnvironmentVariable($key, $oldEnvironment[$key], 'Process') }
    Pop-Location
}
