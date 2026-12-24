@echo off
setlocal
cd /d "%~dp0"

where pyw >nul 2>nul
if %errorlevel%==0 (
    start "" pyw -3 "%~dp0anti_afk.py"
    exit /b 0
)

where pythonw >nul 2>nul
if %errorlevel%==0 (
    pythonw -c "import sys; sys.exit(0)" >nul 2>nul
    if %errorlevel%==0 (
        start "" pythonw "%~dp0anti_afk.py"
        exit /b 0
    )
)

where py >nul 2>nul
if %errorlevel%==0 (
    py -3 "%~dp0anti_afk.py"
    if %errorlevel% neq 0 pause
    exit /b %errorlevel%
)

where python >nul 2>nul
if %errorlevel%==0 (
    python -c "import sys; sys.exit(0)" >nul 2>nul
    if %errorlevel%==0 (
        python "%~dp0anti_afk.py"
        if %errorlevel% neq 0 pause
        exit /b %errorlevel%
    )
)

echo.
echo [Anti-AFK] Python 3.10+ wurde nicht gefunden.
echo Bitte installiere Python von https://www.python.org/downloads/
echo.
pause
exit /b 1
