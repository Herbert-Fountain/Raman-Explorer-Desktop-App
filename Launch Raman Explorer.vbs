' Launch the Raman Cell Explorer with NO visible console window.
' (A .bat always pops a terminal; this .vbs runs the same command hidden.)
' Startup logs / errors are still captured to app_log.txt in the project
' folder so we can troubleshoot if the app ever fails to open.
Set fso = CreateObject("Scripting.FileSystemObject")
Set sh  = CreateObject("WScript.Shell")
' Work from this script's own folder (the project root), so it's portable.
sh.CurrentDirectory = fso.GetParentFolderName(WScript.ScriptFullName)
' window style 0 = hidden; False = don't wait. Output redirected to a log file.
sh.Run "cmd /c python src\napari_explorer.py --config configs\config.yaml > app_log.txt 2>&1", 0, False
