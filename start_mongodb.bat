@echo off
REM Starts MongoDB as replica set rs0. Keep the window it opens running while you work.
cd /d "%~dp0"
set "MONGOBIN="
for /d %%D in ("C:\Program Files\MongoDB\Server\*") do if exist "%%D\bin\mongod.exe" set "MONGOBIN=%%D\bin"
if "%MONGOBIN%"=="" (echo MongoDB not found in C:\Program Files\MongoDB\Server & pause & exit /b 1)
if not exist mongo-data mkdir mongo-data
start "MongoDB rs0 - KEEP THIS WINDOW OPEN" "%MONGOBIN%\mongod.exe" --replSet rs0 --dbpath "%~dp0mongo-data" --port 27017 --bind_ip localhost
echo MongoDB started in a separate window.
