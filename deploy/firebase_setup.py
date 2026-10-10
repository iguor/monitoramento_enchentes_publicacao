"""Configuração local e habilitação explícita do primeiro administrador Firebase."""
import argparse
import getpass
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from firebase_support import Settings, app as firebase_app


def configure():
    path = ROOT/'runtime/firebase-config.json'
    current = json.loads(path.read_text(encoding='utf-8')) if path.exists() else {}
    def prompt(label, field, default=''):
        old = current.get(field, default)
        return input(f'{label} [{old}]: ').strip() or old
    values = dict(project_id=prompt('ID do projeto', 'project_id', 'iarah-c569a'),
                  database_url=prompt('URL do Realtime Database', 'database_url'),
                  web_api_key=getpass.getpass('Web API Key (campo oculto; ENTER preserva a anterior): ').strip() or current.get('web_api_key',''),
                  storage_bucket=prompt('Bucket Storage (vazio mantém imagens locais)', 'storage_bucket'),
                  service_account=prompt('Caminho do JSON de conta de serviço', 'service_account'))
    if not values['web_api_key'] or not values['service_account']:
        raise ValueError('Informe Web API Key e o caminho da conta de serviço.')
    account = Path(values['service_account'].strip(chr(34))).expanduser().resolve()
    if not account.is_file():
        raise ValueError('Arquivo de conta de serviço não encontrado.')
    from firebase_admin import credentials
    certificate = credentials.Certificate(str(account))
    if certificate.project_id != values['project_id']:
        raise ValueError('A conta de serviço pertence a outro projeto.')
    values['service_account'] = str(account)
    # Valida o candidato sem alterar uma configuração existente em caso de erro.
    import tempfile
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode='w', dir=path.parent, encoding='utf-8', delete=False) as stream:
        temporary = Path(stream.name)
        json.dump(values, stream, indent=2)
    previous = os.environ.get('FIREBASE_CONFIG_FILE')
    try:
        os.environ['FIREBASE_CONFIG_FILE'] = str(temporary)
        Settings.load()
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)
        if previous is None:
            os.environ.pop('FIREBASE_CONFIG_FILE', None)
        else:
            os.environ['FIREBASE_CONFIG_FILE'] = previous
    print('Configuração salva em runtime/firebase-config.json. Credenciais não foram exibidas.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--configure', action='store_true')
    parser.add_argument('--grant-admin', metavar='EMAIL', help='Conceder ADM a uma conta já criada no console')
    parser.add_argument('--check', action='store_true', help='Verificar conexão de leitura com Auth e RTDB')
    args = parser.parse_args()
    try:
        if args.configure:
            configure()
        elif args.grant_admin:
            from firebase_admin import auth
            application = firebase_app(Settings.load())
            user = auth.get_user_by_email(args.grant_admin, app=application)
            claims = dict(user.custom_claims or {}, admin=True)
            auth.set_custom_user_claims(user.uid, claims, app=application)
            print('Perfil ADM aplicado. Faça login novamente no painel.')
        elif args.check:
            from firebase_admin import auth, db
            application = firebase_app(Settings.load())
            auth.list_users(max_results=1, app=application)
            db.reference('configuracoes', app=application).get()
            print('Authentication e Realtime Database acessíveis.')
        else:
            parser.print_help()
    except Exception as exc:
        parser.exit(1, f'Configuração não concluída ({type(exc).__name__}). Confira os campos, o projeto e a conexão.\n')
