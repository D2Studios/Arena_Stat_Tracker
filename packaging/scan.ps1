# Scan the test installer and the app with Microsoft Defender on the build machine. A clean result here isn't a
# promise: a PC with cloud checks on can still flag a new, unsigned file.
$ErrorActionPreference = "Stop"
if (-not $env:CI) { throw "Only for the build machine." }
Set-Location (Split-Path $PSScriptRoot -Parent)
$mp = Get-ChildItem "$env:ProgramData\Microsoft\Windows Defender\Platform\*\MpCmdRun.exe", "$env:ProgramFiles\Windows Defender\MpCmdRun.exe" `
    -ErrorAction SilentlyContinue | Sort-Object FullName -Descending | Select-Object -First 1
if (-not $mp) { throw "Microsoft Defender isn't on this machine, so nothing was scanned" }
& $mp.FullName -SignatureUpdate | Out-Host
Get-MpComputerStatus | Select-Object AMServiceEnabled, AntivirusEnabled, AntivirusSignatureVersion, AntivirusSignatureLastUpdated | Format-List | Out-Host
Get-MpPreference | Select-Object MAPSReporting, CloudBlockLevel, SubmitSamplesConsent | Format-List | Out-Host
# Prove that the scan can find something: EICAR is the harmless test text every scanner flags.
$eicar = Join-Path $env:RUNNER_TEMP "eicar-check.txt"
[IO.File]::WriteAllText($eicar, ('X5O!P%@AP[4\PZX54(P^)7CC)7}$' + 'EICAR-STANDARD-ANTIVIRUS-TEST-FILE!$H+H*'))
function Scan($path) {
    $out = & $mp.FullName -Scan -ScanType 3 -File $path -DisableRemediation 2>&1 | Out-String
    Write-Host "== $path (code $LASTEXITCODE)`n$out"
    return ($out -match "found no threats")
}
if (Scan $eicar) { throw "the scan doesn't find the test file, so it proves nothing" }
$flagged = @(Get-ChildItem packaging\Output\*.exe, packaging\dist\ArenaStatTracker\ArenaStatTracker.exe | Where-Object { -not (Scan $_.FullName) })
if ($flagged) { throw "Defender flags: $($flagged.Name -join ', ')" }
Write-Host "Defender scan clean"
exit 0
