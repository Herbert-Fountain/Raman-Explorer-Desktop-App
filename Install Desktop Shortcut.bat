@echo off
REM Run this ONCE (double-click) to put a "Raman Cell Explorer" icon on your
REM Desktop that launches the app. Safe to re-run (it just overwrites the icon).
setlocal
set "PROJ=%~dp0"
if "%PROJ:~-1%"=="\" set "PROJ=%PROJ:~0,-1%"
set "TARGET=%PROJ%\Launch Raman Explorer.vbs"
set "ICON=%PROJ%\raman_icon.ico"

set "ICONARG="
if exist "%ICON%" set "ICONARG=$lnk.IconLocation = '%ICON%';"

powershell -NoProfile -ExecutionPolicy Bypass -Command "$ws = New-Object -ComObject WScript.Shell; $lnk = $ws.CreateShortcut([Environment]::GetFolderPath('Desktop') + '\Raman Cell Explorer.lnk'); $lnk.TargetPath = '%TARGET%'; $lnk.WorkingDirectory = '%PROJ%'; $lnk.Description = 'Raman Cell Explorer'; %ICONARG% $lnk.Save(); Write-Host 'Created desktop shortcut: Raman Cell Explorer'"

echo.
echo Done. Look for "Raman Cell Explorer" on your Desktop.
pause
