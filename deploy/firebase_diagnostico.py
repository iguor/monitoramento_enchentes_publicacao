"""Diagnóstico por etapas, sem imprimir chaves, tokens ou conteúdo privado."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def stage(name):
    from firebase_support import Settings, app
    settings = Settings.load()
    application = app(settings)
    if name == 'auth':
        from firebase_admin import auth
        user = auth.get_user_by_email('igor2014.io@gmail.com', app=application)
        print(json.dumps(dict(conta_habilitada=not user.disabled,
                              administrador=(user.custom_claims or {}).get('admin') is True)))
    elif name == 'database':
        from firebase_admin import db
        summary = {}
        for node in ('analises', 'medicoes', 'previews', 'dispositivos', 'configuracoes'):
            value = db.reference(node+'/pi-001', app=application).get(shallow=True)
            summary[node] = len(value) if isinstance(value, dict) else bool(value)
        print(json.dumps(summary))
    elif name == 'storage':
        if not settings.storage_bucket:
            print('Storage não configurado. Apenas prévias limitadas no Realtime Database.')
        else:
            from firebase_admin import storage
            print('Bucket acessível: '+str(storage.bucket(app=application).exists(timeout=10)))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--stage', choices=['auth', 'database', 'storage'], help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.stage:
        try:
            stage(args.stage)
        except Exception as exc:
            # Mensagens do SDK podem conter URLs com chave; exponha apenas a classe.
            print('Falha: '+type(exc).__name__)
            raise SystemExit(1)
    else:
        for name in ('auth', 'database', 'storage'):
            started = time.monotonic()
            try:
                result = subprocess.run([sys.executable, __file__, '--stage', name],
                                        capture_output=True, text=True, timeout=30)
                print(f'{name}: {result.stdout.strip()} ({time.monotonic()-started:.1f}s)', flush=True)
            except subprocess.TimeoutExpired:
                print(f'{name}: TIMEOUT de 30 segundos; conexão/credenciais precisam de verificação.', flush=True)
