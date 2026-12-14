@echo off
cd /d "%~dp0"
"C:\Users\hegde\AppData\Local\Python\bin\python.exe" "tools\chess_ui.py"
if errorlevel 1 pause
