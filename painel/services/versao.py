"""Versão do código em execução: commit do checkout (o Streamlit Cloud publica um clone do repositório)."""
from datetime import datetime
from functools import lru_cache
from pathlib import Path
import re
import subprocess

RAIZ = Path(__file__).resolve().parents[2]
HASH = re.compile(r'[0-9a-f]{40}')


def _pelo_git(raiz):
    """(hash curto, data do commit AAAA-MM-DD) pelo executável git; None se não houver git ou repositório."""
    try:
        saida = subprocess.run(['git', '-C', str(raiz), 'log', '-1', '--format=%h %cs'], capture_output=True,
                               text=True, timeout=3, check=True).stdout.split()
    except (OSError, subprocess.SubprocessError):
        return None
    return (saida[0], saida[1]) if len(saida) == 2 else None


def _pelos_arquivos(raiz):
    """Hash curto lendo .git/HEAD e a referência (solta ou em packed-refs), sem o executável git."""
    git = raiz/'.git'
    try:
        head = (git/'HEAD').read_text().strip()
        if HASH.fullmatch(head):
            return head[:7]
        ref = head.removeprefix('ref: ').strip()
        arquivo = git/ref
        if arquivo.is_file():
            valor = arquivo.read_text().strip()
        else:
            valor = next((linha.split()[0] for linha in (git/'packed-refs').read_text().splitlines()
                          if linha.endswith(' ' + ref)), '')
    except (OSError, ValueError):
        return None
    return valor[:7] if HASH.fullmatch(valor) else None


@lru_cache(maxsize=4)
def versao_codigo(raiz=RAIZ):
    """'5e3b99b (23/11/2026)', só o hash se a data não puder ser lida, ou 'não identificada'."""
    raiz = Path(raiz)
    pelo_git = _pelo_git(raiz)
    if pelo_git:
        curto, dia = pelo_git
        try:
            return f"{curto} ({datetime.strptime(dia, '%Y-%m-%d').strftime('%d/%m/%Y')})"
        except ValueError:
            return curto
    return _pelos_arquivos(raiz) or 'não identificada'
