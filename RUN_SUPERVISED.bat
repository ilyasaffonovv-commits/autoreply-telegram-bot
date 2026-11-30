@echo off
rem Supervisor for the bot: restarts it if it crashes (network blip, unexpected error).
rem Exit codes of bot.py: 0 = stopped normally, 2 = no token, 3 = broken database, 4 = already running -> do not restart.
rem Output goes to bot_run.log (git-ignored). Close this window to stop the bot.
chcp 65001 >nul
title Owner Auto-Reply (supervised)
cd /d "%~dp0"

:loop
py -3 -X utf8 -u bot.py >> bot_run.log 2>&1
set "RC=%ERRORLEVEL%"
if "%RC%"=="0" exit /b 0
if "%RC%"=="2" exit /b 2
if "%RC%"=="3" exit /b 3
if "%RC%"=="4" exit /b 4
echo [%date% %time%] bot exited with code %RC%, restarting in 20 s>> bot_run.log
ping -n 21 127.0.0.1 >nul
goto loop
