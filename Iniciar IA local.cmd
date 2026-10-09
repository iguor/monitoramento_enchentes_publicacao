@echo off
cd /d "%~dp0"
"ia\.venv\Scripts\python.exe" deploy\local.py
pause
