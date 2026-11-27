@echo off
setlocal
cd /d "%~dp0"
if exist "runtime\python.exe" (
    "runtime\python.exe" app.py
    if errorlevel 1 pause
    exit /b
)
where py >nul 2>&1
if errorlevel 1 (
    echo Install Python 3.12 x64 from python.org, then run this file again.
    pause
    exit /b 1
)
if not exist ".venv\Scripts\python.exe" (
    py -3.12 -m venv .venv
    if errorlevel 1 goto :fail
)
if not exist ".venv\bubble-requirements.txt" goto :install
fc /b requirements.txt ".venv\bubble-requirements.txt" >nul
if not errorlevel 1 goto :run
:install
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 goto :fail
copy /y requirements.txt ".venv\bubble-requirements.txt" >nul
:run
".venv\Scripts\python.exe" app.py
if not errorlevel 1 exit /b 0
:fail
echo The app could not start. See details above.
pause
exit /b 1
