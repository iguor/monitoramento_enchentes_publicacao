"""Custom claim {"dispositivo": "<id>"} nas contas de dispositivo do Firebase Auth (B3).

Uso (na raiz do repositório, com a .venv):
  .venv\\Scripts\\python.exe deploy\\nuvem\\claims_dispositivo.py                  # só confere (padrão)
  .venv\\Scripts\\python.exe deploy\\nuvem\\claims_dispositivo.py --aplicar        # grava as claims
  .venv\\Scripts\\python.exe deploy\\nuvem\\claims_dispositivo.py --testar pi-teste-nuvem

- Contas: <id>@iarah.dispositivo, criadas pelo Igor no console. O script não cria contas nem troca senhas.
- Preserva as outras claims; recusa conta que já tenha "admin" (dispositivo não pode ser administrador).
- --testar pede a senha (campo oculto), faz login pela REST do Auth e confere a claim no ID token.
  A senha e os tokens nunca são impressos nem gravados.
"""
import argparse
import getpass
import json
from pathlib import Path
import sys
import urllib.request

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

DISPOSITIVOS = ('pi-teste-nuvem', 'pi-001', 'pi-campo-01')
DOMINIO = 'iarah.dispositivo'


def plano(atuais):
    """atuais: {id: claims atuais ou None se a conta não existe} -> {id: (situação, claims novas ou None)}."""
    resultado = {}
    for ident in DISPOSITIVOS:
        claims = atuais.get(ident)
        if claims is None:
            resultado[ident] = ('conta inexistente', None)
        elif claims.get('admin'):
            resultado[ident] = ('recusada: conta com admin', None)
        elif claims.get('dispositivo') == ident:
            resultado[ident] = ('já configurada', None)
        else:
            resultado[ident] = ('a aplicar', dict(claims, dispositivo=ident))
    return resultado


def testar(settings, ident):
    senha = getpass.getpass(f'Senha de {ident}@{DOMINIO} (campo oculto): ')
    corpo = json.dumps(dict(email=f'{ident}@{DOMINIO}', password=senha, returnSecureToken=True)).encode()
    pedido = urllib.request.Request('https://identitytoolkit.googleapis.com/v1/accounts:signInWithPassword?key='
                                    + settings.web_api_key, corpo, {'Content-Type': 'application/json'})
    try:
        with urllib.request.urlopen(pedido, timeout=15) as resposta:
            token = json.load(resposta)['idToken']
    except Exception:
        return 'login recusado (confira a senha)'
    from firebase_admin import auth
    from firebase_support import app
    claims = auth.verify_id_token(token, app=app(settings))
    return 'claim ok' if claims.get('dispositivo') == ident else 'token sem a claim (aplique e faça login de novo)'


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--aplicar', action='store_true')
    parser.add_argument('--testar', choices=DISPOSITIVOS)
    args = parser.parse_args()
    from firebase_admin import auth
    from firebase_support import Settings, app
    settings = Settings.load()
    aplicativo = app(settings)
    if args.testar:
        print(f'{args.testar}: {testar(settings, args.testar)}')
        raise SystemExit
    atuais, uids = {}, {}
    for ident in DISPOSITIVOS:
        try:
            usuario = auth.get_user_by_email(f'{ident}@{DOMINIO}', app=aplicativo)
            atuais[ident], uids[ident] = dict(usuario.custom_claims or {}), usuario.uid
        except auth.UserNotFoundError:
            atuais[ident] = None
    for ident, (situacao, novas) in plano(atuais).items():
        if novas is not None and args.aplicar:
            auth.set_custom_user_claims(uids[ident], novas, app=aplicativo)
            situacao = 'aplicada (vale no próximo login do dispositivo)'
        atual = 'sem conta' if atuais[ident] is None else json.dumps(atuais[ident], ensure_ascii=False)
        print(f'{ident}@{DOMINIO}: {situacao} · claims antes: {atual}')
    if not args.aplicar:
        print('Só conferência. Para gravar: --aplicar')
