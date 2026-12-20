Set fso = CreateObject("Scripting.FileSystemObject")
Set sh = CreateObject("WScript.Shell")
appDir = fso.GetParentFolderName(WScript.ScriptFullName)
sh.Run "pythonw.exe """ & appDir & "\hp_charge_limit.pyw""", 1, False
