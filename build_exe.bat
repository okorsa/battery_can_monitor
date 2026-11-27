@echo off
rem Build CANBatteryMonitor.exe for Windows 10 (run this file on Windows).
rem Needs Python 3.10+ from python.org ("Add python.exe to PATH" ticked).
setlocal
cd /d "%~dp0"

echo [1/4] Installing requirements...
python -m pip install --upgrade pip
python -m pip install -r requirements.txt -r requirements-build.txt || goto :error

echo [2/4] Creating the icon...
python app_icon.py || goto :error

echo [3/4] Building the exe (this takes a few minutes)...
python -m PyInstaller --noconfirm --clean --onefile --windowed ^
    --name CANBatteryMonitor ^
    --icon assets\icon.ico ^
    main.py || goto :error

echo [4/4] Done: dist\CANBatteryMonitor.exe
echo The "logs" folder with saved files will appear next to the exe.
goto :end

:error
echo.
echo BUILD FAILED. See the messages above.
exit /b 1

:end
endlocal
