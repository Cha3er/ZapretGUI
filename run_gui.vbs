' Launch ZapretGUI without a console window.
' Prefers the bundled embedded Python runtime (runtime\pythonw.exe).
Set fso = CreateObject("Scripting.FileSystemObject")
Set sh = CreateObject("WScript.Shell")
base = fso.GetParentFolderName(WScript.ScriptFullName)
pyw = base & "\runtime\pythonw.exe"
If Not fso.FileExists(pyw) Then pyw = "C:\Program Files\Python313\pythonw.exe"
If Not fso.FileExists(pyw) Then pyw = "pythonw.exe"
sh.Run """" & pyw & """ """ & base & "\ZapretGUI.pyw""", 0, False
