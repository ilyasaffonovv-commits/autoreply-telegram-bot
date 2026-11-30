@echo off
cd /d "%~dp0"
if not exist "data\autoreply.db" (
  echo Нет data\autoreply.db — бэкапить нечего.
  pause
  exit /b 1
)
set STAMP=%DATE:~-4%%DATE:~3,2%%DATE:~0,2%_%TIME:~0,2%%TIME:~3,2%%TIME:~6,2%
set STAMP=%STAMP: =0%
copy /Y "data\autoreply.db" "data\autoreply.db.bak"
copy /Y "data\autoreply.db" "data\autoreply-%STAMP%.bak" >nul 2>&1
echo Бэкап: data\autoreply.db.bak
pause
