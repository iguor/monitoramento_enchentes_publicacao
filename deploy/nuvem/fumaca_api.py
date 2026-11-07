"""Teste de fumaça da API no Cloud Run com a conta de teste pi-teste-nuvem (B3).

Uso (janela própria do PowerShell, na raiz do repositório):
  .venv\\Scripts\\python.exe deploy\\nuvem\\fumaca_api.py
  .venv\\Scripts\\python.exe deploy\\nuvem\\fumaca_api.py --url https://outro-endereco.run.app

Grava só em nós de pi-teste-nuvem (heartbeat, eventos, analises, previews, resumo) e em
originais/pi-teste-nuvem/ no bucket. Pede a senha em campo oculto; senha e token não são impressos.
Imagens geradas aqui (cores lisas), sem relação com capturas reais.
"""
import argparse
import base64
from datetime import datetime, timezone
import getpass
import hashlib
import io
import json
from pathlib import Path
import sys
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

URL_PADRAO = 'https://iarah-api-360690149176.us-central1.run.app'
DISPOSITIVO = 'pi-teste-nuvem'


def imagem(formato, cor, tamanho=(64, 64)):
    from PIL import Image
    saida = io.BytesIO()
    Image.new('RGB', tamanho, cor).save(saida, formato)
    return saida.getvalue()


def chamar(url, metodo, caminho, token, corpo=None, tipo='application/json'):
    dados = json.dumps(corpo).encode() if isinstance(corpo, dict) else corpo
    pedido = urllib.request.Request(url+caminho, dados, method=metodo,
                                    headers=dict({'Content-Type': tipo}, **({'Authorization': 'Bearer '+token} if token else {})))
    try:
        with urllib.request.urlopen(pedido, timeout=60) as resposta:
            return resposta.status, resposta.read().decode()[:300]
    except urllib.error.HTTPError as erro:
        return erro.code, erro.read().decode()[:300]


def login(chave):
    senha = getpass.getpass(f'Senha de {DISPOSITIVO}@iarah.dispositivo (campo oculto): ')
    corpo = json.dumps(dict(email=f'{DISPOSITIVO}@iarah.dispositivo', password=senha, returnSecureToken=True)).encode()
    pedido = urllib.request.Request('https://identitytoolkit.googleapis.com/v1/accounts:signInWithPassword?key='+chave,
                                    corpo, {'Content-Type': 'application/json'})
    with urllib.request.urlopen(pedido, timeout=15) as resposta:
        return json.load(resposta)['idToken']


def principal(url, recusas=False):
    from firebase_support import Settings
    try:
        token = login(Settings.load().web_api_key)
    except Exception:
        print('Login recusado (confira a senha).')
        return 1
    agora = datetime.now(timezone.utc).replace(microsecond=0)
    ms = int(agora.timestamp()*1000)
    ident = ('fumaca-recusa-' if recusas else 'fumaca-') + agora.strftime('%Y%m%dT%H%M%SZ')
    original = imagem('JPEG', (40, 90, 140), (320, 240))
    metadados = dict(id=ident, device_id=DISPOSITIVO, source='ia', source_name='teste de fumaça',
                     timestamp=agora.isoformat(), timestamp_ms=ms, timestamp_kind='processing',
                     processing_site='raspberry', acquisition='images', water_fraction=0.0, inference_ms=0.0,
                     model_sha256='0'*64, calibrated=False, reason='teste de fumaça da API (B3)',
                     images_location='rtdb_preview')
    previa = dict(image_base64=base64.b64encode(imagem('JPEG', (40, 90, 140))).decode(),
                  mask_base64=base64.b64encode(imagem('PNG', (0, 0, 0))).decode(),
                  overlay_base64=base64.b64encode(imagem('JPEG', (40, 90, 140))).decode())
    analise = dict(metadados=metadados, previa=previa, original_sha256=hashlib.sha256(original).hexdigest())
    heartbeat = dict(device_id=DISPOSITIVO, interval_seconds=120, critical_level_cm=0, hysteresis_cm=0, pending=0,
                     sampled_at=agora.isoformat(), source_mode='images', last_error='teste de fumaça')
    evento = dict(eventos=[dict(id=ident, timestamp_ms=ms, tipo='reinicio_sincronizador', severidade='info',
                                mensagem='Teste de fumaça da API (B3)')])
    if recusas:
        outro = dict(heartbeat, device_id='pi-001')
        diferente = imagem('JPEG', (200, 30, 30), (320, 240))
        alterada = dict(analise, metadados=dict(metadados, reason='conteúdo diferente com o mesmo id'))
        passos = [
            ('sem token', 401, lambda: chamar(url, 'POST', '/v1/heartbeat', '', heartbeat)),
            ('corpo de outro dispositivo (pi-001)', 403, lambda: chamar(url, 'POST', '/v1/heartbeat', token, outro)),
            ('análise', 201, lambda: chamar(url, 'POST', '/v1/analises', token, analise)),
            ('reenvio igual', 200, lambda: chamar(url, 'POST', '/v1/analises', token, analise)),
            ('mesmo id com conteúdo diferente', 409, lambda: chamar(url, 'POST', '/v1/analises', token, alterada)),
            ('original com SHA diferente do declarado', 422,
             lambda: chamar(url, 'PUT', f'/v1/analises/{ident}/original', token, diferente, 'image/jpeg')),
        ]
    else:
        passos = [
            ('heartbeat', 204, lambda: chamar(url, 'POST', '/v1/heartbeat', token, heartbeat)),
            ('configuração (ainda não semeada)', 404, lambda: chamar(url, 'GET', '/v1/configuracao', token)),
            ('evento', 200, lambda: chamar(url, 'POST', '/v1/eventos', token, evento)),
            ('análise', 201, lambda: chamar(url, 'POST', '/v1/analises', token, analise)),
            ('original no bucket', 201, lambda: chamar(url, 'PUT', f'/v1/analises/{ident}/original', token, original, 'image/jpeg')),
            ('análise repetida (idempotente)', 200, lambda: chamar(url, 'POST', '/v1/analises', token, analise)),
            ('original repetido', 200, lambda: chamar(url, 'PUT', f'/v1/analises/{ident}/original', token, original, 'image/jpeg')),
        ]
    falhas = 0
    print(f'API: {url} · id do teste: {ident}')
    for nome, esperado, executar in passos:
        status, corpo = executar()
        ok = status == esperado
        falhas += not ok
        print(f'{"OK   " if ok else "FALHA"} {nome}: HTTP {status} (esperado {esperado}) {corpo if corpo and not ok or status in (200, 201) else ""}'.rstrip())
    print('Resultado: todos os passos como esperado.' if not falhas else f'Resultado: {falhas} passo(s) fora do esperado.')
    return 1 if falhas else 0


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--url', default=URL_PADRAO)
    parser.add_argument('--recusas', action='store_true', help='testes de recusa (401, 403, 409, 422)')
    args = parser.parse_args()
    raise SystemExit(principal(args.url.rstrip('/'), args.recusas))
