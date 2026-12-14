@echo off
cd /d "%~dp0"

set "PYINSTALLER_CMD=pyinstaller"
if exist ".venv\Scripts\pyinstaller.exe" (
    set "PYINSTALLER_CMD=.venv\Scripts\pyinstaller.exe"
)

"%PYINSTALLER_CMD%" --noconfirm --clean HandwritePy.spec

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
