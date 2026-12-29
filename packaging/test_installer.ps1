# Install over a running copy, with only its icon by the clock, on a throwaway Windows build machine.
param([int]$Rounds = 1)
$ErrorActionPreference = "Stop"
if (-not $env:CI) { throw "Only for the build machine: this installs, updates and removes the app." }
Set-Location (Split-Path $PSScriptRoot -Parent)
$setup = Get-Item packaging\Output\ArenaStatTracker-Setup-*.exe | Select-Object -First 1
$app = Join-Path $env:LOCALAPPDATA "Programs\Arena Stat Tracker"
$env:ARENA_STATS_DATA_DIR = Join-Path $env:RUNNER_TEMP "installer-test"
$log = Join-Path $env:RUNNER_TEMP "setup.log"

function Mine { @(Get-Process ArenaStatTracker -ErrorAction SilentlyContinue | Where-Object { $_.Path -like "$app\*" }) }
function Wait-For([scriptblock]$ok, [int]$seconds, [string]$what) {
    for ($i = 0; $i -lt $seconds; $i++) { if (& $ok) { return }; Start-Sleep 1 }
    Get-Content $log -Tail 25 -ErrorAction SilentlyContinue
    Get-CimInstance Win32_Process | Where-Object { $_.Name -match "ArenaStat|webview2|WerFault" } |
        ForEach-Object { Write-Host "  $($_.ProcessId) (from $($_.ParentProcessId)) $($_.CreationDate) $($_.Name) $("$($_.CommandLine)".Substring(0, [Math]::Min(150, "$($_.CommandLine)".Length)))" }
    Get-Content "$env:ARENA_STATS_DATA_DIR\*.log" -Tail 80 -ErrorAction SilentlyContinue
    Get-WinEvent -FilterHashtable @{LogName='Application'; StartTime=(Get-Date).AddMinutes(-5)} -ErrorAction SilentlyContinue |
        Where-Object { $_.Message -match "ArenaStat" } | Select-Object -First 5 | ForEach-Object { Write-Host $_.TimeCreated $_.Message }
    throw $what
}
function Install {
    $p = Start-Process $setup.FullName "/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /LOG=""$log""" -PassThru
    if (-not $p.WaitForExit(120000)) { Get-Content $log -Tail 60; throw "the installer hangs" }
    if ($p.ExitCode) { Get-Content $log -Tail 60; throw "the installer stopped with code $($p.ExitCode)" }
}

Install                                         # opens the app when it's done
Wait-For { (Mine).Count -ge 2 } 60 "the app and its watcher didn't start"
for ($round = 1; $round -le $Rounds; $round++) {
Mine | Stop-Process -Force
Wait-For { (Mine).Count -eq 0 } 20 "the first copy didn't stop"
Remove-Item (Join-Path $env:ARENA_STATS_DATA_DIR "tracker.log") -ErrorAction SilentlyContinue
Start-Process "$app\ArenaStatTracker.exe" "--minimized"
$said = Join-Path $env:ARENA_STATS_DATA_DIR "tracker.log"
Wait-For { (Mine).Count -ge 2 } 60 "the hidden copy didn't start"
Wait-For { Select-String -Path $said -Pattern "the stats page is up" -Quiet -ErrorAction SilentlyContinue } 60 "the page didn't come up"
Start-Sleep 5                                   # time to hide behind the icon
$old = Mine
if ($old | Where-Object { $_.MainWindowHandle -ne 0 }) { throw "the copy isn't hidden" }
Write-Host "Running behind the icon: $($old.Id -join ', ')"

$start = Get-Date
Install
Write-Host "Installed over it in $([int]((Get-Date) - $start).TotalSeconds) s"
$left = @(Mine | Where-Object { $old.Id -contains $_.Id })
if ($left) { throw "the old copy is still running" }
# About 1 time in 40 Windows still holds a file that was just installed, and the app shows a box titled
# "Error": Failed to load Python DLL (in use by another process). Opening it again has to work.
for ($i = 0; $i -lt 20 -and (Mine).Count -lt 2; $i++) {
    if ($box = Mine | Where-Object { $_.MainWindowTitle -eq "Error" }) {
        Write-Host "Windows still held a new file: opening the app again"
        $box | Stop-Process -Force
        Start-Process "$app\ArenaStatTracker.exe"
        break
    }
    Start-Sleep 1
}
Wait-For { (Mine).Count -ge 2 } 60 "the new copy didn't open"
}

$p = Start-Process "$app\unins000.exe" "/VERYSILENT /SUPPRESSMSGBOXES /NORESTART" -PassThru
$p.WaitForExit(120000) | Out-Null
Wait-For { -not (Test-Path "$app\ArenaStatTracker.exe") } 60 "uninstalling left the app behind"
if (Mine) { throw "uninstalling left it running" }
Write-Host "Installer test passed"
