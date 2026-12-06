@echo off
chcp 65001 >nul
cd /d "%~dp0"
py -3.14 -m venv .venv
if errorlevel 1 goto error
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 goto error
".venv\Scripts\python.exe" main.py check
if errorlevel 1 goto error
echo Готово. Для открытия интерфейса используйте Запустить.cmd.
pause
exit /b 0
:error
echo Установка не завершена. Проверьте Python 3.14 и доступ к интернету.
pause
exit /b 1
