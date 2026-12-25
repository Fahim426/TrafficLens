@echo off
rem Opens the dashboard, which counts the live camera. Your results are always kept.
rem Extra options: --setup draws the lines, --record-minutes 10 saves a short check clip.
if not exist "%~dp0.venv\Scripts\python.exe" (
    echo [ERROR] The environment is missing. Run .\setup.bat first.
    exit /b 1
)
if not exist "%~dp0.env" (
    copy "%~dp0.env.example" "%~dp0.env" >nul
    echo A private settings file was created for your camera.
    echo Open it with:  notepad .env
    echo Fill in the camera address, user name and password before counting the camera.
    echo.
)
"%~dp0.venv\Scripts\python.exe" "%~dp0main.py" --dashboard %*
exit /b %errorlevel%
