param(
    [string]$Python = 'D:\Projects\Offline-Companions-Reborn\MartinVoice\.venv\Scripts\python.exe',
    [string]$Tools = 'D:\Projects\Offline-Companions-Reborn\TASK CHASM-BRIDGE-01\MartinAI\.runtime-tools',
    [ValidateRange(1024,65535)][int]$BridgePort = 8765,
    [ValidateRange(1024,65535)][int]$ChasmPort = 7342,
    [ValidateRange(1024,65535)][int]$LlmPort = 5002,
    [ValidateRange(0,999)][int]$GpuLayers = 99,
    [switch]$ContinueHistory,
    [switch]$NewConversation,
    [switch]$EnableJournaling,
    [switch]$DisableMemory,
    [switch]$AcknowledgeReflection
)
$ErrorActionPreference = 'Stop'
$project = Split-Path $PSScriptRoot -Parent
if (!(Test-Path -LiteralPath $Python -PathType Leaf)) { throw 'Python not found. No packages will be installed.' }
if (!(Test-Path -LiteralPath $Tools -PathType Container)) { throw 'Approved runtime-tools not found. No downloads will run.' }
if (!$env:MARTINBRIDGE_TOKEN) { throw 'Set MARTINBRIDGE_TOKEN in this window. Token is never written to files.' }
if ($ContinueHistory -and $NewConversation) { throw 'Choose ContinueHistory OR NewConversation.' }
$previousPath = $env:PYTHONPATH
$previousEncoding = $env:PYTHONIOENCODING
Push-Location $project
try {
    $env:PYTHONPATH = $project
    $env:PYTHONIOENCODING = 'utf-8'
    $arguments = @('-m', 'martin_ai.chasm_memory_a4', '--tools', $Tools,
        '--bridge-port', "$BridgePort", '--chasm-port', "$ChasmPort", '--llm-port', "$LlmPort", '--gpu-layers', "$GpuLayers")
    if ($ContinueHistory) { $arguments += '--continue-history' }
    if ($NewConversation) { $arguments += '--new-conversation' }
    if ($EnableJournaling) { $arguments += '--enable-journaling' }
    if ($DisableMemory) { $arguments += '--disable-memory' }
    if ($AcknowledgeReflection) { $arguments += '--acknowledge-reflection' }
    & $Python @arguments
    if ($LASTEXITCODE -ne 0) { throw 'A4 stopped safely. See the diagnostic above; no data was reset.' }
} finally {
    $env:PYTHONPATH = $previousPath
    $env:PYTHONIOENCODING = $previousEncoding
    Pop-Location
}
