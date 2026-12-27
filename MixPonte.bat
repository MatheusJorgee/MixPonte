@echo off
cd /d "%~dp0"
rem o programa abre o navegador depois de a porta ser dele
.venv\Scripts\python app.py --abrir
if errorlevel 1 pause
