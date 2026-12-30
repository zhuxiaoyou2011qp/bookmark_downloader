@echo off
setlocal
chcp 65001 >nul
set "ROOT=%~dp0"
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"

set "PY="
if exist "%ROOT%.python\python.exe" set "PY=%ROOT%.python\python.exe"
if not defined PY if exist "%ROOT%.venv\Scripts\python.exe" set "PY=%ROOT%.venv\Scripts\python.exe"
if not defined PY set "PY=python"

"%PY%" "%ROOT%main.py" %*
set "RC=%ERRORLEVEL%"

rem Keep a double-clicked window open after an interactive run.
if "%~1"=="" pause
exit /b %RC%
