@echo off
rem Opens the app. Double-click this if double-clicking app.pyw does nothing.
where pyw >nul 2>nul && (start "" pyw -3 "%~dp0app.pyw" & exit /b)
where pythonw >nul 2>nul && (start "" pythonw "%~dp0app.pyw" & exit /b)
echo The app needs Python, which is free. Its download page is opening.
echo Install it, keep "Add python.exe to PATH" ticked, then double-click this again.
start "" https://www.python.org/downloads/
pause
