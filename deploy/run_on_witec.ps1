# One-command run on the instrument PC. Copy witec_acquire.py + this file here.
# Usage:  .\run_on_witec.ps1 --csv points.csv --dry-run
#         .\run_on_witec.ps1 --csv points.csv --out-name my_run
# Requires: WITec Control open with COM Automation -> Allow Remote Access enabled.
$py = $null
foreach ($c in 'py','python') { if (Get-Command $c -ErrorAction SilentlyContinue) { try { if ((& $c --version 2>&1) -match 'Python 3\.') { $py=$c; break } } catch {} } }
if (-not $py) { Write-Host "Install Python 3.10+ from python.org (Add to PATH), reopen PowerShell, re-run." -ForegroundColor Red; exit 1 }
& $py -m pip install --quiet --upgrade numpy scipy comtypes WITecSDK
& $py "$PSScriptRoot\witec_acquire.py" @args
