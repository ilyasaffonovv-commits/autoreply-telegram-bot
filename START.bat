@echo off
chcp 65001 >nul
setlocal EnableExtensions
cd /d "%~dp0"
echo ============================================
echo  Owner Auto-Reply
echo  folder: %CD%
echo ============================================
echo.

set "PYEXE="
where py >nul 2>&1
if not errorlevel 1 (
  py -3 -c "import sys; print(sys.version)" 2>nul
  if not errorlevel 1 set "PYEXE=py -3"
)
if not defined PYEXE (
  where python >nul 2>&1
  if not errorlevel 1 (
    python -c "import sys; print(sys.version)" 2>nul
    if not errorlevel 1 set "PYEXE=python"
  )
)
if not defined PYEXE (
  where python3 >nul 2>&1
  if not errorlevel 1 (
    python3 -c "import sys; print(sys.version)" 2>nul
    if not errorlevel 1 set "PYEXE=python3"
  )
)

if not defined PYEXE (
    where winget >nul 2>nul && (
        echo Python 3.10 or newer was not found. Installing Python 3.12 with winget, about 100 MB, one time.
        echo Python не найден. Ставлю Python 3.12 через winget, около 100 МБ, один раз.
        winget install -e --id Python.Python.3.12 --scope user --silent --accept-package-agreements --accept-source-agreements
        if exist "%LOCALAPPDATA%\Programs\Python\Python312\python.exe" set PYEXE="%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
    )
)

if not defined PYEXE (
  echo [ERROR] Python not found.
  echo Install Python 3.10+ from python.org
  echo Check "Add python.exe to PATH"
  echo.
  pause
  exit /b 1
)

echo Python: %PYEXE%
%PYEXE% setup_wizard.py %*
if errorlevel 1 (
  pause
  exit /b 1
)
where ffmpeg >nul 2>&1
if errorlevel 1 (
  echo ffmpeg: missing. Video uses thumbnail only.
) else (
  echo ffmpeg: OK
)
if exist "bot.lock" (
  echo [WARN] bot.lock found. Stale lock is auto-removed if the old process is dead.
)
netstat -ano | findstr ":8765" >nul 2>&1
if not errorlevel 1 (
  echo [WARN] port 8765 busy - another instance is probably running.
)
if exist "data\autoreply.db" (
  echo SQLite: data\autoreply.db
) else (
  echo SQLite: new database will be created
)
where whisper >nul 2>&1
if errorlevel 1 (
  echo Whisper: missing. Voice stays local-only, not sent to cloud.
) else (
  echo Whisper: OK
)
curl -s -m 2 http://127.0.0.1:11434/api/tags >nul 2>&1
if errorlevel 1 (
  echo Ollama not running. Trying to start it...
  where ollama >nul 2>&1
  if not errorlevel 1 (
    start "Ollama" /min ollama serve
    timeout /t 5 /nobreak >nul
    curl -s -m 3 http://127.0.0.1:11434/api/tags >nul 2>&1
    if errorlevel 1 (
      echo [WARN] Ollama still down. Open the Ollama app, then START.bat again.
    ) else (
      echo Ollama: started
    )
  ) else (
    echo [WARN] ollama.exe not in PATH. Install Ollama so the bot works without Grok.
  )
) else (
  echo Ollama: OK  http://127.0.0.1:11434
)
if not exist "data" mkdir data
echo.
echo Starting. Ctrl+C to stop.
echo.

%PYEXE% bot.py
set ERR=%ERRORLEVEL%
echo.
if not "%ERR%"=="0" (
  echo [ERROR] exit code %ERR%
) else (
  echo stopped.
)
echo.
pause
exit /b %ERR%
