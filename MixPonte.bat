@echo off
cd /d "%~dp0"
rem abre o navegador depois de o programa subir
start "" /min cmd /c "timeout /t 2 >nul & start http://127.0.0.1:8888"
.venv\Scripts\python app.py
if errorlevel 1 pause
