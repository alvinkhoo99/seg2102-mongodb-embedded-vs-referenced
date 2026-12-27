@echo off
title SEG2102 - AC1 access control
cd /d "%~dp0"
echo ============================================================
echo  SEG2102: AC1 access-control test (logins on, two RBAC users), then rebuild Section IV
echo  MongoDB will restart twice. Close the group report in Word first.
echo ============================================================
REM Find Python: PATH, the py launcher, or the default per-user install folders
set "PY="
python --version >nul 2>&1 && set "PY=python"
if not defined PY ( py -3 --version >nul 2>&1 && set "PY=py -3" )
if not defined PY for %%P in (313 312 314 311) do if not defined PY if exist "%LOCALAPPDATA%\Programs\Python\Python%%P\python.exe" set "PY="%LOCALAPPDATA%\Programs\Python\Python%%P\python.exe""
if not defined PY for %%P in (313 312 314 311) do if not defined PY if exist "C:\Program Files\Python%%P\python.exe" set "PY="C:\Program Files\Python%%P\python.exe""
if not defined PY (
  echo [X] Python not found. Install Python 3.12+ or add it to PATH.
  pause & exit /b 1
)
echo [OK] Python:
%PY% --version
%PY% -c "from pymongo import MongoClient; MongoClient('mongodb://localhost:27017/?replicaSet=rs0', serverSelectionTimeoutMS=4000).admin.command('ping')" >nul 2>&1
echo.
%PY% -u run_ac1.py
echo.
pause
