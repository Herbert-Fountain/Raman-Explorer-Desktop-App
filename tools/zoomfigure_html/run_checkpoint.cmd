@echo off
rem Checkpoint 1 of the Zoom Figure tab: double-click this, press Zoom Figure, press Add Files, choose the P5 B1 pair, and
rem drag a box and the Contrast fold's histogram, beside the HTML tool on the same files.
rem
rem It starts a second copy of the app from the tree this file sits in, with its own window. Herb's running app is not touched: the
rem napari settings, the Open Recent list and the recovery folder all point at a temp folder before Python starts. The
rem frame log lands there too, as frames.jsonl.
rem
rem The paths hold spaces and an ampersand, so every use of one is inside quotes, and each set quotes its whole assignment.
setlocal
for %%I in ("%~dp0..\..") do set "TREE=%%~fI"
for %%I in ("%TREE%\..\..\..") do set "MAIN=%%~fI"
rem A checkout with a .venv of its own runs under that. A worktree under .claude\worktrees has none and borrows the main checkout's,
rem three folders up.
set "PY=%TREE%\.venv\Scripts\python.exe"
if not exist "%PY%" set "PY=%MAIN%\.venv\Scripts\python.exe"
set "RUN=%TEMP%\raman_zoom_eval\checkpoint1"

if not exist "%PY%" goto no_python
if not exist "%RUN%" mkdir "%RUN%"

set "PYTHONPATH=%TREE%\src"
set "NAPARI_CONFIG=%RUN%\settings.yaml"
set "RAMAN_RECENT_FILE=%RUN%\recent.json"
set "RAMAN_ZOOM_RECOVERY_DIR=%RUN%\recovery"
set "RAMAN_ZOOM_FRAMES=%RUN%\frames.jsonl"

rem The temp copy of the settings this Python would use. Only ever read from: napari rewrites NAPARI_CONFIG, not this.
for /d %%D in ("%LOCALAPPDATA%\napari\.venv_*") do if exist "%%~fD\settings.yaml" copy /y "%%~fD\settings.yaml" "%NAPARI_CONFIG%" >nul

cd /d "%TREE%"
"%PY%" -B -m raman.app.napari_explorer --config "configs\config.yaml"
if errorlevel 1 pause
exit /b

:no_python
echo Cannot find the Python this runs under. It looked for "%TREE%\.venv\Scripts\python.exe" and then "%MAIN%\.venv\Scripts\python.exe".
echo This file expects a checkout with a .venv of its own, or a worktree under .claude\worktrees, which borrows the main checkout's.
pause
exit /b 1
