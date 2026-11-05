"""Executa as suítes locais com o mesmo Python e os diretórios corretos."""
from pathlib import Path
import re
import subprocess
import sys
import os

ROOT = Path(__file__).resolve().parents[1]
if __name__ == '__main__':
    failures, total, skipped = [], 0, 0
    for folder in ('raspberry', 'painel', 'deploy', 'ia', 'backend'):
        env = dict(os.environ, PYTHONPATH=str(ROOT/folder)+os.pathsep+str(ROOT), PYTHONUTF8='1')
        # Não permite que configurações pessoais de conexão afetem testes de UI.
        env.pop('MONITORAMENTO_API_URL', None)
        env.pop('MONITORAMENTO_AUTH', None)
        env.pop('MONITORAMENTO_FONTE', None)
        env.pop('MONITORAMENTO_DEPLOYMENT', None)
        result = subprocess.run([sys.executable, '-m', 'unittest', 'discover', '-s', 'tests', '-v'], cwd=ROOT/folder,
                                env=env, capture_output=True, text=True, encoding='utf-8', errors='replace')
        sys.stdout.write(result.stdout)
        sys.stdout.write(result.stderr)
        ran = re.findall(r'^Ran (\d+) tests?', result.stderr, re.M)
        skip = re.findall(r'skipped=(\d+)', result.stderr)
        total += int(ran[-1]) if ran else 0
        skipped += int(skip[-1]) if skip else 0
        if result.returncode:
            failures.append(folder)
    # API da nuvem: pytest no ambiente próprio (.venv-api, Python 3.13, mesmo da imagem).
    api_python = ROOT/'.venv-api'/('Scripts/python.exe' if os.name == 'nt' else 'bin/python')
    if api_python.exists():
        env = dict(os.environ, PYTHONUTF8='1')
        result = subprocess.run([str(api_python), '-m', 'pytest', 'api/tests', '-q', '-p', 'no:cacheprovider',
                                 '-W', 'ignore::DeprecationWarning'], cwd=ROOT, env=env, capture_output=True,
                                text=True, encoding='utf-8', errors='replace')
        sys.stdout.write(result.stdout[-3000:])
        passed = re.findall(r'(\d+) passed', result.stdout)
        total += int(passed[-1]) if passed else 0
        if result.returncode:
            failures.append('api')
    else:
        print('\nAPI da nuvem: .venv-api ausente; testes da API não executados (ver docs/NUVEM.md).')
        failures.append('api (sem .venv-api)')
    print(f'\nResumo: {total} testes, {total-skipped} executados, {skipped} pulados.')
    if skipped:
        print('Pulados exigem o runtime de IA e o modelo final: '
              r'.venv-otimizar\Scripts\python.exe -m unittest ia.tests.test_modelo_real -v')
    print('Falhas: '+', '.join(failures) if failures else 'Todas as suítes passaram.')
    raise SystemExit(bool(failures))
