@echo off
rem Runs TrafficLens by itself, also after a restart:  .\unattended.bat on
rem Undo everything:  .\unattended.bat off      Look only:  .\unattended.bat status
set "ACTION=%~1"
if "%ACTION%"=="" set "ACTION=status"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0trafficlens\unattended.ps1" -Action "%ACTION%"
exit /b %errorlevel%
