Option Explicit
Dim sh, fso, env, tmpDir, proj, pyw
Set sh = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
tmpDir = "J:\dev\.cache\tmp"
If Not fso.FolderExists(tmpDir) Then fso.CreateFolder tmpDir
proj = "J:\dev\watermark-mosaic-studio"
pyw = proj & "\.venv\Scripts\pythonw.exe"
Set env = sh.Environment("PROCESS")
env("TMP") = tmpDir
env("TEMP") = tmpDir
sh.CurrentDirectory = proj
sh.Run """" & pyw & """ -m app.main", 1, False