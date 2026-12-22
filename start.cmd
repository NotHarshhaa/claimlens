@echo off
rem Starts the ClaimLens demo on Windows. Options are passed on, for example:  .\start.cmd --prepare
setlocal
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
  ".venv\Scripts\python.exe" start.py %*
  goto done
)
where uv >nul 2>nul && (
  uv run --no-project python start.py %*
  goto done
)
where py >nul 2>nul && (
  py start.py %*
  goto done
)
python start.py %*
:done
if errorlevel 1 pause
