param(
    [ValidateSet('install', 'start', 'status', 'disable', 'show', 'hide')]
    [string]$Action = 'status'
)
$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$runtime = Join-Path $projectRoot 'private\startup'
$launcher = Join-Path $projectRoot 'scripts\launch-fun001-stack.vbs'
$startupEntry = Join-Path ([Environment]::GetFolderPath('Startup')) 'launch-fun001-stack.vbs'
if ($Action -eq 'show' -or $Action -eq 'hide') {
    $statePath = Join-Path $runtime 'control.json'
    if (-not (Test-Path -LiteralPath $statePath)) { throw 'Start the control component first.' }
    $controlState = Get-Content -Raw -LiteralPath $statePath | ConvertFrom-Json
    $supervisor = Get-Process -Id $controlState.supervisor_pid -ErrorAction SilentlyContinue
    if (-not $supervisor -or $supervisor.StartTime.ToUniversalTime() -ne ([datetime]$controlState.supervisor_started).ToUniversalTime()) {
        throw 'The recorded control supervisor is no longer running.'
    }
    if (-not ('Fun001ConsoleWindow' -as [type])) {
        Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class Fun001ConsoleWindow {
    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    public static extern IntPtr FindWindow(IntPtr className, string title);
    [DllImport("user32.dll")]
    public static extern uint GetWindowThreadProcessId(IntPtr window, out uint processId);
    [DllImport("user32.dll")]
    public static extern bool ShowWindowAsync(IntPtr window, int command);
    [DllImport("user32.dll")]
    public static extern bool IsWindowVisible(IntPtr window);
}
'@
    }
    $window = [Fun001ConsoleWindow]::FindWindow([IntPtr]::Zero, 'FUNF owner console')
    [uint32]$windowProcessId = 0
    [void][Fun001ConsoleWindow]::GetWindowThreadProcessId($window, [ref]$windowProcessId)
    if ($window -eq [IntPtr]::Zero -or $windowProcessId -ne $supervisor.Id) {
        throw 'The control console window could not be verified.'
    }
    $windowCommand = if ($Action -eq 'show') { 5 } else { 0 }
    if (-not [Fun001ConsoleWindow]::ShowWindowAsync($window, $windowCommand)) {
        throw 'Cannot change control console visibility.'
    }
    $expectedVisible = $Action -eq 'show'
    for ($attempt = 0; $attempt -lt 20; $attempt++) {
        if ([Fun001ConsoleWindow]::IsWindowVisible($window) -eq $expectedVisible) {
            @{ ControlSupervisorPid = $supervisor.Id; ConsoleVisible = $expectedVisible } | ConvertTo-Json -Compress
            exit 0
        }
        Start-Sleep -Milliseconds 50
    }
    throw 'Control console visibility did not reach the requested state.'
}
if ($Action -eq 'disable') {
    if (Test-Path -LiteralPath $startupEntry) {
        if ((Get-Content -Raw -LiteralPath $startupEntry) -notmatch 'FUN001 automatic startup') {
            throw 'Startup entry ownership could not be verified.'
        }
        Remove-Item -LiteralPath $startupEntry
    }
    Write-Host 'FUNF login startup disabled. Running components can finish in this login session.'
    exit 0
}
if ($Action -eq 'install') {
    $python = Join-Path $projectRoot '.venv\Scripts\python.exe'
    Push-Location $projectRoot
    try {
        $prepareDirectory = @'
import sys
from pathlib import Path
sys.path.insert(0, 'src')
from local_runtime import secure_directory
secure_directory(Path('private/startup'))
'@
        & $python -B -c $prepareDirectory
        if ($LASTEXITCODE -ne 0) { throw 'Cannot secure startup runtime directory.' }
    } finally { Pop-Location }
    if (Test-Path -LiteralPath $startupEntry) {
        if ((Get-Content -Raw -LiteralPath $startupEntry) -notmatch 'FUN001 automatic startup') {
            throw 'A different startup entry already uses this name.'
        }
    }
    $installedLauncher = (Get-Content -Raw -LiteralPath $launcher).Replace(
        'root = ""', ('root = "' + $projectRoot.Replace('"', '""') + '"'))
    Set-Content -LiteralPath $startupEntry -Value $installedLauncher -Encoding Unicode
    Write-Host 'FUNF login startup installed.'
}
if ($Action -eq 'install' -or $Action -eq 'start') {
    Start-Process -FilePath 'wscript.exe' -ArgumentList ('"' + $launcher + '"') -WindowStyle Hidden
    Write-Host 'FUNF component launch requested.'
    exit 0
}
foreach ($component in @('control', 'gateway', 'tunnel')) {
    $statePath = Join-Path $runtime "$component.json"
    $running = $false
    if (Test-Path -LiteralPath $statePath) {
        $state = Get-Content -Raw -LiteralPath $statePath | ConvertFrom-Json
        $supervisor = Get-Process -Id $state.supervisor_pid -ErrorAction SilentlyContinue
        $running = $supervisor -and $supervisor.StartTime.ToUniversalTime() -eq ([datetime]$state.supervisor_started).ToUniversalTime()
    }
    $configured = switch ($component) {
        'control' { Test-Path -LiteralPath (Join-Path $projectRoot 'private\device\binding.json') }
        'gateway' { Test-Path -LiteralPath (Join-Path $projectRoot 'private\http-mcp\.env') }
        'tunnel' { Test-Path -LiteralPath (Join-Path $projectRoot 'private\tunnel.json') }
    }
    [PSCustomObject]@{ Component = $component; Configured = [bool]$configured; SupervisorRunning = [bool]$running }
}
