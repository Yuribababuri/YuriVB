@echo off
setlocal
cd /d "%~dp0"
echo === YuriVB build ===
where py >nul 2>nul
if errorlevel 1 (
  echo Python is not installed. Get Python 3.12 from https://www.python.org/downloads/
  echo and tick "Add python.exe to PATH" during setup, then run this again.
  pause
  exit /b 1
)
if not exist .venv (
  py -3 -m venv .venv || (echo Could not create virtual environment & pause & exit /b 1)
)
call .venv\Scripts\activate.bat
python -m pip install --upgrade pip
pip install -r requirements.txt || (echo Package install failed & pause & exit /b 1)

set EXTRA=
if /I "%~1"=="piper" (
  pip install -r requirements-piper.txt || (echo Piper install failed & pause & exit /b 1)
  set EXTRA=--collect-all piper --collect-all piper_tts --collect-all onnxruntime --collect-all kokoro_onnx --collect-all espeakng_loader --collect-all phonemizer
)

echo.
echo === Building app ===
pyinstaller --noconfirm --onedir --windowed --uac-admin --name YuriVB --icon "%~dp0yurivb.ico" ^
  --add-data "%~dp0yurivb.ico;." --add-data "%~dp0CHANGELOG.md;." --add-data "%~dp0steamvr;steamvr" --hidden-import PySide6.QtSvg --hidden-import soundfile --collect-all faster_whisper --collect-all ctranslate2 --collect-all av --collect-all openvr --collect-all livekit.rtc --collect-all soundcard --exclude-module tkinter ^
  --hidden-import pythoncom --hidden-import pywintypes --hidden-import win32com.client ^
  %EXTRA% yurivb.py || (echo Build failed & pause & exit /b 1)

echo.
echo === Building installer ===
call :findiscc
if not defined ISCC (
  echo Inno Setup not found - trying to install it with winget...
  winget install --id JRSoftware.InnoSetup -e --accept-package-agreements --accept-source-agreements
  call :findiscc
)
if not defined ISCC (
  echo.
  echo Could not find Inno Setup. Install it from https://jrsoftware.org/isdl.php
  echo then run build.bat again. The app itself is ready in dist\YuriVB\YuriVB.exe
  pause
  exit /b 1
)
rem Build outside Downloads (antivirus scans it heavily and can lock the file mid-build), retry if locked
set "OUTDIR=%LOCALAPPDATA%\YuriVB-build"
if not exist "%OUTDIR%" mkdir "%OUTDIR%"
del /q "%OUTDIR%\YuriVB-Setup-*.exe" >nul 2>nul
set TRIES=0
:compile
set /a TRIES+=1
"%ISCC%" "/O%OUTDIR%" installer.iss && goto compiled
if %TRIES% lss 4 (
  echo.
  echo Antivirus may be scanning the file - retrying in 5 seconds ^(attempt %TRIES% of 3^)...
  timeout /t 5 /nobreak >nul
  goto compile
)
echo.
echo The installer could not be finished because antivirus keeps locking the file.
echo Fix: Windows Security ^> Virus ^& threat protection ^> Manage settings ^> Exclusions
echo      ^> Add an exclusion ^> Folder, and add:  %OUTDIR%
echo Then run build.bat again. The app itself is ready in dist\YuriVB\YuriVB.exe
pause
exit /b 1

:compiled
if not exist installer mkdir installer
copy /y "%OUTDIR%\YuriVB-Setup-*.exe" installer\ >nul || (echo Could not copy the installer & pause & exit /b 1)

rem Ask Windows to refresh its icon cache so Explorer shows the new icon straight away
ie4uinit.exe -show >nul 2>nul

echo.
echo Done!
echo   Installer to share:  %~dp0installer\
echo   App (no install):    %~dp0dist\YuriVB\YuriVB.exe
explorer "%~dp0installer"
pause
exit /b 0

:findiscc
set ISCC=
for %%P in ("%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe" "%ProgramFiles%\Inno Setup 6\ISCC.exe" "%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe") do (
  if exist %%P set "ISCC=%%~P"
)
exit /b 0
