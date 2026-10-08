"""Entrada compatível para executar o painel a partir da raiz do repositório."""
from pathlib import Path
import runpy
import sys

PANEL = Path(__file__).resolve().parent / "painel"
if str(PANEL) not in sys.path:
    sys.path.insert(0, str(PANEL))
runpy.run_path(str(PANEL / "app.py"), run_name="__main__")
