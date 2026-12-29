@echo off
powershell.exe -NoProfile -STA -File "%~dp0TestPanel.ps1"
if errorlevel 1 pause
