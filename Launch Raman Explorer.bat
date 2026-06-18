@echo off
title Raman Cell Explorer
REM Launch the Raman Cell Explorer desktop app. %~dp0 is this file's folder
REM (the project root), so the shortcut works no matter where it's clicked from.
cd /d "%~dp0"
python src\napari_explorer.py --config configs\config.yaml
if errorlevel 1 (
  echo.
  echo The app exited with an error - review the messages above.
  pause
)
