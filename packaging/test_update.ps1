# Update an older Store version to this one on a throwaway Windows build machine, and check that every
# game is still there. Then install this version on a PC that never had the app.
#   packaging\test_update.ps1 -Old <checkout of the older version> -New <this version's .msix>
# Like test_msix.ps1 it trusts a temporary certificate, so only run it on CI.
param([string]$Old, [string]$New)
$ErrorActionPreference = "Stop"
if (-not $env:CI) { throw "Only for the build machine: this trusts a temporary certificate." }
$root = Split-Path $PSScriptRoot -Parent
$New = (Resolve-Path $New).Path
Set-Location $Old

# The older version's app and package, from its own code. PyInstaller's ready-made starter is fine for a test.
python -m pip install -q "pyinstaller>=6.11,<7" .
if ($LASTEXITCODE) { throw "pip failed" }
python -m PyInstaller --noconfirm --clean --windowed --noupx --name ArenaStatTracker --icon packaging\app.ico `
    --collect-submodules arena_stat_tracker --collect-data arena_stat_tracker --add-data "packaging\app.ico;." `
    --distpath packaging\dist --workpath packaging\build packaging\tracker_entry.py 2>&1 | Select-Object -Last 3
.\packaging\build_msix.ps1 | Select-Object -Last 1
$oldMsix = (Get-Item packaging\Output\*.msix | Select-Object -First 1).FullName
Set-Location $root

[xml]$manifest = Get-Content packaging\msix\AppxManifest.xml -Raw
$name = $manifest.Package.Identity.Name
$cert = New-SelfSignedCertificate -Type Custom -Subject $manifest.Package.Identity.Publisher -KeyUsage DigitalSignature `
    -CertStoreLocation Cert:\CurrentUser\My -TextExtension @("2.5.29.37={text}1.3.6.1.5.5.7.3.3", "2.5.29.19={text}")
$cer = Join-Path $env:RUNNER_TEMP "update-test.cer"
Export-Certificate -Cert $cert -FilePath $cer | Out-Null
Import-Certificate -FilePath $cer -CertStoreLocation Cert:\LocalMachine\TrustedPeople | Out-Null
$signtool = Get-ChildItem "${env:ProgramFiles(x86)}\Windows Kits\10\bin\*\x64\signtool.exe" | Sort-Object FullName -Descending | Select-Object -First 1
$a, $b = (Join-Path $env:RUNNER_TEMP "old.msix"), (Join-Path $env:RUNNER_TEMP "new.msix")
Copy-Item $oldMsix $a -Force; Copy-Item $New $b -Force
foreach ($f in $a, $b) { & $signtool.FullName sign /fd SHA256 /sha1 $cert.Thumbprint $f; if ($LASTEXITCODE) { throw "signtool failed" } }

function Wait-For([scriptblock]$ok, [int]$seconds, [string]$what) {
    for ($i = 0; $i -lt $seconds; $i++) { if (& $ok) { return }; Start-Sleep 1 }
    if ($script:data) { Get-ChildItem $data -Recurse -File -ErrorAction SilentlyContinue | ForEach-Object { Write-Host "  $($_.FullName) $($_.Length)" }
        Get-Content "$data\*.log" -Tail 40 -ErrorAction SilentlyContinue }
    throw $what
}
function Open-App {
    $pkg = Get-AppxPackage $name
    $script:data = Join-Path $env:LOCALAPPDATA "Packages\$($pkg.PackageFamilyName)\LocalState\ArenaStatTracker"
    Start-Process explorer.exe "shell:AppsFolder\$($pkg.PackageFamilyName)!ArenaStatTracker"
    Wait-For { @(Get-Process ArenaStatTracker -ErrorAction SilentlyContinue).Count -ge 2 } 60 "$($pkg.Version) didn't start"
    Write-Host "Running $($pkg.Version)"
}
function Close-App { Get-Process ArenaStatTracker -ErrorAction SilentlyContinue | Stop-Process -Force; Start-Sleep 2 }
# What's saved for each game, from the database the stats come from.
function Games {
    if (-not (Test-Path "$data\tracker\games.db")) { return "" }
    (python -c "import sqlite3,sys;print(sorted(sqlite3.connect(sys.argv[1]).execute('SELECT match_id,game_number,started_ms,result,opponent,deck_name,deck_hash,turns,kept_lands FROM games')))" "$data\tracker\games.db") -join "`n"
}

# Two made-up games, played with the older version.
$arena = Join-Path $env:USERPROFILE "AppData\LocalLow\Wizards Of The Coast\MTGA"
New-Item -ItemType Directory $arena -Force | Out-Null
$make = @"
import sys, time
sys.path.insert(0, 'tests')
from synthetic_log import MATCH, build
for n, name in ((5, 'Player-prev.log'), (2, 'Player.log')):
    text = ''.join(build()).replace('18000000', str(int(time.time()) - n * 3600)[:8]).replace(MATCH, MATCH[:-1] + str(n))
    open(sys.argv[1] + '/' + name, 'w', encoding='utf-8').write(text)
"@
Add-AppxPackage $a
$make | python - $arena
if ($LASTEXITCODE) { throw "the made-up games weren't written" }
Open-App
Wait-For { (Games) -match "0002.*0005" } 90 "the older version didn't save both games"
Start-Sleep 5
Set-Content "$data\tracker\deck_styles.json" '{"Test deck": "control"}'
Close-App
$before = Games
Write-Host "Saved by the older version: $before"

Remove-Item "$arena\*" -Force           # from here on the games can only come from what was saved
Add-AppxPackage $b
Open-App
Wait-For { Select-String -Path "$data\tracker.log" -Pattern "the stats page is up in the app" -Quiet -ErrorAction SilentlyContinue } 180 "the stats page didn't come up"
$after = Games
if ($after -ne $before) { throw "the games changed: $after" }
if ((Get-Content "$data\tracker\deck_styles.json" -Raw) -notmatch "Test deck") { throw "the deck styles are gone" }
if ((Get-Content "$data\tracker\dashboard.html" -Raw) -notmatch 'id="matchlist"') { throw "the stats page shows no matches" }
Write-Host "Updated: every game is still there"
Select-String -Path "$data\tracker.log" -Pattern "window: " | ForEach-Object { Write-Host $_.Line }

Close-App
Get-AppxPackage $name | Remove-AppxPackage
if (Test-Path $data) { throw "the older data is still there, so the new user test means nothing" }
Remove-Item $arena -Recurse -Force
Add-AppxPackage $b
Open-App
Wait-For { Select-String -Path "$data\tracker.log" -Pattern "the stats page is up in the app" -Quiet -ErrorAction SilentlyContinue } 90 "a new user sees no stats page"
if ((Games) -ne "[]") { throw "a new user has games: $(Games)" }
if ((Get-Content "$data\tracker\dashboard.html" -Raw) -notmatch "To get started") { throw "a new user sees no first steps" }
if (Select-String -Path "$data\*.log" -Pattern "Traceback" -Quiet) { Get-Content "$data\*.log"; throw "errors in the log" }
Close-App
Get-AppxPackage $name | Remove-AppxPackage
Write-Host "Update test passed"
