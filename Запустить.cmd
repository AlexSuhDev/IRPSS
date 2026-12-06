@echo off
chcp 65001 >nul
cd /d "%~dp0"
if exist ".venv\Scripts\pythonw.exe" (
    start "" ".venv\Scripts\pythonw.exe" "launch.pyw"
    exit /b 0
)
echo Виртуальное окружение не найдено. Сначала выполните Установить.cmd.
pause
