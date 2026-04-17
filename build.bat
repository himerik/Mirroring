@echo off
setlocal

echo ============================================
echo   Mirror Window - build .exe
echo ============================================
echo.

where python >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Python not found in PATH.
    echo Install Python 3.10+ from python.org and check "Add to PATH".
    pause
    exit /b 1
)

echo [1/3] Installing dependencies...
python -m pip install --upgrade pip
python -m pip install PyQt6 mss Pillow pyinstaller
if errorlevel 1 (
    echo [ERROR] Failed to install dependencies.
    pause
    exit /b 1
)
echo.

echo [2/3] Building .exe with PyInstaller...
python -m PyInstaller --noconfirm --onefile --windowed --name "MirrorWindow" mirror.py
if errorlevel 1 (
    echo [ERROR] Build failed.
    pause
    exit /b 1
)
echo.

echo [3/3] Done!
echo Executable: dist\MirrorWindow.exe
echo.
pause
