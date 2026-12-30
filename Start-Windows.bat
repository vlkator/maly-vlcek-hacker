@echo off
rem Double-click to play. / Spust dvojklikem.
cd /d "%~dp0"
set "PY=py -3"
%PY% -c "import sys; sys.exit(sys.version_info < (3, 8))" >nul 2>nul && goto run
set "PY=python"
%PY% -c "import sys; sys.exit(sys.version_info < (3, 8))" >nul 2>nul && goto run
echo Chybi Python 3.8+. Nainstaluj ho z https://www.python.org/downloads/ a zkus to znovu.
echo Python 3.8+ is missing. Install it from https://www.python.org/downloads/ and try again.
pause
exit /b 1
:run
%PY% skills\maly-vlcek-hacker\scripts\vlcek_hacker.py %*
pause
