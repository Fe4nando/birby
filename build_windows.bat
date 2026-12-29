@echo off
REM Builds Birby.exe (Windows). Double-click this file. Needs Python 3.10+ installed.
cd /d "%~dp0"
echo Installing build tools...
python -m pip install --upgrade pyinstaller pyside6
if errorlevel 1 goto :fail
echo Building Birby.exe ...
python -m PyInstaller --noconfirm --clean --onefile --windowed --name Birby --icon birby.ico ^
  --add-data "birby_texture;birby_texture" birby_pet.py
if errorlevel 1 goto :fail
echo.
echo Done! Your app is here:  %~dp0dist\Birby.exe
explorer "%~dp0dist"
pause
exit /b 0
:fail
echo.
echo Build failed - scroll up to see the error.
pause
exit /b 1
