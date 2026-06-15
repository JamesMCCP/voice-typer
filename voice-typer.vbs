' Launch voice-typer windowless (no console window).
' Runs the BUNDLED virtual-env's pythonw by absolute path, so it doesn't matter which
' "python" happens to be first on PATH (this machine has several Python 3.14 installs).
' The Startup shortcut points here.
Set shell = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
scriptDir = fso.GetParentFolderName(WScript.ScriptFullName)
shell.CurrentDirectory = scriptDir
pythonw = fso.BuildPath(scriptDir, ".venv\Scripts\pythonw.exe")
shell.Run """" & pythonw & """ run.py", 0, False
