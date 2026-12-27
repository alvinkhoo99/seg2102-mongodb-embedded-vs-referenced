@echo off
title SEG2102 - benchmarks
cd /d "%~dp0"
echo ============================================================
echo  SEG2102: run all benchmarks (R1 R2 W1 U1 U2 T1 S1) then build Section IV
echo  Keep the "MongoDB rs0" window open. Plug in the charger and close games/Steam/Discord.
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
if errorlevel 1 (
  echo [X] MongoDB is not running. Double-click start_mongodb.bat first, wait 10 seconds, then run this again.
  pause & exit /b 1
)
echo [OK] MongoDB rs0 is running
echo.
%PY% -u run_all.py %*
echo.
pause
