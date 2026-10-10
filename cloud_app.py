"""Entrada para o Streamlit Community Cloud, independente da Raspberry."""
import os
from pathlib import Path
import runpy

os.environ.setdefault('MONITORAMENTO_AUTH','firebase')
os.environ.setdefault('MONITORAMENTO_FONTE','firebase')
os.environ['MONITORAMENTO_DEPLOYMENT']='cloud'
runpy.run_path(str(Path(__file__).with_name('app.py')),run_name='__main__')
