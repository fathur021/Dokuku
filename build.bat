@echo off
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo Virtual environment belum ada. Buat dulu dengan: python -m venv .venv
    exit /b 1
)

".venv\Scripts\python.exe" -m pip install -r requirements-dev.txt
if errorlevel 1 exit /b 1

echo.
echo Membuat file .exe...
".venv\Scripts\python.exe" -m PyInstaller ^
    --noconfirm ^
    --clean ^
    --onefile ^
    --windowed ^
    --name "KonversiGambarPDF" ^
    --collect-all PIL ^
    --collect-all cv2 ^
    --collect-all numpy ^
    --collect-all pypdf ^
    app_gui.py
if errorlevel 1 exit /b 1

echo.
echo Selesai. File ada di: dist\KonversiGambarPDF.exe
endlocal
