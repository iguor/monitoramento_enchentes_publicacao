"""Ajusta o caminho da chave Firebase no config enviado do Windows para o caminho da Raspberry."""
import json
from pathlib import Path

root = Path(__file__).resolve().parents[1]
config = root / 'runtime' / 'firebase-config.json'
account = root / 'runtime' / 'firebase' / 'service-account.json'
data = json.loads(config.read_text(encoding='utf-8'))
data['service_account'] = str(account)
config.write_text(json.dumps(data, indent=2), encoding='utf-8')
print('service_account ->', account)
