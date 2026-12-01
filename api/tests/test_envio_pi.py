"""B4: o envio da Pi (backend/envio_nuvem.py) contra a API de verdade (FastAPI com RTDB e bucket falsos).

Rede simulada: a Pi chama a API por uma "sessão" que repassa ao TestClient, pode ficar sem rede,
forçar respostas (401, 403, 422, 503) e emitir tokens como o securetoken do Firebase."""
from datetime import datetime, timezone
import functools
import hashlib
from io import BytesIO
import json
import sqlite3

import numpy as np
from PIL import Image
import pytest
from fastapi.testclient import TestClient

from api.autenticacao import Identidade
from api.main import criar_app
from api.repositorio import FirebaseRepositorio
from api.servicos import Servico
from conftest import AGORA, CALIBRACAO, TOKENS, BucketFalso, RTDBFalso, VerificadorFalso, medicao, metadados, png_base64

import analysis_store
from envio_nuvem import EnvioNuvem, Tokens, LOTE

API = 'https://iarah-api-teste.run.app'
BASE_MS = 1_793_870_000_000


@functools.lru_cache
def original_c270():
    """JPEG 1280×960 com ~210 KB, como os originais da C270 medidos no ensaio de câmera."""
    rng = np.random.default_rng(1)
    y, x = np.mgrid[0:960, 0:1280]
    base = np.stack([(x/5) % 256, (y/4) % 256, ((x+y)/7) % 256], -1)
    pixels = np.clip(base + rng.normal(0, 6, base.shape), 0, 255).astype(np.uint8)
    melhor = None
    for qualidade in range(80, 92):
        buffer = BytesIO()
        Image.fromarray(pixels).save(buffer, 'JPEG', quality=qualidade)
        if melhor is None or abs(len(buffer.getvalue()) - 210_000) < abs(len(melhor) - 210_000):
            melhor = buffer.getvalue()
    return melhor


class Resposta:
    def __init__(self, status, content=b'', headers=None):
        self.status_code, self.content, self.headers = status, content, headers or {}

    def json(self):
        return json.loads(self.content)

    @property
    def text(self):
        return self.content.decode()


class Rede:
    def __init__(self, api, token='tok-pi-001'):
        self.api, self.token = api, token
        self.fora = False
        self.forcar = []          # [método, prefixo do caminho, status, vezes (None = sempre)]
        self.refresh_recusado = False
        self.log = []             # (método, caminho, bytes do corpo, status)
        self.renovacoes = 0

    def request(self, metodo, url, headers=None, data=None, timeout=None):
        assert timeout == (10, 40)
        if self.fora:
            raise ConnectionError('sem rede')
        if url.startswith(Tokens.URL):
            self.renovacoes += 1
            if self.refresh_recusado:
                return Resposta(400, b'{"error":{"message":"TOKEN_EXPIRED"}}')
            return Resposta(200, json.dumps(dict(id_token=self.token, expires_in='3600', refresh_token='refresh-1')).encode())
        caminho = url[len(API):]
        for regra in self.forcar:
            if metodo == regra[0] and caminho.startswith(regra[1]) and regra[3] != 0:
                if regra[3] is not None:
                    regra[3] -= 1
                self.log.append((metodo, caminho, len(data or b''), regra[2]))
                return Resposta(regra[2], b'{"erro":"forcado"}')
        r = self.api.request(metodo, caminho, headers=headers, content=data)
        self.log.append((metodo, caminho, len(data or b''), r.status_code))
        return Resposta(r.status_code, r.content, r.headers)   # sem diferenciar maiúsculas, como no requests

    def chamadas(self, metodo=None, prefixo=''):
        return [c for c in self.log if (metodo is None or c[0] == metodo) and c[1].startswith(prefixo)]


class Relogio:
    def __init__(self):
        self.t = AGORA

    def __call__(self):
        return self.t


class Pi:
    """Estado local da Raspberry: config.json, filas da API local e das análises, originais em disco."""

    def __init__(self, raiz, rede, relogio, dispositivo_nuvem='pi-001'):
        self.raiz, self.rede, self.relogio = raiz, rede, relogio
        (raiz/'raspberry').mkdir()
        self.config = raiz/'raspberry/config.json'
        self.config.write_text(json.dumps(dict(device_id='pi-001', interval_seconds=120, scenario='subida',
                                               critical_level_cm=50.0, hysteresis_cm=5.0, runtime_dir='runtime',
                                               api_url='', source_mode='camera', calibration=CALIBRACAO,
                                               sync_mode='cloud_run'), indent=2))
        self.database = raiz/'backend/runtime/received.sqlite3'
        self.database.parent.mkdir(parents=True)
        with sqlite3.connect(self.database) as db:
            db.execute('CREATE TABLE heartbeats (device_id TEXT PRIMARY KEY, received_at TEXT NOT NULL, payload TEXT NOT NULL)')
            db.execute('CREATE TABLE received (device_id TEXT, id TEXT, payload TEXT NOT NULL, digest TEXT NOT NULL, image BLOB NOT NULL, PRIMARY KEY(device_id,id))')
        self.analises = raiz/'runtime/analyses.sqlite3'
        self.originais = raiz/'runtime/originais'
        credencial = dict(api_url=API, api_key='chave-web', device_id=dispositivo_nuvem, project_id='iarah-c569a',
                          refresh_token='refresh-1')
        self.envio = EnvioNuvem(self.config, self.database, self.analises, self.originais, credencial=credencial,
                                sessao=rede, credencial_path=raiz/'runtime/dispositivo-nuvem.json', relogio=relogio)

    def captura(self, nome, ms, com_medicao=False):
        """Como o coletor deixa uma captura da câmera: original em disco, análise na fila e (se calibrada) a medição."""
        conteudo = original_c270()
        dia = datetime.fromtimestamp(ms/1000, timezone.utc).strftime('%Y-%m-%d')
        (self.originais/dia).mkdir(parents=True, exist_ok=True)
        (self.originais/dia/f'{nome}.jpg').write_bytes(conteudo)
        meta = metadados(nome, ms, 'camera')
        meta['capture'].update(original_path=f'originais/{dia}/{nome}.jpg', original_sha256=hashlib.sha256(conteudo).hexdigest(),
                               original_bytes=len(conteudo), resolution=[1280, 960])
        # Imagens do resultado no plano de análise 256×256 (ia/inference.py); o original 1280×960 fica em disco.
        resultado = dict(image_base64=png_base64(), mask_base64=png_base64((0, 0, 0)), overlay_base64=png_base64((10, 120, 200)))
        with analysis_store.connection(self.analises) as db:
            db.execute('INSERT INTO analyses (project_id,device_id,id,metadata,result) VALUES (?,?,?,?,?)',
                       ('iarah-c569a', 'pi-001', nome, json.dumps(meta), json.dumps(resultado)))
        if com_medicao:
            with sqlite3.connect(self.database) as db:
                db.execute('INSERT INTO received VALUES (?,?,?,?,?)', ('pi-001', nome, json.dumps(medicao(nome, ms=ms)), 'x', b''))

    def heartbeat(self, idade_s=5):
        momento = datetime.fromtimestamp(self.relogio() - idade_s, timezone.utc).isoformat()
        dados = dict(device_id='pi-001', interval_seconds=120, critical_level_cm=50.0, hysteresis_cm=5.0, pending=0,
                     sampled_at=momento, source_mode='camera', calibration=CALIBRACAO, last_success=momento, last_error='',
                     camera_status='ok', camera_failures=0, camera_last_error='', model='unet_iarah_resnet_final.tflite',
                     model_error='', last_analysis=momento, analysis_pending=0, disk_free_bytes=10, disk_total_bytes=20, cpu_c=51.2)
        with sqlite3.connect(self.database) as db:
            db.execute('INSERT INTO heartbeats VALUES (?,?,?) ON CONFLICT(device_id) DO UPDATE SET received_at=excluded.received_at, payload=excluded.payload',
                       ('pi-001', momento, json.dumps(dados)))

    def status_analises(self):
        with analysis_store.connection(self.analises) as db:
            return dict(db.execute('SELECT id, status FROM analyses').fetchall())

    def ciclos_ate(self, segundos, passo=15):
        resumo = None
        fim = self.relogio.t + segundos
        while self.relogio.t < fim:
            resumo = self.envio.ciclo()
            self.relogio.t += passo
        return resumo


@pytest.fixture
def nuvem():
    rtdb, bucket = RTDBFalso(), BucketFalso()
    api = TestClient(criar_app(Servico(FirebaseRepositorio(rtdb, 'app', bucket), relogio=lambda: AGORA), VerificadorFalso()))
    return rtdb, bucket, api


@pytest.fixture
def pi(tmp_path, nuvem):
    rede, relogio = Rede(nuvem[2]), Relogio()
    return Pi(tmp_path, rede, relogio)


def test_ciclo_completo_com_original_real_de_210_kb(pi, nuvem):
    rtdb, bucket, _ = nuvem
    for i in range(3):
        pi.captura(f'c{i}', BASE_MS + i*120_000, com_medicao=i < 2)
    pi.heartbeat()
    fila = pi.envio.ciclo()
    caminhos = [(m, c.split('/')[2] if c.count('/') > 1 else c) for m, c, _, _ in pi.rede.log]
    assert caminhos[:2] == [('GET', 'configuracao'), ('PUT', 'configuracao')]
    analises = pi.rede.chamadas('POST', '/v1/analises')
    originais = pi.rede.chamadas('PUT', '/v1/analises/')
    assert [c[3] for c in analises] == [201]*3 and all(c[2] < 128_000 for c in analises)
    assert [c[3] for c in pi.rede.chamadas('POST', '/v1/medicoes')] == [201]*2
    assert [c[3] for c in originais] == [201]*3
    assert all(190_000 <= c[2] <= 230_000 for c in originais), [c[2] for c in originais]
    assert pi.rede.log.index(originais[0]) > pi.rede.log.index(pi.rede.chamadas('POST', '/v1/medicoes')[-1])
    assert len([n for n in bucket.objetos if n.startswith('originais/')]) == 3
    assert len([n for n in bucket.objetos if n.startswith('mascaras/')]) == 3   # item 19: máscara de cada captura
    conteudo, tipo = bucket.objetos['originais/pi-001/2026-11-05/c0.jpg']
    assert conteudo == original_c270() and tipo == 'image/jpeg'
    assert rtdb.data['analises']['pi-001']['c0']['imagem_url'].endswith('/originais/pi-001/2026-11-05/c0.jpg')
    assert rtdb.data['medicoes']['pi-001']['c1']['imagem_url'].endswith('/c1.jpg')
    assert 'c0' in rtdb.data['galeria']['pi-001']
    assert rtdb.data['configuracoes']['pi-001']['interval_seconds'] == 120
    beat = rtdb.data['dispositivos']['pi-001']
    assert beat['fila_nuvem']['analises_pendentes'] == 0 and beat['cpu_c'] == 51.2
    assert any(e['tipo'] == 'reinicio_sincronizador' for e in rtdb.data['eventos']['pi-001'].values())
    assert set(pi.status_analises().values()) == {'sent'}
    assert fila['originais_pendentes'] == 0 and not fila['bloqueado']
    # Próximo ciclo: nada a enviar; heartbeat e configuração só nos intervalos (60 s, 5 min).
    pi.rede.log.clear()
    pi.relogio.t += 15
    pi.envio.ciclo()
    assert pi.rede.log == []


def test_fila_de_30_min_sem_rede_originais_na_segunda_passada(pi, nuvem):
    rtdb, bucket, _ = nuvem
    pi.envio.ciclo()          # semeia a configuração com rede
    pi.rede.log.clear()
    pi.rede.fora = True
    for i in range(15):       # 30 min de capturas a cada 120 s, sem rede
        pi.captura(f'f{i:02d}', BASE_MS + i*120_000, com_medicao=True)
        pi.ciclos_ate(120)
    fila = pi.envio.fila()
    assert fila['analises_pendentes'] == 15 and fila['medicoes_pendentes'] == 15
    assert set(pi.status_analises().values()) == {'pending'}       # nada descartado
    assert pi.envio._ler('espera')['n'] <= 10                      # espera crescente: poucas tentativas em 30 min
    # Rede volta. As tentativas seguem a espera (até 10 min); as análises saem antes de qualquer original.
    pi.rede.fora = False
    pi.heartbeat()
    pi.ciclos_ate(15*60)
    log = pi.rede.log
    analises = pi.rede.chamadas('POST', '/v1/analises')
    medicoes = pi.rede.chamadas('POST', '/v1/medicoes')
    originais = pi.rede.chamadas('PUT', '/v1/analises/')
    assert len(analises) == 15 and len(medicoes) == 15 and len(originais) == 15
    assert log.index(analises[-1]) < log.index(originais[0]) and log.index(medicoes[-1]) < log.index(originais[0])
    assert len({c for c in originais if c[3] == 201}) == 15 and len([n for n in bucket.objetos if n.startswith('originais/')]) == 15
    assert len(rtdb.data['analises']['pi-001']) == 15 and len(rtdb.data['medicoes']['pi-001']) == 15
    assert pi.envio.fila()['originais_pendentes'] == 0
    assert LOTE >= 15         # as 15 análises cabem num ciclo: o original não atrasa a fila principal


def test_401_renova_o_token_e_repete_uma_vez(pi):
    pi.captura('a1', BASE_MS)
    pi.envio.ciclo()
    pi.relogio.t += 15
    pi.captura('a2', BASE_MS + 120_000)
    pi.rede.forcar.append(['POST', '/v1/analises', 401, 1])
    antes = pi.rede.renovacoes
    pi.envio.ciclo()
    assert pi.rede.renovacoes == antes + 1
    assert pi.status_analises() == {'a1': 'sent', 'a2': 'sent'}
    assert not pi.envio.fila()['bloqueado']


def test_403_pausa_a_fila_inteira_sem_descartar_e_retoma(pi, nuvem):
    rtdb = nuvem[0]
    pi.rede.forcar.append(['POST', '/v1/analises', 403, None])
    pi.captura('b1', BASE_MS, com_medicao=True)
    pi.captura('b2', BASE_MS + 120_000)
    fila = pi.envio.ciclo()
    assert fila['bloqueado'] and 'HTTP 403' in fila['motivo_bloqueio']
    assert set(pi.status_analises().values()) == {'pending'} and fila['medicoes_pendentes'] == 1
    pi.rede.log.clear()
    pi.ciclos_ate(285)                      # pausada: nenhuma chamada antes de 5 min
    assert pi.rede.log == []
    pi.rede.forcar.clear()
    pi.heartbeat()
    pi.ciclos_ate(60)
    assert pi.status_analises() == {'b1': 'sent', 'b2': 'sent'}
    tipos = [e['tipo'] for e in rtdb.data['eventos']['pi-001'].values()]
    assert 'envio_bloqueado_autenticacao' in tipos and 'envio_retomado' in tipos
    assert not pi.envio.fila()['bloqueado']


def test_refresh_token_recusado_pausa_sem_descartar(pi):
    pi.rede.refresh_recusado = True
    pi.captura('r1', BASE_MS)
    fila = pi.envio.ciclo()
    assert fila['bloqueado'] and 'Renovação do token recusada' in fila['motivo_bloqueio']
    assert pi.status_analises() == {'r1': 'pending'}
    assert pi.rede.chamadas() == []        # nada chegou à API sem token


def test_422_rejeita_depois_de_3_tentativas_e_a_fila_segue(pi, nuvem):
    rtdb = nuvem[0]
    pi.envio.ciclo()
    pi.captura('m1', BASE_MS, com_medicao=True)
    pi.rede.forcar.append(['POST', '/v1/medicoes', 422, None])
    for _ in range(3):
        pi.relogio.t += 15
        pi.envio.ciclo()
    assert pi.rede.chamadas('POST', '/v1/medicoes') and len(pi.rede.chamadas('POST', '/v1/medicoes')) == 3
    with sqlite3.connect(pi.database) as db:
        assert db.execute("SELECT status FROM firebase_exports WHERE id='m1'").fetchone()[0] == 'rejeitado'
    assert pi.status_analises() == {'m1': 'sent'}
    pi.relogio.t += 15
    pi.envio.ciclo()
    assert len(pi.rede.chamadas('POST', '/v1/medicoes')) == 3           # não tenta de novo
    eventos = [e for e in rtdb.data['eventos']['pi-001'].values() if e['tipo'] == 'envio_rejeitado']
    assert eventos and eventos[0]['detalhes']['status'] == 422


def test_503_espera_crescente_sem_contar_tentativa(pi):
    pi.rede.forcar.append(['GET', '/v1/configuracao', 503, None])
    esperas = []
    for _ in range(6):
        pi.envio.ciclo()
        espera = pi.envio._ler('espera')
        esperas.append(round(espera['proxima'] - pi.relogio.t))
        pi.relogio.t = espera['proxima']
    assert esperas == [15, 30, 60, 120, 240, 480]
    pi.envio.ciclo()
    assert round(pi.envio._ler('espera')['proxima'] - pi.relogio.t) == 600   # teto de 10 min
    with sqlite3.connect(pi.envio.estado_path) as db:
        assert db.execute('SELECT COUNT(*) FROM tentativas').fetchone()[0] == 0


def test_configuracao_da_nuvem_aplicada_e_confirmada_a_cada_5_min(pi, nuvem):
    rtdb = nuvem[0]
    pi.envio.ciclo()                                   # semeia
    atual = rtdb.data['configuracoes']['pi-001']
    rtdb.data['configuracoes']['pi-001'] = dict(atual, interval_seconds=300, critical_level_cm=60.0, revision='rev-painel')
    pi.relogio.t += 15
    pi.ciclos_ate(270)                                 # até 4 min 45 s depois da semeadura
    assert json.loads(pi.config.read_text())['interval_seconds'] == 120   # só consulta a cada 5 min
    pi.ciclos_ate(30)
    local = json.loads(pi.config.read_text())
    assert local['interval_seconds'] == 300 and local['critical_level_cm'] == 60.0 and local['device_id'] == 'pi-001'
    assert pi.rede.chamadas('POST', '/v1/configuracao/confirmacao')[-1][3] == 204
    pi.rede.log.clear()
    pi.ciclos_ate(300)
    consultas = pi.rede.chamadas('GET', '/v1/configuracao')
    assert [c[3] for c in consultas] == [304]           # If-None-Match: nada a baixar
    assert json.loads(pi.config.read_text())['interval_seconds'] == 300


def test_heartbeat_velho_nao_renova_o_conectado_do_painel(pi, nuvem):
    pi.heartbeat(idade_s=200)                          # coletor parado há mais de 150 s
    pi.envio.ciclo()
    assert pi.rede.chamadas('POST', '/v1/heartbeat') == []
    pi.heartbeat(idade_s=3)
    pi.relogio.t += 60
    pi.envio.ciclo()
    assert [c[3] for c in pi.rede.chamadas('POST', '/v1/heartbeat')] == [204]


def test_pi_envia_como_pi_teste_nuvem_sem_mudar_o_device_id_local(tmp_path, nuvem, monkeypatch):
    rtdb, bucket, api = nuvem
    monkeypatch.setitem(TOKENS, 'tok-pi-teste-nuvem', Identidade('uid-9', 'pi-teste-nuvem'))
    rede, relogio = Rede(api, token='tok-pi-teste-nuvem'), Relogio()
    pi = Pi(tmp_path, rede, relogio, dispositivo_nuvem='pi-teste-nuvem')
    pi.captura('t1', BASE_MS, com_medicao=True)
    pi.heartbeat()
    pi.envio.ciclo()
    assert set(rtdb.data['analises']) == {'pi-teste-nuvem'} and set(rtdb.data['medicoes']) == {'pi-teste-nuvem'}
    assert set(rtdb.data['dispositivos']) == {'pi-teste-nuvem'}
    assert sorted(bucket.objetos) == ['mascaras/pi-teste-nuvem/2026-11-05/t1.png', 'originais/pi-teste-nuvem/2026-11-05/t1.jpg']
    assert json.loads(pi.config.read_text())['device_id'] == 'pi-001'
    assert pi.status_analises() == {'t1': 'sent'}
