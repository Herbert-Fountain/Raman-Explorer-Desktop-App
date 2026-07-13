' Launch the Raman Cell Explorer with NO visible console window.
' (A .bat always pops a terminal; this .vbs runs the same command hidden.)
' Startup logs / errors are still captured to app_log.txt in the project
' folder so we can troubleshoot if the app ever fails to open.
Set fso = CreateObject("Scripting.FileSystemObject")
Set sh  = CreateObject("WScript.Shell")
' Work from this script's own folder (the project root), so it's portable.
proj = fso.GetParentFolderName(WScript.ScriptFullName)
sh.CurrentDirectory = proj
' napari_explorer is now the package module raman.app.napari_explorer; put src\ on PYTHONPATH so
' `import raman` resolves, then run via -m. window style 0 = hidden; False = don't wait.
sh.Run "cmd /c set ""PYTHONPATH=" & proj & "\src"" && python -m raman.app.napari_explorer --config configs\config.yaml > app_log.txt 2>&1", 0, False
