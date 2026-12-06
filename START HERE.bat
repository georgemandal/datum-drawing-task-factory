@echo off
cd /d "%~dp0"
set PY=python
where py >nul 2>nul && set PY=py
%PY% -c "import tkinter" >nul 2>nul
if errorlevel 1 (
  echo The window could not be opened on this computer, so the text version will run.
  %PY% -c "import matplotlib, numpy, openpyxl, PIL" >nul 2>nul
  if errorlevel 1 %PY% -m pip install -r requirements.txt
  %PY% src\app.py %*
  echo.
  pause
  exit /b
)
where pyw >nul 2>nul && (start "" pyw src\bootstrap.pyw) || (start "" pythonw src\bootstrap.pyw)
