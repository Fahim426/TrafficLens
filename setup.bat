@echo off
setlocal
cd /d "%~dp0"
echo === TrafficLens setup ===

py -3.11 --version >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Python 3.11 was not found.
    echo Install it from https://www.python.org/downloads/ and run setup.bat again.
    exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
    echo Creating the virtual environment in .venv ...
    py -3.11 -m venv .venv
    if errorlevel 1 goto failed
)
set "PY=.venv\Scripts\python.exe"

"%PY%" -m pip install --upgrade pip --quiet
if errorlevel 1 goto failed

rem Pick the PyTorch build. The CUDA download is about 2.5 GB, once only.
set "TORCH_BUILD=cpu"
nvidia-smi >nul 2>&1
if not errorlevel 1 set "TORCH_BUILD=cu126"
echo Installing PyTorch (%TORCH_BUILD%). This can take several minutes ...
"%PY%" -m pip install "torch==2.14.1+%TORCH_BUILD%" "torchvision==0.29.1+%TORCH_BUILD%" --index-url https://download.pytorch.org/whl/%TORCH_BUILD%
if errorlevel 1 goto failed

echo Installing the other packages ...
"%PY%" -m pip install -r requirements.txt
if errorlevel 1 goto failed

"%PY%" -c "import torch; print('PyTorch', torch.__version__, '- GPU:', torch.cuda.get_device_name(0) if torch.cuda.is_available() else 'not available, CPU will be used')"
if errorlevel 1 goto failed

echo.
echo Setup finished. Your saved results were not changed.
echo To count a clip, put it at inputs\road.mp4 and run:
echo   .\run.bat --video "inputs\road.mp4"
echo To open the dashboard and use the camera, run:
echo   .\start.bat
exit /b 0

:failed
echo.
echo [ERROR] Setup did not finish. Read the message above, then run setup.bat again.
exit /b 1
