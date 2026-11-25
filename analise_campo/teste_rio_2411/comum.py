"""Teste no rio de 24/11/2026 (pi-campo-01): janelas, caminhos e leitor só de leitura.

Nós aprovados pelo Igor para esta análise: galeria_tempos, analises, eventos e configuracoes do pi-campo-01
(RTDB, só get()) e os originais das janelas no Cloud Storage (só download). Dados em runtime/campo_2411/."""
from datetime import datetime
from pathlib import Path
import re
import sys
from zoneinfo import ZoneInfo

AQUI = Path(__file__).resolve().parent
RAIZ = AQUI.parents[1]
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(AQUI.parent))
DADOS = RAIZ / 'runtime' / 'campo_2411'
SAIDAS = AQUI / 'saidas'
BRASILIA = ZoneInfo('America/Sao_Paulo')
DISPOSITIVO = 'pi-campo-01'
# Bucket padrão do projeto (docs/NUVEM.md); a runtime/firebase-config.json do PC está com storage_bucket vazio.
BUCKET = 'iarah-c569a.firebasestorage.app'
DIA = (datetime(2026, 11, 24, 0, 0, tzinfo=BRASILIA), datetime(2026, 11, 24, 23, 59, 59, 999000, tzinfo=BRASILIA))


def _m(h, m, s):
    return datetime(2026, 11, 24, h, m, s, tzinfo=BRASILIA)


# (sigla, descrição, início, fim), horário de Brasília, extremos incluídos.
JANELAS = [
    ('P1', 'posição 1', _m(17, 14, 14), _m(17, 27, 44)),
    ('P2', 'posição 2', _m(17, 31, 14), _m(17, 45, 14)),
    ('P3', 'posição 3', _m(17, 46, 44), _m(17, 58, 44)),
    ('P4a', 'posição 4, câmera à direita', _m(17, 59, 44), _m(18, 4, 45)),
    ('P4b', 'posição 4, câmera à esquerda', _m(18, 12, 45), _m(18, 15, 45)),
    ('Pote', 'pote com régua ao fundo', _m(18, 20, 5), _m(18, 23, 5)),
]
POSICOES = [j[0] for j in JANELAS if j[0] != 'Pote']


def ms(momento):
    return int(momento.timestamp() * 1000)


def janela_de(ts_ms):
    """Sigla da janela que contém o horário (ms), ou None."""
    for sigla, _, inicio, fim in JANELAS:
        if ms(inicio) <= ts_ms <= ms(fim):
            return sigla
    return None


def hora(ts_ms):
    return datetime.fromtimestamp(ts_ms / 1000, BRASILIA)


def leitor():
    from leitor import Leitor
    permitidos = [re.compile(p) for p in (rf'galeria_tempos/{DISPOSITIVO}', rf'analises/{DISPOSITIVO}',
                                          rf'eventos/{DISPOSITIVO}', rf'configuracoes/{DISPOSITIVO}')]
    return Leitor(dados=DADOS, permitidos=permitidos)


def baixar_original(leitor_rtdb, nome, ts_ms):
    """JPEG original de uma captura (só download), em runtime/campo_2411/originais/<id>.jpg. Só o prefixo
    originais/pi-campo-01/<dia UTC>/ do bucket do projeto; nunca lista nem grava."""
    from datetime import timezone
    from firebase_admin import storage
    destino = DADOS / 'originais' / f'{nome}.jpg'
    if destino.exists():
        return destino.read_bytes(), 0
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,100}', nome):
        raise ValueError('id inválido')
    dia = datetime.fromtimestamp(ts_ms / 1000, timezone.utc).strftime('%Y-%m-%d')
    objeto = f'originais/{DISPOSITIVO}/{dia}/{nome}.jpg'
    conteudo = storage.bucket(BUCKET, app=leitor_rtdb._app).blob(objeto).download_as_bytes(timeout=20, retry=None)
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_bytes(conteudo)
    with open(DADOS / 'leituras.jsonl', 'a', encoding='utf-8') as f:
        import json
        f.write(json.dumps(dict(quando=datetime.now(timezone.utc).isoformat(), caminho=f'gs://{BUCKET}/{objeto}',
                                consulta='download', bytes=len(conteudo))) + '\n')
    return conteudo, len(conteudo)
