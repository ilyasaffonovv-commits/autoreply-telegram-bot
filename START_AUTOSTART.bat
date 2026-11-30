@echo off
rem Autostart launcher: wait 30 s so Ollama settles on the GPU, then start the supervised bot.
ping -n 31 127.0.0.1 >nul
call "%~dp0RUN_SUPERVISED.bat"
