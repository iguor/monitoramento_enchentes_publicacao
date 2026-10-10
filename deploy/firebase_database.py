"""Confere/aplica índices do RTDB sem substituir dados nem permissões."""
import argparse
import json
from datetime import datetime, timezone
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def indexes(document):
    rules = document.setdefault('rules', {})
    for node in ('analises', 'medicoes'):
        device = rules.setdefault(node, {}).setdefault('$device', {})
        existing = device.get('.indexOn', [])
        if isinstance(existing, str):
            existing = [existing]
        device['.indexOn'] = sorted(set(existing) | {'timestamp_ms'})
    return document


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--apply-indexes', action='store_true')
    args = parser.parse_args()
    try:
        from firebase_support import Settings, app
        from google.auth.transport.requests import AuthorizedSession
        settings = Settings.load()
        session = AuthorizedSession(app(settings).credential.get_credential())
        url = settings.database_url.rstrip('/')+'/.settings/rules.json'
        response = session.get(url, timeout=10)
        response.raise_for_status()
        original = response.json()
        candidate = indexes(json.loads(json.dumps(original)))
        if candidate != original and args.apply_indexes:
            backup = ROOT/'runtime/firebase'/('rules-backup-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S')+'.json')
            backup.parent.mkdir(parents=True, exist_ok=True)
            backup.write_text(json.dumps(original, indent=2), encoding='utf-8')
            result = session.put(url, json=candidate, timeout=10)
            result.raise_for_status()
            response = session.get(url, timeout=10)
            response.raise_for_status()
            if response.json() != candidate:
                raise RuntimeError('Rules verification failed')
            print('Índices aplicados e verificados; dados e permissões preservados.')
        elif candidate == original:
            print('Índices de análises e medições já configurados corretamente.')
        else:
            print('Índices pendentes. Execute com --apply-indexes.')
        print('Leitura pública na raiz:', original['rules'].get('.read', False))
        print('Escrita pública na raiz:', original['rules'].get('.write', False))
    except Exception as exc:
        parser.exit(1, 'Verificação não concluída: '+type(exc).__name__+'\n')
