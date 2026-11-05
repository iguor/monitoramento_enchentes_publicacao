"""Falsos sem rede (RTDB, bucket, verificador de token) e montagem de cargas como a Pi faz."""
import base64
import copy
from datetime import datetime, timezone
import hashlib
from io import BytesIO
from pathlib import Path
import sys

import numpy as np
from PIL import Image
import pytest

ROOT = Path(__file__).resolve().parents[2]
for caminho in (ROOT, ROOT/'backend'):
    if str(caminho) not in sys.path:
        sys.path.insert(0, str(caminho))

from fastapi.testclient import TestClient  # noqa: E402
from api.autenticacao import ErroAutenticacao, Identidade  # noqa: E402
from api.main import criar_app  # noqa: E402
from api.repositorio import FirebaseRepositorio  # noqa: E402
from api.servicos import Servico  # noqa: E402

AGORA = 1_793_880_000.0  # 05/11/2026 11:20 UTC (capturas dos testes: 05/11 09:13 UTC)
SHA_MODELO = '9f70282ac01183f0db2fe14307ea94fa7e129286fa1182ddff5310dec988be4f'
TOKENS = {'tok-pi-001': Identidade('uid-1', 'pi-001'), 'tok-pi-002': Identidade('uid-2', 'pi-002'),
          'tok-painel': Identidade('uid-3', None)}


def _sem_nulos(valor):
    """O RTDB não guarda null: chaves com None somem (como no Firebase)."""
    if isinstance(valor, dict):
        return {k: _sem_nulos(v) for k, v in valor.items() if v is not None}
    return valor


class RTDBFalso:
    """reference(path, app).get/set/update/delete/transaction, com registro das operações e falhas programadas."""

    def __init__(self):
        self.data = {}
        self.log = []
        self.falhar_em = set()   # (operação, caminho) que levanta erro uma vez

    def reference(self, path, app=None):
        return RefFalsa(self, [p for p in path.strip('/').split('/') if p])

    def no(self, caminho):
        node = self.data
        for parte in [p for p in caminho.strip('/').split('/') if p]:
            if not isinstance(node, dict) or parte not in node:
                return None
            node = node[parte]
        return node


class RefFalsa:
    def __init__(self, db, partes):
        self.db, self.partes = db, partes

    @property
    def caminho(self):
        return '/'.join(self.partes)

    def _talvez_falhar(self, op):
        if (op, self.caminho) in self.db.falhar_em:
            self.db.falhar_em.discard((op, self.caminho))
            raise ConnectionError('falha simulada')

    def get(self, shallow=False):
        self._talvez_falhar('get')
        self.db.log.append(('get', self.caminho))
        return copy.deepcopy(self.db.no(self.caminho))

    def _gravar(self, partes, valor):
        if not partes:
            self.db.data = _sem_nulos(copy.deepcopy(valor)) or {}
            return
        node = self.db.data
        for parte in partes[:-1]:
            node = node.setdefault(parte, {})
        if valor is None:
            node.pop(partes[-1], None)
        else:
            node[partes[-1]] = _sem_nulos(copy.deepcopy(valor))

    def set(self, valor):
        self._talvez_falhar('set')
        self.db.log.append(('set', self.caminho))
        self._gravar(self.partes, valor)

    def update(self, valores):
        self._talvez_falhar('update')
        self.db.log.append(('update', self.caminho))
        for chave, valor in valores.items():
            self._gravar(self.partes + [p for p in chave.split('/') if p], valor)

    def delete(self):
        self._talvez_falhar('delete')
        self.db.log.append(('delete', self.caminho))
        self._gravar(self.partes, None)

    def transaction(self, funcao):
        self._talvez_falhar('transaction')
        self.db.log.append(('transaction', self.caminho))
        valor = funcao(copy.deepcopy(self.db.no(self.caminho)))
        self._gravar(self.partes, valor)
        return valor


class BlobFalso:
    def __init__(self, bucket, nome):
        self.bucket, self.nome = bucket, nome

    def upload_from_string(self, conteudo, content_type=None, if_generation_match=None, timeout=None, retry=None):
        from google.api_core.exceptions import PreconditionFailed
        if if_generation_match == 0 and self.nome in self.bucket.objetos:
            raise PreconditionFailed('existe')
        self.bucket.objetos[self.nome] = (conteudo, content_type)


class BucketFalso:
    name = 'iarah-teste.firebasestorage.app'

    def __init__(self):
        self.objetos = {}

    def blob(self, nome):
        return BlobFalso(self, nome)


class VerificadorFalso:
    def verificar(self, token):
        if token not in TOKENS:
            raise ErroAutenticacao('Token inválido ou expirado')
        return TOKENS[token]


@pytest.fixture
def rtdb():
    return RTDBFalso()


@pytest.fixture
def bucket():
    return BucketFalso()


@pytest.fixture
def servico(rtdb, bucket):
    return Servico(FirebaseRepositorio(rtdb, 'app', bucket), relogio=lambda: AGORA)


@pytest.fixture
def cliente(servico):
    return TestClient(criar_app(servico, VerificadorFalso(), versao='teste'))


AUT = {'Authorization': 'Bearer tok-pi-001'}


# ---------- cargas como a Pi monta ----------

def png_base64(cor=(35, 155, 235), tamanho=(256, 256)):
    buffer = BytesIO()
    pixels = np.zeros((tamanho[1], tamanho[0], 3), dtype=np.uint8)
    pixels[:] = cor
    pixels[tamanho[1]//2:, :, 2] = 90
    Image.fromarray(pixels).save(buffer, format='PNG')
    return base64.b64encode(buffer.getvalue()).decode()


def resultado():
    return dict(image_base64=png_base64(), mask_base64=png_base64((0, 0, 0)), overlay_base64=png_base64((10, 120, 200)))


def metadados(nome='a1', ms=1_793_870_000_000, aquisicao='camera', **extra):
    """Como analysis_store.save grava para uma captura da Pi."""
    momento = datetime.fromtimestamp(ms/1000, timezone.utc).isoformat()
    base = dict(id=nome, device_id='pi-001', source='ia', source_name='Webcam USB Logitech C270' if aquisicao == 'camera' else 'Imagem de teste: x.jpg',
                timestamp=momento, timestamp_ms=ms, timestamp_kind='capture' if aquisicao == 'camera' else 'processing',
                processing_site='raspberry', acquisition=aquisicao, water_fraction=.073, inference_ms=6123.4,
                model_sha256=SHA_MODELO, calibrated=False, reason='Calibração não confirmada; apenas segmentação disponível.',
                images_location='panel_local', resolution=[1280, 720],
                quality=dict(brightness_mean=120.5, saturated_pct=0.1, laplacian_var=300.2, imagem_inadequada=False, motivo='', limits='provisorios'),
                model_name='unet_iarah_resnet_final.tflite', model_input_size=384)
    if aquisicao == 'camera':
        base['capture'] = dict(camera_name='Webcam USB Logitech C270', captured_at_utc=momento, original_path=f'originais/x/{nome}.jpg')
    base.update(extra)
    return base


def jpeg(tamanho=(64, 48), extra=0):
    buffer = BytesIO()
    Image.new('RGB', tamanho, (200, 100, 50)).save(buffer, format='JPEG', quality=80)
    return buffer.getvalue() + b'\0'*extra


def carga_analise(nome='a1', ms=1_793_870_000_000, aquisicao='camera', original=None, **extra):
    from carga_nuvem import montar_analise
    sha = hashlib.sha256(original).hexdigest() if original else None
    return montar_analise(metadados(nome, ms, aquisicao, **extra), resultado(), sha)


CALIBRACAO = dict(enabled=True, pixels_per_cm=2.5, reference_y=220.0, reference_level_cm=0.0, roi=[64, 16, 192, 240], min_confidence=0.55)


def medicao(nome='m1', nivel=40.0, limite=50.0, alerta=False, ms=1_793_870_000_000):
    """Como a API local guarda (received.payload) para uma medição calibrada, sem a máscara."""
    linha = CALIBRACAO['reference_y'] - nivel*CALIBRACAO['pixels_per_cm']
    analysis = dict(valid=True, reason='', nivel_cm=nivel, waterline_px=linha, water_fraction=.4, surface_coverage=.9,
                    calibration=CALIBRACAO, inference_ms=6100.0, model_sha256=SHA_MODELO)
    return dict(id=nome, device_id='pi-001', timestamp=datetime.fromtimestamp(ms/1000, timezone.utc).isoformat(), nivel_cm=nivel,
                critical_level_cm=limite, source='ia', scenario='camera', alert_triggered=alerta, analysis=analysis)


def configuracao(histerese=5.0, revisao='rev-1'):
    return dict(device_id='pi-001', interval_seconds=120, critical_level_cm=50.0, hysteresis_cm=histerese,
                revision=revisao, calibration=CALIBRACAO, source_mode='camera')
