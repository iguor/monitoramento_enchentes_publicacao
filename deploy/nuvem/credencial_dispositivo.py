"""Cria runtime/dispositivo-nuvem.json na Raspberry (B4). O Igor roda por ssh; a senha é digitada aqui.

Uso, na Pi (pasta do projeto):
  .venv/bin/python deploy/nuvem/credencial_dispositivo.py pi-teste-nuvem
  .venv/bin/python deploy/nuvem/credencial_dispositivo.py pi-001 --api-url https://...run.app

- Faz login de <id>@iarah.dispositivo no Firebase Auth (senha em campo oculto) e grava só o refresh
  token, a Web API Key (pública), o id e o endereço da API, com permissão 600. A senha não é gravada.
- Confere que o token traz a claim dispositivo=<id> e que a API responde em /health.
- A Web API Key vem de runtime/firebase-config.json (campo web_api_key) ou de --api-key.
- Não reinicia serviços nem muda o raspberry/config.json (sync_mode continua como está).
"""
import argparse
import base64
import getpass
import json
from pathlib import Path
import sys
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT/'backend'))
sys.path.insert(0, str(ROOT))

URL_PADRAO = 'https://iarah-api-360690149176.us-central1.run.app'
DISPOSITIVOS = ('pi-teste-nuvem', 'pi-001', 'pi-campo-01')


def claims_do_token(token):
    """Lê o payload do JWT sem verificar a assinatura (quem verifica é a API); serve só para conferir a claim."""
    parte = token.split('.')[1]
    return json.loads(base64.urlsafe_b64decode(parte + '=' * (-len(parte) % 4)))


def chave_web(argumento):
    if argumento:
        return argumento
    caminho = ROOT/'runtime/firebase-config.json'
    try:
        return json.loads(caminho.read_text(encoding='utf-8-sig')).get('web_api_key', '')
    except (OSError, ValueError):
        return ''


def login(chave, ident, senha):
    corpo = json.dumps(dict(email=f'{ident}@iarah.dispositivo', password=senha, returnSecureToken=True)).encode()
    pedido = urllib.request.Request('https://identitytoolkit.googleapis.com/v1/accounts:signInWithPassword?key=' + chave,
                                    corpo, {'Content-Type': 'application/json'})
    with urllib.request.urlopen(pedido, timeout=15) as resposta:
        return json.load(resposta)


def principal(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('dispositivo', choices=DISPOSITIVOS)
    parser.add_argument('--api-url', default=URL_PADRAO)
    parser.add_argument('--api-key', default='')
    parser.add_argument('--destino', type=Path, default=ROOT/'runtime/dispositivo-nuvem.json')
    args = parser.parse_args(argv)
    chave = chave_web(args.api_key)
    if not chave:
        print('Web API Key não encontrada em runtime/firebase-config.json; informe --api-key.')
        return 1
    if args.destino.exists():
        atual = json.loads(args.destino.read_text(encoding='utf-8'))
        print(f'Já existe uma credencial para {atual.get("device_id")}; ela será substituída.')
    senha = getpass.getpass(f'Senha de {args.dispositivo}@iarah.dispositivo (campo oculto): ')
    try:
        resposta = login(chave, args.dispositivo, senha)
    except urllib.error.HTTPError:
        print('Login recusado (confira a senha). Nada foi gravado.')
        return 1
    except OSError as exc:
        print(f'Sem acesso ao Firebase Auth ({type(exc).__name__}). Nada foi gravado.')
        return 1
    finally:
        senha = None
    if claims_do_token(resposta['idToken']).get('dispositivo') != args.dispositivo:
        print('O token não traz a claim dispositivo deste id. Rode claims_dispositivo.py --aplicar no PC. Nada foi gravado.')
        return 1
    try:
        with urllib.request.urlopen(args.api_url.rstrip('/') + '/health', timeout=30) as saude:
            versao = json.load(saude).get('versao')
    except OSError as exc:
        print(f'API sem resposta em /health ({type(exc).__name__}). Nada foi gravado.')
        return 1
    from envio_nuvem import gravar_credencial, carregar_credencial
    gravar_credencial(args.destino, dict(api_url=args.api_url.rstrip('/'), api_key=chave, device_id=args.dispositivo,
                                         project_id='iarah-c569a', refresh_token=resposta['refreshToken']))
    carregar_credencial(args.destino)   # confere permissão 600 e campos
    print(f'Credencial de {args.dispositivo} gravada em {args.destino} (permissão 600). API {args.api_url} versão {versao}.')
    print('O envio só passa a usar a nuvem com sync_mode "cloud_run" no raspberry/config.json e o reinício do enchentes-firebase.')
    return 0


if __name__ == '__main__':
    raise SystemExit(principal())
