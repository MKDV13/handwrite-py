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
    --icon=assets/icon.ico ^
    --paths "src" ^
    --add-data "ui;ui" ^
    --add-data "assets/demo_profile;assets/demo_profile" ^
    --add-data "assets/icon.ico;assets" ^
    --add-data "assets/icon.png;assets" ^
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
set "HW_EXE=%CD%\dist\HandwritePy.exe"
set "HW_DIR=%CD%\dist"
powershell -NoProfile -ExecutionPolicy Bypass -Command "$desk = [Environment]::GetFolderPath('Desktop'); if (-not $desk) { $desk = Join-Path $env:USERPROFILE 'Desktop' }; $wsh = New-Object -ComObject WScript.Shell; $sc = $wsh.CreateShortcut((Join-Path $desk 'HandwritePy.lnk')); $sc.TargetPath = $env:HW_EXE; $sc.WorkingDirectory = $env:HW_DIR; $sc.Description = 'HandwritePy'; $sc.IconLocation = ($env:HW_EXE + ',0'); $sc.Save(); Write-Host ('Atalho criado em: ' + (Join-Path $desk 'HandwritePy.lnk'))"
pause
