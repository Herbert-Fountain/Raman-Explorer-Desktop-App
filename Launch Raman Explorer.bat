@echo off
title Raman Cell Explorer
REM Launch the Raman Cell Explorer desktop app. %~dp0 is this file's folder
REM (the project root), so the shortcut works no matter where it's clicked from.
cd /d "%~dp0"
REM napari_explorer is now the package module raman.app.napari_explorer; src\ must be on
REM PYTHONPATH so `import raman` resolves, then run it via -m.
set "PYTHONPATH=%~dp0src"
python -m raman.app.napari_explorer --config configs\config.yaml
if errorlevel 1 (
  echo.
  echo The app exited with an error - review the messages above.
  pause
)
