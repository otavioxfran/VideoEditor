@echo off
cd /d "%~dp0"
rem Personal paths go in start-studio.local.cmd (not versioned); see start-studio.local.example.cmd.
if exist "%~dp0start-studio.local.cmd" call "%~dp0start-studio.local.cmd"
rem Raw recordings are read-only. Default: the Windows Videos folder.
if not defined SOURCE_VIDEOS_DIR set "SOURCE_VIDEOS_DIR=%USERPROFILE%\Videos"
rem Prefer the project's own .venv: on Windows "python" may be only the Microsoft Store shortcut.
if exist "%~dp0.venv\Scripts\python.exe" (set PY="%~dp0.venv\Scripts\python.exe") else (set PY=python)
%PY% cli.py studio
pause
