@echo off
cd /d "%~dp0"

set "PYINSTALLER_CMD=pyinstaller"
if exist ".venv\Scripts\pyinstaller.exe" (
    set "PYINSTALLER_CMD=.venv\Scripts\pyinstaller.exe"
)

"%PYINSTALLER_CMD%" ^
    --noconfirm ^
    --clean ^
    --onefile ^
    --windowed ^
    --name "HandwritePy" ^
    --paths "src" ^
    --add-data "ui;ui" ^
    --add-data "assets/demo_profile;assets/demo_profile" ^
    --collect-all webview ^
    --collect-all pythonnet ^
    --collect-all clr_loader ^
    --hidden-import fitz ^
    --hidden-import pymupdf ^
    --hidden-import cv2 ^
    --hidden-import bottle ^
    --hidden-import handwrite.bridge ^
    main.py

if errorlevel 1 (
    echo.
    echo Erro ao gerar o executavel HandwritePy.exe.
    pause
    exit /b 1
)

echo.
echo Executavel gerado em dist\HandwritePy.exe
pause
