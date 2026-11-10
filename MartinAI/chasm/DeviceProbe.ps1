# CUDA device probe shared by Start-ChasmText.ps1 and regression tests.
# Windows PowerShell 5.1 cannot read ExitCode from a Process returned by
# Start-Process -PassThru with file redirection: the property stays $null
# even after WaitForExit, so $null -ne 0 produced a false CUDA error.
# System.Diagnostics.Process.Start keeps a real exit code on both 5.1 and 7.

function Invoke-DeviceProbe {
    param(
        [Parameter(Mandatory = $true)][string]$FilePath,
        [string[]]$ArgumentList = @(),
        [Parameter(Mandatory = $true)][string]$LogDirectory,
        [int]$TimeoutMs = 30000
    )
    $resolved = $FilePath
    if (!(Test-Path -LiteralPath $FilePath)) {
        $command = Get-Command $FilePath -ErrorAction SilentlyContinue
        if ($null -eq $command) { throw ('Проба устройств: файл не найден: ' + $FilePath) }
        $resolved = $command.Source
    }
    if (!(Test-Path -LiteralPath $LogDirectory)) { [void](New-Item -ItemType Directory -Path $LogDirectory -Force) }
    $psi = New-Object System.Diagnostics.ProcessStartInfo
    $psi.FileName = $resolved
    if ($ArgumentList.Count -gt 0) {
        $psi.Arguments = ($ArgumentList | ForEach-Object {
            if ($_ -match '[\s"]') { '"' + ($_ -replace '"', '\"') + '"' } else { $_ }
        }) -join ' '
    }
    $psi.UseShellExecute = $false
    $psi.CreateNoWindow = $true
    $psi.RedirectStandardOutput = $true
    $psi.RedirectStandardError = $true
    $proc = [System.Diagnostics.Process]::Start($psi)
    try {
        # Read both pipes before touching ExitCode so a full buffer cannot deadlock.
        $stdout = $proc.StandardOutput.ReadToEndAsync()
        $stderr = $proc.StandardError.ReadToEndAsync()
        if (!$proc.WaitForExit($TimeoutMs)) {
            throw 'Таймаут проверки CUDA. Процесс проверки будет завершён.'
        }
        $proc.WaitForExit()
        $out = [string]$stdout.Result
        $err = [string]$stderr.Result
        Set-Content -LiteralPath (Join-Path $LogDirectory 'devices.stdout.log') -Value $out -Encoding UTF8
        Set-Content -LiteralPath (Join-Path $LogDirectory 'devices.stderr.log') -Value $err -Encoding UTF8
        if ($null -eq $proc.ExitCode) {
            throw 'Проба устройств: не удалось получить код завершения процесса.'
        }
        return @{ ExitCode = $proc.ExitCode; Text = ($out + $err) }
    } finally {
        if (!$proc.HasExited) { Stop-Process -Id $proc.Id -ErrorAction SilentlyContinue }
        $proc.Dispose()
    }
}
