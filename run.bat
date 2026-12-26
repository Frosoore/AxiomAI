@echo off
REM ============================================================
REM Axiom AI - Windows launch script
REM   run.bat         the application in a window
REM   run.bat --web   in the browser
REM   run.bat --cli   in this terminal; also every command: run.bat --cli mods list
REM ============================================================
SETLOCAL

cd /d "%~dp0"

echo --- Axiom AI System Check ---

REM Check for python
where python >nul 2>nul
if %ERRORLEVEL% neq 0 (
    echo ERROR: python not found.
    echo Please install Python 3.14 from python.org
    pause
    exit /b 1
)

REM Check python version
python -c "import sys; sys.exit(not (3, 11) <= sys.version_info[:2] <= (3, 14))"
if %ERRORLEVEL% neq 0 (
    echo ERROR: Axiom needs Python 3.11, 3.12, 3.13 or 3.14. This one is:
    python --version
    echo Please install Python 3.14 from python.org
    pause
    exit /b 1
)

set MODE=desktop
if "%~1"=="--web" set MODE=web
if "%~1"=="--cli" set MODE=cli

REM Virtual environment
set VENV_DIR=.venv

REM It cannot be used any more once the folder was moved or Python removed.
if exist "%VENV_DIR%\Scripts\python.exe" "%VENV_DIR%\Scripts\python.exe" -c "import sys, pip; sys.exit(not (3, 11) <= sys.version_info[:2] <= (3, 14))" >nul 2>nul || del "%VENV_DIR%\Scripts\activate.bat" >nul 2>nul

if not exist "%VENV_DIR%\Scripts\activate.bat" (
    echo Creating virtual environment in %VENV_DIR%...
    if exist "%VENV_DIR%" rd /s /q "%VENV_DIR%"
    python -m venv %VENV_DIR%
)

call "%VENV_DIR%\Scripts\activate.bat"

REM Installed once, and again when the list changes: starting then needs no network.
fc /b requirements.txt "%VENV_DIR%\installed_requirements.txt" >nul 2>nul
if errorlevel 1 (
    echo Installing Python dependencies: several minutes the first time, 1 to 2 GB...
    python -m pip install --upgrade pip
    python -m pip install -r requirements.txt
    if errorlevel 1 (
        echo.
        echo ERROR: the installation failed. Check your internet connection and the free
        echo space on your disk, then start again.
        pause
        exit /b 1
    )
    copy /y requirements.txt "%VENV_DIR%\installed_requirements.txt" >nul
)

echo Running environment validation...
python debug/startup_check.py --%MODE%
if errorlevel 1 (
    pause
    exit /b 1
)

echo Starting Axiom AI...
if "%MODE%"=="web" (
    python main_web.py %2 %3 %4 %5 %6 %7 %8 %9
) else if "%MODE%"=="cli" (
    python -m axiom.cli %2 %3 %4 %5 %6 %7 %8 %9
) else (
    python main.py %*
)

if %ERRORLEVEL% neq 0 (
    echo.
    echo Axiom AI exited with an error.
    pause
)

ENDLOCAL
