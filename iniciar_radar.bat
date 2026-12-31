@echo off
setlocal
cd /d "%~dp0"
set PY=python
where py >nul 2>nul && set PY=py -3
%PY% --version >nul 2>nul || (echo Python nao encontrado. Instale em python.org e marque "Add Python to PATH". & pause & exit /b 1)
%PY% -c "import sys, tkinter; assert sys.version_info >= (3,10)" >nul 2>nul || (echo Instale Python 3.10 ou superior com Tk. & pause & exit /b 1)
if /i "%~1"=="--demo" goto abrir
%PY% -c "import PIL, edge_tts" >nul 2>nul || %PY% -m pip install -r requirements.txt
:abrir
%PY% mini_radar.py %*
if errorlevel 1 pause
