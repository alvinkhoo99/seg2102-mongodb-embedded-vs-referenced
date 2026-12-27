@echo off
title SEG2102 - setup and import
cd /d "%~dp0"
echo ============================================================
echo  SEG2102: start MongoDB, generate data, import 6 databases
echo ============================================================
echo.
set "MONGOBIN="
for /d %%D in ("C:\Program Files\MongoDB\Server\*") do if exist "%%D\bin\mongod.exe" set "MONGOBIN=%%D\bin"
if "%MONGOBIN%"=="" (
  echo [X] MongoDB not found in C:\Program Files\MongoDB\Server - finish the MSI install first.
  pause & exit /b 1
)
echo [OK] MongoDB found: %MONGOBIN%
"%MONGOBIN%\mongod.exe" --version | findstr /c:"db version"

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
echo.

sc query MongoDB 2>nul | find "RUNNING" >nul
if not errorlevel 1 (
  echo [X] The MongoDB Windows service is running and blocks port 27017.
  echo     Open Services, find "MongoDB Server", click Stop and set Startup type to Manual, then run this again.
  pause & exit /b 1
)

echo.
echo --- 1/5 Installing Python packages ---
%PY% -m pip install --disable-pip-version-check -q -r requirements.txt
if errorlevel 1 (echo [X] pip install failed & pause & exit /b 1)

echo --- 2/5 Starting MongoDB as replica set rs0 ---
if not exist mongo-data mkdir mongo-data
start "MongoDB rs0 - KEEP THIS WINDOW OPEN" "%MONGOBIN%\mongod.exe" --replSet rs0 --dbpath "%~dp0mongo-data" --port 27017 --bind_ip localhost
timeout /t 5 /nobreak >nul
%PY% init_replica_set.py
if errorlevel 1 (echo [X] replica set setup failed & pause & exit /b 1)

echo --- 3/5 Generating the synthetic dataset (10k, 50k, 250k) ---
%PY% generate_data.py
if errorlevel 1 (echo [X] data generation failed & pause & exit /b 1)

echo --- 4/5 Importing Version A and Version B for every tier ---
for %%T in (10000 50000 250000) do (
  %PY% load_data.py --tier %%T
  if errorlevel 1 (echo [X] import failed at tier %%T & pause & exit /b 1)
)

echo --- 5/5 Checking the six databases ---
%PY% verify_import.py
echo.
echo Done. Leave the "MongoDB rs0" window open. Next time, start MongoDB with start_mongodb.bat.
pause
