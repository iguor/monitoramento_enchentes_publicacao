"""Configuração do SDK oficial, compartilhada por processos confiáveis do servidor."""
from dataclasses import dataclass,field
import hashlib
import json
import os
from pathlib import Path
import re
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent


@dataclass(frozen=True)
class Settings:
    project_id: str
    database_url: str
    web_api_key: str = ''
    storage_bucket: str = ''
    service_account: str = ''
    service_account_json: str = field(default='',repr=False)

    @classmethod
    def load(cls):
        path = Path(os.environ.get('FIREBASE_CONFIG_FILE', str(ROOT/'runtime/firebase-config.json')))
        data = json.loads(path.read_text(encoding='utf-8-sig')) if path.exists() else {}
        values = {key: os.environ.get('FIREBASE_'+key.upper(), data.get(key, '')) for key in cls.__dataclass_fields__}
        result = cls(**values)
        if not re.fullmatch(r'[a-z][a-z0-9-]{4,61}[a-z0-9]', result.project_id):
            raise ValueError('Configure o ID do projeto Firebase em runtime/firebase-config.json.')
        url = urlsplit(result.database_url)
        if url.scheme != 'https' or not url.hostname or not (url.hostname.endswith('.firebaseio.com') or url.hostname.endswith('.firebasedatabase.app')) or url.username or url.query or url.fragment or url.path not in ('', '/'):
            raise ValueError('Configure a URL HTTPS do Realtime Database.')
        if result.storage_bucket and not re.fullmatch(r'[a-z0-9][a-z0-9._-]{1,220}', result.storage_bucket):
            raise ValueError('Nome de bucket inválido; informe apenas o nome, sem gs://.')
        return result


def app(settings):
    import firebase_admin
    from firebase_admin import credentials
    # Reutiliza o cliente do SDK entre sessões, sem compartilhar tokens de usuários.
    name = 'iarah-' + hashlib.sha256((repr(settings)+settings.service_account_json).encode()).hexdigest()[:16]
    try:
        return firebase_admin.get_app(name)
    except ValueError:
        credential = (credentials.Certificate(json.loads(settings.service_account_json)) if settings.service_account_json
                      else credentials.Certificate(settings.service_account) if settings.service_account else credentials.ApplicationDefault())
        if (settings.service_account or settings.service_account_json) and credential.project_id != settings.project_id:
            raise ValueError('A conta de serviço pertence a outro projeto Firebase.')
        return firebase_admin.initialize_app(credential, {
            'projectId': settings.project_id, 'databaseURL': settings.database_url,
            'storageBucket': settings.storage_bucket or None, 'httpTimeout': 10}, name=name)


def identifier(value):
    if not isinstance(value, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,100}', value):
        raise ValueError('Identificador inválido')
    return value
