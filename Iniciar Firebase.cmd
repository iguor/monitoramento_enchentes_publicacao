@echo off
setlocal
cd /d "%~dp0"
set MONITORAMENTO_AUTH=firebase
set MONITORAMENTO_FONTE=firebase
"ia\.venv\Scripts\python.exe" -m streamlit run app.py --server.address=127.0.0.1 --server.port=8511
endlocal
pause
