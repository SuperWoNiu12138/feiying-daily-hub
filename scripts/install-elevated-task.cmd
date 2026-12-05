@echo off
rem Double-click to install (asks for UAC once). Pass -Uninstall to remove the tasks again.
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0install-elevated-task.ps1" %*
