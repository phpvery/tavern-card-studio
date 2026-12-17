@echo off
setlocal
cd /d "%~dp0"

set "PY="
where py >nul 2>nul && set "PY=py -3"
if not defined PY (
  where python >nul 2>nul && set "PY=python"
)
if not defined PY (
  echo [Tavern Card Studio] Python 3 was not found. Install Python 3.8+ first.
  pause
  exit /b 1
)

%PY% -c "import PIL" >nul 2>nul
if errorlevel 1 (
  echo [Tavern Card Studio] Installing the only dependency: Pillow ...
  %PY% -m pip install -r requirements.txt
  if errorlevel 1 (
    echo [Tavern Card Studio] Pillow install failed. Check the network or pip mirror, then retry.
    pause
    exit /b 1
  )
)

echo [Tavern Card Studio] Starting local server, the window opens automatically ...
%PY% server.py --open
if errorlevel 1 pause
endlocal
