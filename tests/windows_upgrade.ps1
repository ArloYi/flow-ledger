# Run only on the disposable Windows CI runner. The old installer and synthetic
# ledger live on the runner and never enter dist/.
$ErrorActionPreference = 'Stop'
if ($env:GITHUB_ACTIONS -ne 'true' -or $env:RUNNER_OS -ne 'Windows') { throw 'Windows CI only' }
$version = (Get-Content 'platforms/windows/VERSION' -Raw).Trim()
$prefix = "FlowLedger-$version-Windows-x64"
$installer = (Resolve-Path "dist/$prefix-Setup.exe").Path
$dir = Join-Path $env:LOCALAPPDATA 'Programs/FlowLedger'
$data = Join-Path $env:LOCALAPPDATA 'FlowLedger'
$app = Join-Path $dir 'FlowLedger.exe'
$key = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\FlowLedger'
if ((Test-Path $dir) -or (Test-Path $data) -or (Test-Path $key)) { throw 'Refusing a pre-existing installation' }
function Run-Checked([string]$file, [string[]]$options) {
    $process = Start-Process -FilePath $file -ArgumentList $options -PassThru
    if (-not $process.WaitForExit(60000)) { throw 'Application test timed out' }
    if ($process.ExitCode -ne 0) { throw "Application exited with code $($process.ExitCode)" }
}
function Check-Installed([string]$expected) {
    if (-not (Test-Path $app)) { throw 'Missing executable' }
    if ((Get-ItemPropertyValue $key DisplayVersion) -ne $expected) { throw 'Version registry mismatch' }
    if ((Get-Content "$dir/.flow-ledger-install" -Raw).Trim() -ne "FlowLedger $expected") { throw 'Version marker mismatch' }
    foreach ($dest in @('DesktopDirectory','Programs')) {
        $link = Join-Path ([Environment]::GetFolderPath($dest)) 'Flow Ledger.lnk'
        if (-not (Test-Path $link)) { throw 'Missing shortcut' }
        if ((New-Object -ComObject WScript.Shell).CreateShortcut($link).TargetPath -ne $app) { throw 'Wrong shortcut target' }
    }
}
$old = Join-Path $env:RUNNER_TEMP 'previous-setup.exe'
Invoke-WebRequest -Uri 'https://github.com/ArloYi/flow-ledger/releases/download/v2.1.0/FlowLedger-2.1.0-Windows-x64-Setup.exe' -OutFile $old -MaximumRetryCount 2
if ((Get-FileHash $old).Hash -ne '46e1f46166585d4797116f0cd84fc784368f86d7dd9a12fbff11be8d15461f12') { throw 'Previous setup digest mismatch' }
Run-Checked $old '--silent'
Check-Installed '2.1.0'
New-Item -Type Directory -Path $data -Force | Out-Null
$db = Join-Path $data 'usage.sqlite3'
@'
import sqlite3, sys
con = sqlite3.connect(sys.argv[1])
con.executescript("""
CREATE TABLE daily (day TEXT PRIMARY KEY, down INTEGER NOT NULL, up INTEGER NOT NULL);
INSERT INTO daily VALUES ('2025-03-07', 2100, 1200);
CREATE TABLE networks (id TEXT PRIMARY KEY, name TEXT NOT NULL, kind TEXT NOT NULL DEFAULT 'unknown');
INSERT INTO networks VALUES ('sample', 'Synthetic phone', 'hotspot');
""")
con.close()
'@ | python - $db
if ($LASTEXITCODE -ne 0) { throw 'Fixture failed' }
$original = (Get-FileHash $db).Hash
Run-Checked $installer '--silent'
Check-Installed $version
if ((Get-FileHash $db).Hash -ne $original) { throw 'Upgrade changed the ledger' }
Write-Host 'Previous release upgraded. Database, version and shortcuts checked.'
$portable = Join-Path $env:RUNNER_TEMP 'flowledger-portable'
Expand-Archive -LiteralPath "dist/$prefix-portable.zip" -DestinationPath $portable
foreach ($file in Get-ChildItem -LiteralPath $portable -Recurse -File -Force) {
    $dest = Join-Path $dir ([IO.Path]::GetRelativePath($portable,$file.FullName))
    if ((Get-FileHash $dest).Hash -ne (Get-FileHash $file.FullName).Hash) { throw 'Installed and portable files differ' }
}
foreach ($file in 'app.js','device.js','app.css','device.css','speed.js','index.html') {
    if ((Get-FileHash "$dir/resources/$file").Hash -ne (Get-FileHash "app/ui/$file").Hash) { throw "UI mismatch in $file" }
}
Run-Checked $app '--self-test'
Run-Checked "$portable/FlowLedger.exe" '--self-test'
Write-Host 'Installed and portable collector and computer checks passed.'
Run-Checked $app @('--uninstall','--silent')
for ($i=0; $i -lt 30 -and (Test-Path $app); $i++) { Start-Sleep 1 }
if ((Test-Path $app) -or (Test-Path $key)) { throw 'Uninstall incomplete' }
if ((Get-FileHash $db).Hash -ne $original) { throw 'Uninstall changed the ledger' }
Run-Checked $installer '--silent'
Check-Installed $version
Run-Checked $app @('--uninstall','--silent')
for ($i=0; $i -lt 30 -and (Test-Path $app); $i++) { Start-Sleep 1 }
if ((Test-Path $app) -or (Test-Path $key) -or ((Get-FileHash $db).Hash -ne $original)) { throw 'Reinstall checks failed' }
Write-Host 'Uninstall, clean install and data retention passed.'
