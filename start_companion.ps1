# ClawSamaCompanion by SoUL ver 1.0 - manual fallback launcher (normal entry: dist\ClawSamaCompanion\ClawSamaCompanion.exe) (GPT-SoVITS Zundamon + notify_server + Claw Sama VRM Pet)
# Usage: powershell -ExecutionPolicy Bypass -File ".\start_companion.ps1"

$ErrorActionPreference = "Stop"
$comp = $PSScriptRoot
$logDir = Join-Path $comp "logs"
New-Item -ItemType Directory -Force -Path $logDir | Out-Null

$vtuberPy = Join-Path $comp "Open-LLM-VTuber\.venv\Scripts\python.exe"
$gsvDir = Join-Path $comp "GPT-SoVITS"
$gsvPy = Join-Path $gsvDir ".venv\Scripts\python.exe"
$vvExe = Join-Path $comp "voicevox_engine\windows-cpu\run.exe"
$clawDir = Join-Path $comp "claw-sama-win32-x64\package"
$clawExe = Join-Path $clawDir "claw-sama.exe"

function Test-PortListening([int]$Port) {
    return [bool](Get-NetTCPConnection -State Listen -LocalPort $Port -ErrorAction SilentlyContinue)
}

function Wait-Port([int]$Port, [string]$Name, [int]$TimeoutSec = 60) {
    for ($i = 0; $i -lt $TimeoutSec; $i++) {
        if (Test-PortListening $Port) {
            Write-Host "[OK] $Name listening on 127.0.0.1:$Port (${i}s)" -ForegroundColor Green
            return $true
        }
        Start-Sleep -Seconds 1
    }
    Write-Host "[WARN] $Name did not open port $Port within ${TimeoutSec}s" -ForegroundColor Yellow
    return $false
}

# 1. VOICEVOX (50021) - optional once reference WAV is already generated
if (-not (Test-PortListening 50021) -and (Test-Path $vvExe)) {
    Write-Host "[START] VOICEVOX Engine (50021)..."
    Start-Process -FilePath $vvExe -ArgumentList "--host","127.0.0.1","--port","50021" `
        -WorkingDirectory (Split-Path $vvExe) -WindowStyle Hidden | Out-Null
}

# 2. GPT-SoVITS api_v2.py (9880)
if (-not (Test-PortListening 9880)) {
    Write-Host "[START] GPT-SoVITS api_v2.py (9880)..."
    $env:PYTHONUTF8 = "1"
    $env:PYTHONIOENCODING = "utf-8"
    Start-Process -FilePath $gsvPy -ArgumentList "api_v2.py","-a","127.0.0.1","-p","9880" `
        -WorkingDirectory $gsvDir `
        -RedirectStandardOutput (Join-Path $logDir "gpt_sovits_api.out.log") `
        -RedirectStandardError (Join-Path $logDir "gpt_sovits_api.err.log") `
        -WindowStyle Hidden | Out-Null
}

# 3. Claw Sama standalone adapter (18789)
if (-not (Test-PortListening 18789)) {
    Write-Host "[START] claw_sama_adapter.py (18789)..."
    $adapterScript = Join-Path $comp "claw_sama_adapter.py"
    Start-Process -FilePath $vtuberPy -ArgumentList "`"$adapterScript`"" `
        -WorkingDirectory $comp `
        -RedirectStandardOutput (Join-Path $logDir "claw_sama_adapter.out.log") `
        -RedirectStandardError (Join-Path $logDir "claw_sama_adapter.err.log") `
        -WindowStyle Hidden | Out-Null
}

# 4. notify_server.py (18765) - default Zundamon GPT-SoVITS + Claw Sama lip-sync bridge + local Ollama idle mode
if (-not (Test-PortListening 18765)) {
    Write-Host "[START] notify_server.py (18765)..."
    $notifyScript = Join-Path $comp "notify_server.py"
    Start-Process -FilePath $vtuberPy -ArgumentList "`"$notifyScript`"" `
        -WorkingDirectory $comp `
        -RedirectStandardOutput (Join-Path $logDir "notify_server.out.log") `
        -RedirectStandardError (Join-Path $logDir "notify_server.err.log") `
        -WindowStyle Hidden | Out-Null
}

Wait-Port 9880 "GPT-SoVITS" 60 | Out-Null
Wait-Port 18789 "Claw Sama Adapter" 20 | Out-Null
Wait-Port 18765 "Notify Server" 20 | Out-Null

# 5. mic_hotkey_bridge.py (18766 single-instance lock) - Ctrl+Alt+M toggle ASR bridge
if (-not (Test-PortListening 18766)) {
    Write-Host "[START] mic_hotkey_bridge.py (Ctrl+Alt+M -> /asr)..."
    $micScript = Join-Path $comp "mic_hotkey_bridge.py"
    Start-Process -FilePath $vtuberPy -ArgumentList "`"$micScript`"" `
        -WorkingDirectory $comp `
        -RedirectStandardOutput (Join-Path $logDir "mic_hotkey_bridge.out.log") `
        -RedirectStandardError (Join-Path $logDir "mic_hotkey_bridge.err.log") `
        -WindowStyle Hidden | Out-Null
}

# 6. Claw Sama VRM Desktop Pet GUI (WebView2 autoplay enabled)
if (-not (Get-Process -Name "claw-sama" -ErrorAction SilentlyContinue)) {
    Write-Host "[START] claw-sama.exe VRM desktop pet..."
    $env:WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS = "--autoplay-policy=no-user-gesture-required"
    Start-Process -FilePath $clawExe -WorkingDirectory $clawDir | Out-Null
    Start-Sleep -Seconds 3
} else {
    Write-Host "[OK] claw-sama.exe is already running" -ForegroundColor Green
}

Write-Host "`n=== Health Summary ==="
curl.exe -sS --max-time 5 "http://127.0.0.1:18765/health"
Write-Host ""
Write-Host "`n=== Test Example ==="
Write-Host 'curl.exe -X POST "http://127.0.0.1:18765/notify" -H "Content-Type: application/json" -d "{\"text\":\"대표님, 립싱크 테스트입니다\"}"'
