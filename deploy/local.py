"""Inicia API e painel locais para a bancada de IA, sem Raspberry nem túnel SSH."""
import argparse
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--api-port', type=int, default=8010)
    parser.add_argument('--panel-port', type=int, default=8510)
    args = parser.parse_args()
    for port in (args.api_port, args.panel_port):
        with socket.socket() as probe:
            try:
                probe.bind(('127.0.0.1', port))
            except OSError:
                parser.exit(1, f'Porta {port} ocupada. Feche a execução anterior ou escolha outra porta.\n')
    runtime = ROOT/'runtime/local'
    runtime.mkdir(parents=True, exist_ok=True)
    config = runtime/'config.json'
    if not config.exists():
        config.write_text(json.dumps(dict(device_id='laboratorio-ia', scenario='normal',
            interval_seconds=120, critical_level_cm=270, hysteresis_cm=10,
            runtime_dir='collector', api_url=f'http://127.0.0.1:{args.api_port}'), indent=2), encoding='utf-8')
    env = dict(os.environ, MONITORAMENTO_API_URL=f'http://127.0.0.1:{args.api_port}',
               MONITORAMENTO_DEVICE_ID='laboratorio-ia', MONITORAMENTO_IA_PYTHON=sys.executable,
               MONITORAMENTO_API_TOKEN_FILE=str(runtime/'control-token.txt'))
    children = []
    flags = {'creationflags': subprocess.CREATE_NO_WINDOW} if os.name == 'nt' else {}
    try:
        children.append(subprocess.Popen([sys.executable, str(ROOT/'backend/server.py'), '--port', str(args.api_port),
                        '--config', str(config), '--database', str(runtime/'received.sqlite3')], cwd=ROOT, env=env, **flags))
        for _ in range(50):
            if children[0].poll() is not None:
                raise RuntimeError('A API não iniciou.')
            try:
                with urlopen(env['MONITORAMENTO_API_URL']+'/health', timeout=1) as response:
                    if response.status == 200:
                        break
            except OSError:
                time.sleep(.2)
        else:
            raise RuntimeError('API sem resposta.')
        children.append(subprocess.Popen([sys.executable, '-m', 'streamlit', 'run', str(ROOT/'app.py'),
                        '--server.address', '127.0.0.1', '--server.port', str(args.panel_port),
                        '--server.headless', 'true'], cwd=ROOT, env=env, **flags))
        print(f'Abra http://localhost:{args.panel_port} — Ctrl+C encerra API e painel locais.', flush=True)
        print('Dispositivo: laboratorio-ia. Os serviços da Raspberry não são alterados.', flush=True)
        while all(child.poll() is None for child in children):
            time.sleep(1)
        raise RuntimeError('Um dos serviços locais encerrou. Confira a mensagem acima.')
    except KeyboardInterrupt:
        return 0
    finally:
        for child in reversed(children):
            if child.poll() is None:
                child.terminate()
                try:
                    child.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait()


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except (OSError, RuntimeError) as exc:
        raise SystemExit(str(exc))
