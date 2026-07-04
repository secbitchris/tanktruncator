' start_vtank_guard.vbs -- double-click to launch the VTank Log Guard tray icon.
' Runs windowless (no console) via pythonw. Look for a GREEN SHIELD icon in the
' system tray. Windows 11 hides new tray icons -- click the "^" arrow next to the
' clock to find it, then drag it onto the taskbar to keep it visible.
Dim shell, here, script, cmd
Set shell = CreateObject("WScript.Shell")
here = Left(WScript.ScriptFullName, InStrRev(WScript.ScriptFullName, "\"))
script = here & "vtank_log_guard_tray.py"
' Invoke pythonw directly (more reliable than the pyw launcher on some setups).
cmd = "pythonw.exe " & Chr(34) & script & Chr(34)
' style 0 = hidden window, False = don't wait
shell.CurrentDirectory = here
shell.Run cmd, 0, False
