@echo off
rem flash-all.cmd -- Windows launcher for flash-all.py (the 4-round-checked flasher).
rem Requires Python 3 on PATH (py or python).
setlocal
set HERE=%~dp0
where py >nul 2>nul && (py "%HERE%flash-all.py" %* & goto :done)
where python >nul 2>nul && (python "%HERE%flash-all.py" %* & goto :done)
echo ERROR: Python 3 not found. Install it from https://www.python.org/downloads/
exit /b 1
:done
exit /b %errorlevel%
