@echo off
rem Elevated already (e.g. started by the GameDailyHub scheduled task): start the deployed client directly.
fltmc >nul 2>&1
if not errorlevel 1 goto start
rem Not elevated: use the user-installed elevated task when present, so no UAC prompt appears.
rem Only a task that runs this very file: one left by a deleted or moved folder would start nothing.
if /i "%~1"=="--background" (set "TASK=GameDailyHub-Background") else (set "TASK=GameDailyHub")
schtasks /query /tn "%TASK%" /xml 2>nul | "%SystemRoot%\System32\find.exe" /i "%~dp0client.cmd" >nul
if errorlevel 1 goto start
schtasks /run /tn "%TASK%" >nul
exit /b
:start
if exist "%~dp0desktop\GameDailyHub-v1.0.105\GameDailyHub.exe" (
  start "" "%~dp0desktop\GameDailyHub-v1.0.105\GameDailyHub.exe" %*
) else (
  start "" "%~dp0.venv\Scripts\pythonw.exe" "%~dp0desktop_entry.py" %*
)
