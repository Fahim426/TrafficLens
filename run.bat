@echo off
rem Runs main.py inside the virtual environment, e.g. .\run.bat --video "inputs\road.mp4"
if not exist "%~dp0.venv\Scripts\python.exe" (
    echo [ERROR] The environment is missing. Run .\setup.bat first.
    exit /b 1
)
"%~dp0.venv\Scripts\python.exe" "%~dp0main.py" %*
exit /b %errorlevel%
