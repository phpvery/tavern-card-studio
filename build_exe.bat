@echo off
setlocal
cd /d "%~dp0"

python -m PyInstaller --noconfirm --clean --onedir --console ^
  --name TavernCardStudio ^
  --icon assets\app.ico ^
  --add-data "static;static" ^
  server.py

if errorlevel 1 (
  echo Build failed.
  pause
  exit /b 1
)

if exist "release\TavernCardStudio" rmdir /S /Q "release\TavernCardStudio"
if not exist "release\TavernCardStudio" mkdir "release\TavernCardStudio"
xcopy /E /I /Y "dist\TavernCardStudio" "release\TavernCardStudio" >nul
if errorlevel 1 (
  echo Copy failed: dist to release
  pause
  exit /b 1
)
copy /Y "packaging\*.txt" "release\TavernCardStudio\" >nul
copy /Y "packaging\*.bat" "release\TavernCardStudio\" >nul
icacls "release\TavernCardStudio" /setintegritylevel "(OI)(CI)Medium" /T /C /Q >nul
if errorlevel 1 echo Warning: could not set Medium integrity label on release folder.
echo Built: release\TavernCardStudio\TavernCardStudio.exe (onedir)
endlocal
