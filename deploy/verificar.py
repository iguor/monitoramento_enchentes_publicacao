"""Executa as suítes locais com o mesmo Python e os diretórios corretos."""
from pathlib import Path
import subprocess
import sys
import os

ROOT = Path(__file__).resolve().parents[1]
if __name__ == '__main__':
    failures = []
    for folder in ('raspberry', 'painel', 'deploy', 'ia', 'backend'):
        env = dict(os.environ, PYTHONPATH=str(ROOT/folder)+os.pathsep+str(ROOT), PYTHONUTF8='1')
        # Não permite que configurações pessoais de conexão afetem testes de UI.
        env.pop('MONITORAMENTO_API_URL', None)
        env.pop('MONITORAMENTO_AUTH', None)
        env.pop('MONITORAMENTO_FONTE', None)
        env.pop('MONITORAMENTO_DEPLOYMENT', None)
        result = subprocess.run([sys.executable, '-m', 'unittest', 'discover', '-s', 'tests', '-v'], cwd=ROOT/folder, env=env)
        if result.returncode:
            failures.append(folder)
    print('Falhas: '+', '.join(failures) if failures else 'Todas as suítes passaram.')
    raise SystemExit(bool(failures))
