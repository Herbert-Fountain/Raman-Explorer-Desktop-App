@echo off
REM Run this ONCE (double-click) to put a "Raman Cell Explorer" icon on your
REM Desktop that launches the app. Safe to re-run (it just overwrites the icon).
REM Delayed expansion is REQUIRED below: cmd expands %VAR:~-5% at PARSE time, so a substring on an
REM undefined variable mangles the whole line into a syntax error even when an "if defined" guard
REM would have skipped it. !VAR:~-5! is evaluated at run time instead.
setlocal enabledelayedexpansion
set "PROJ=%~dp0"
if "%PROJ:~-1%"=="\" set "PROJ=%PROJ:~0,-1%"

REM --- Guard: never install the shortcut from a linked git worktree ------------------------------
REM The Desktop icon is GLOBAL and persistent, but this script points it at its OWN folder (%~dp0).
REM Every feature worktree ships a copy of this file, so double-clicking the copy inside a worktree
REM would silently repoint the icon at THAT branch's code - and the app would then launch stale
REM features with no error to explain why. Detection needs no git: a linked worktree has a .git
REM FILE (a "gitdir:" pointer), while the real checkout has a .git DIRECTORY.
if exist "%PROJ%\.git\" goto :do_install
if not exist "%PROJ%\.git" goto :do_install

REM From a linked worktree, --git-common-dir already returns the MAIN checkout's absolute .git path
REM (no --path-format needed; cmd's for/f parser eats the "=" in that option anyway).
set "CANON="
for /f "delims=" %%i in ('git -C "%PROJ%" rev-parse --git-common-dir 2^>nul') do set "CANON=%%i"
if defined CANON (
  if /i "!CANON:~-5!"=="/.git" set "CANON=!CANON:~0,-5!"
  if /i "!CANON:~-5!"=="\.git" set "CANON=!CANON:~0,-5!"
)
echo.
echo   REFUSING to install the Desktop shortcut from here.
echo.
echo   This folder is a linked git WORKTREE (a feature branch), not your main checkout:
echo     !PROJ!
echo.
echo   Installing from here would repoint your Desktop icon at this branch's code, so the
echo   app would silently launch STALE features with no error message.
echo.
if defined CANON (
  echo   Run "Install Desktop Shortcut.bat" from your main checkout instead:
  echo     !CANON!
) else (
  echo   Run "Install Desktop Shortcut.bat" from your main checkout instead.
)
echo.
pause
exit /b 1

:do_install
set "TARGET=%PROJ%\Launch Raman Explorer.vbs"
set "ICON=%PROJ%\raman_icon.ico"

set "ICONARG="
if exist "%ICON%" set "ICONARG=$lnk.IconLocation = '%ICON%';"

powershell -NoProfile -ExecutionPolicy Bypass -Command "$ws = New-Object -ComObject WScript.Shell; $lnk = $ws.CreateShortcut([Environment]::GetFolderPath('Desktop') + '\Raman Cell Explorer.lnk'); $lnk.TargetPath = '%TARGET%'; $lnk.WorkingDirectory = '%PROJ%'; $lnk.Description = 'Raman Cell Explorer'; %ICONARG% $lnk.Save(); Write-Host 'Created desktop shortcut: Raman Cell Explorer'"

echo.
echo Done. Look for "Raman Cell Explorer" on your Desktop.
echo Pointed at: !PROJ!
pause
