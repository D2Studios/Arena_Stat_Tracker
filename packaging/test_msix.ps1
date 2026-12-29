# Install the Store package for real on a throwaway Windows build machine and check that it runs.
# It signs a copy with a temporary certificate, so only run it on CI: it needs admin rights and
# trusts that certificate machine-wide. The .msix that goes to the Store stays unsigned.
$ErrorActionPreference = "Stop"
if (-not $env:CI) { throw "Only for the build machine: this trusts a temporary certificate." }
Set-Location (Split-Path $PSScriptRoot -Parent)
$msix = Get-Item packaging\Output\*.msix | Select-Object -First 1
$copy = Join-Path $env:RUNNER_TEMP "store-test.msix"
Copy-Item $msix.FullName $copy -Force
[xml]$manifest = Get-Content packaging\msix\AppxManifest.xml -Raw
$publisher = $manifest.Package.Identity.Publisher
$name = $manifest.Package.Identity.Name

$cert = New-SelfSignedCertificate -Type Custom -Subject $publisher -KeyUsage DigitalSignature `
    -CertStoreLocation Cert:\CurrentUser\My -TextExtension @("2.5.29.37={text}1.3.6.1.5.5.7.3.3", "2.5.29.19={text}")
$cer = Join-Path $env:RUNNER_TEMP "store-test.cer"
Export-Certificate -Cert $cert -FilePath $cer | Out-Null
Import-Certificate -FilePath $cer -CertStoreLocation Cert:\LocalMachine\TrustedPeople | Out-Null
$signtool = Get-ChildItem "${env:ProgramFiles(x86)}\Windows Kits\10\bin\*\x64\signtool.exe" |
    Sort-Object FullName -Descending | Select-Object -First 1
& $signtool.FullName sign /fd SHA256 /sha1 $cert.Thumbprint $copy
if ($LASTEXITCODE -ne 0) { throw "signtool failed" }

# Stats left by the regular installer, which the Store version should copy and leave alone.
$regular = Join-Path $env:LOCALAPPDATA "ArenaStatTracker"
New-Item -ItemType Directory "$regular\tracker" -Force | Out-Null
Set-Content "$regular\tracker\deck_styles.json" '{"Test deck": "control"}'
$before = @(Get-ChildItem $regular -Recurse -File).Count

Get-Process ArenaStatTracker -ErrorAction SilentlyContinue | Stop-Process -Force     # left by an earlier check
$asked = 0
Add-AppxPackage $copy
$pkg = Get-AppxPackage $name
if (-not $pkg) { throw "the package didn't install" }
Write-Host "Installed $($pkg.PackageFullName)"
$data = Join-Path $env:LOCALAPPDATA "Packages\$($pkg.PackageFamilyName)\LocalState\ArenaStatTracker"
$page = "$data\tracker\dashboard.html"

Start-Process explorer.exe "shell:AppsFolder\$($pkg.PackageFamilyName)!ArenaStatTracker"
for ($i = 0; $i -lt 60 -and -not (Test-Path $page); $i++) { Start-Sleep 1 }
$running = @(Get-Process ArenaStatTracker -ErrorAction SilentlyContinue)
Write-Host "Processes: $($running.Count)"
if (Test-Path $data) { Get-ChildItem $data -Recurse -File | ForEach-Object { Write-Host "  $($_.FullName) $($_.Length)" } }
Get-Content "$data\tracker.log", "$data\watch.log" -ErrorAction SilentlyContinue
for ($i = 0; $i -lt 50 -and -not (Select-String -Path "$data\tracker.log" -Pattern "window: " -Quiet -ErrorAction SilentlyContinue); $i++) { Start-Sleep 1 }
Get-Content "$data\tracker.log" -ErrorAction SilentlyContinue
if (-not (Select-String -Path "$data\tracker.log" -Pattern "window: the stats page is up in the app" -Quiet -ErrorAction SilentlyContinue)) { throw "the stats page didn't come up in the app's window" }
$running = @(Get-Process ArenaStatTracker -ErrorAction SilentlyContinue)
if ($running.Count -lt 2) { throw "expected the window and its watcher to be running" }
if (-not (Test-Path $page)) { throw "other programs can't see the stats page at $page" }
if (-not (Test-Path "$data\tracker\deck_styles.json")) { throw "the regular version's stats weren't copied" }
if (@(Get-ChildItem $regular -Recurse -File).Count -ne $before) { throw "the regular version's folder changed" }
# "Start with Windows" in Settings, as the installed package.
foreach ($want in "state", "on", "off") {
    Invoke-CommandInDesktopPackage -PackageFamilyName $pkg.PackageFamilyName -AppId ArenaStatTracker `
        -Command "$($pkg.InstallLocation)\ArenaStatTracker\ArenaStatTracker.exe" -Args "--startup $want"
    $expect = if ($want -eq "on") { "on" } else { "off" }
    $said = @()
    for ($i = 0; $i -lt 20; $i++) {
        $said = @(Select-String -Path "$data\tracker.log" -Pattern "^startup is (\w*)" | ForEach-Object { $_.Matches[0].Groups[1].Value })
        if ($said.Count -gt $asked) { break }
        Start-Sleep 1
    }
    if ($said.Count -le $asked -or $said[-1] -ne $expect) { Get-Content "$data\tracker.log"; throw "startup switch: asked $want, got '$($said -join ', ')'" }
    $asked = $said.Count
}
# An update while the app is running: Windows either refuses and leaves the app alone, or closes all of it.
$makeappx = Join-Path $signtool.DirectoryName "makeappx.exe"
$stage = "packaging\msix-stage"
$text = Get-Content "$stage\AppxManifest.xml" -Raw
[IO.File]::WriteAllText((Join-Path $PWD "$stage\AppxManifest.xml"), $text.Replace("Version=""$($pkg.Version)""", 'Version="99.0.0.0"'))
$next = Join-Path $env:RUNNER_TEMP "store-test-next.msix"
& $makeappx pack /d $stage /p $next /o | Out-Null
[IO.File]::WriteAllText((Join-Path $PWD "$stage\AppxManifest.xml"), $text)
& $signtool.FullName sign /fd SHA256 /sha1 $cert.Thumbprint $next
if ($LASTEXITCODE -ne 0) { throw "the test update couldn't be made" }
$old = @(Get-Process ArenaStatTracker -ErrorAction SilentlyContinue).Id
if ($old.Count -lt 2) { throw "the app isn't running, so the update test means nothing" }
$refused = ""
try { Add-AppxPackage $next } catch { $refused = $_.Exception.Message }
if (-not $refused) { Write-Host "Update while running: installed" }
else {
    if ($refused -notmatch "0x80073D02") { throw "the update failed for another reason: $refused" }
    $now = @(Get-Process ArenaStatTracker -ErrorAction SilentlyContinue).Id
    if ($old | Where-Object { $now -notcontains $_ }) { throw "a refused update stopped the app" }
    Write-Host "Update while running: refused (in use), the app keeps running"
    Add-AppxPackage $next -ForceApplicationShutdown
    Write-Host "Update that may close the app: installed"
}
$pkg = Get-AppxPackage $name
if ("$($pkg.Version)" -ne "99.0.0.0") { throw "still on $($pkg.Version) after the update" }
if (-not (Test-Path $page)) { throw "the update lost the stats" }
$running = @(Get-Process ArenaStatTracker -ErrorAction SilentlyContinue)
if ($running | Where-Object { $old -contains $_.Id }) { throw "the old copy is still running after the update" }
$running | Stop-Process -Force
Start-Sleep 2
Remove-AppxPackage $pkg.PackageFullName
if (Test-Path $page) { Write-Host "Note: the data folder is still there after uninstall" } else { Write-Host "Uninstall removed the app's data" }
Write-Host "Store package test passed"
