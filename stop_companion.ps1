# Clean shutdown script for ClawSamaCompanion by SoUL ver 1.0 (single-entry stack)
param(
    [switch]$SkipLauncher,
    [switch]$IncludeVoicevox
)

Write-Host "[STOP] Stopping Claw Sama Companion..."

# 1. Claw Sama VRM Pet GUI (Electron shell or prebuilt Tauri)
Get-Process -Name "claw-sama" -ErrorAction SilentlyContinue | ForEach-Object {
    Write-Host "  Stopping claw-sama.exe (PID $($_.Id))"
    Stop-Process -Id $_.Id -Force -ErrorAction SilentlyContinue
}
Get-CimInstance Win32_Process -Filter "Name='electron.exe'" -ErrorAction SilentlyContinue | ForEach-Object {
    if ($_.CommandLine -match "electron-shell") {
        Write-Host "  Stopping Claw Sama Electron (PID $($_.ProcessId))"
        Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue
    }
}

# 2. Python daemons (strictly matched by script name)
$patterns = @("notify_server\.py", "claw_sama_adapter\.py", "api_v2\.py", "mic_hotkey_bridge\.py")
Get-CimInstance Win32_Process | Where-Object { $_.Name -in @("python.exe","pythonw.exe") } -ErrorAction SilentlyContinue | ForEach-Object {
    foreach ($pat in $patterns) {
        if ($_.CommandLine -match $pat) {
            Write-Host "  Stopping $pat (PID $($_.ProcessId))"
            Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue
            break
        }
    }
}

# 3. Optional VOICEVOX Engine
if ($IncludeVoicevox) {
    Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match "voicevox_engine.*run\.exe" } | ForEach-Object {
        Write-Host "  Stopping VOICEVOX (PID $($_.ProcessId))"
        Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue
    }
}

# 4. Tray launcher itself (unless invoked by the launcher)
if (-not $SkipLauncher) {
    Get-Process -Name "ClawSamaCompanion" -ErrorAction SilentlyContinue | ForEach-Object {
        Write-Host "  Stopping ClawSamaCompanion.exe (PID $($_.Id))"
        Stop-Process -Id $_.Id -Force -ErrorAction SilentlyContinue
    }
}

Write-Host "[OK] Done." -ForegroundColor Green
