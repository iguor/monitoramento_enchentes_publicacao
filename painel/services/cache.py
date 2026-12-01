"""Caches do painel compartilhados entre as abas do mesmo servidor, com limite de memória.

Objetivo: o painel não pode reler o histórico inteiro do RTDB a cada 10 s (cota do Spark: 10 GB/mês)."""
from collections import OrderedDict
import threading
import time

DAY_MS = 24 * 3600 * 1000


class ImageCache:
    """LRU de valores imutáveis (prévias por id, consultas de intervalos fechados).

    max_entries limita o número de itens e max_bytes, se dado, a soma dos tamanhos informados em put()."""
    def __init__(self, max_entries=64, max_bytes=None):
        self.max_entries, self.max_bytes = max_entries, max_bytes
        self.items = OrderedDict()
        self.sizes = {}
        self.lock = threading.Lock()

    def get(self, key):
        with self.lock:
            if key in self.items:
                self.items.move_to_end(key)
                return self.items[key]
        return None

    def put(self, key, value, size=0):
        with self.lock:
            if self.max_bytes is not None and size > self.max_bytes:
                return  # sozinho já passa do limite: não guarda
            self.items[key], self.sizes[key] = value, size
            self.items.move_to_end(key)
            while len(self.items) > self.max_entries or (self.max_bytes is not None and sum(self.sizes.values()) > self.max_bytes):
                old, _ = self.items.popitem(last=False)
                self.sizes.pop(old, None)

    def total_bytes(self):
        with self.lock:
            return sum(self.sizes.values())


class HistoryStore:
    """Histórico de um nó ordenado por timestamp_ms, com leitura incremental.

    - Incremental a cada INCREMENTAL_S: reconsulta os últimos OVERLAP_MS e deduplica pelo id, para não
      perder itens que chegam atrasados (ex.: reenvio da fila com timestamp antigo).
    - Recarga completa do período a cada FULL_S (1 h) até 24 h de período; acima disso, período/24
      (7 dias: a cada 7 h). Também recarrega quando a tela pede um período mais antigo.
    - Guarda no máximo MAX_AGE_MS (7 dias): a memória do Streamlit Cloud é limitada. Desde 01/12/2026 isso é só
      a janela do cache que se atualiza sozinho (períodos relativos de até 7 dias); períodos maiores são lidos
      uma vez, em fatias diárias (DayStore), e não passam por aqui."""
    INCREMENTAL_S = 60
    FULL_S = 3600
    OVERLAP_MS = 10 * 60 * 1000
    MAX_AGE_MS = 7 * DAY_MS

    def __init__(self, clock=time.time):
        self.clock = clock
        self.records = {}
        self.loaded_from = None
        self.last_full = None
        self.last_incremental = None
        self.lock = threading.Lock()

    def fetch(self, query, since_ms):
        """query(start_ms) -> {id: registro com timestamp_ms}. Devolve os registros desde since_ms, do mais novo ao mais antigo."""
        with self.lock:
            now = self.clock()
            floor = int(now * 1000) - self.MAX_AGE_MS
            since = max(int(since_ms), floor)
            if self.loaded_from is not None and self.loaded_from < floor:
                self.loaded_from = floor
            # Recarga completa a cada 1 h para períodos de até 24 h; em períodos maiores, proporcional
            # (3 dias: 3 h; 7 dias: 7 h), para o custo diário ficar parecido com o de 24 h.
            span_s = 0 if self.loaded_from is None else (now * 1000 - self.loaded_from) / 1000
            full_every = self.FULL_S if span_s <= 2 * DAY_MS / 1000 else span_s / 24
            full = (self.loaded_from is None or since < self.loaded_from or now - self.last_full >= full_every)
            if full:
                start = since if self.loaded_from is None else min(since, self.loaded_from)
                self.records = {key: dict(row, id=row.get('id', key)) for key, row in (query(start) or {}).items()}
                self.loaded_from, self.last_full, self.last_incremental = start, now, now
            elif now - self.last_incremental >= self.INCREMENTAL_S:
                newest = max((row.get('timestamp_ms', 0) for row in self.records.values()), default=self.loaded_from)
                start = max(self.loaded_from, newest - self.OVERLAP_MS)
                for key, row in (query(start) or {}).items():
                    self.records[key] = dict(row, id=row.get('id', key))
                self.last_incremental = now
            self.records = {k: r for k, r in self.records.items() if r.get('timestamp_ms', 0) >= floor}
            rows = [r for r in self.records.values() if r.get('timestamp_ms', 0) >= since]
        return sorted(rows, key=lambda r: (r.get('timestamp_ms', 0), r['id']), reverse=True)

    def snapshot(self, start_ms, end_ms):
        """Registros de [start_ms, end_ms] direto da memória, sem consultar o Firebase.

        Só quando o cache já cobre o início e foi atualizado depois do fim, com a mesma tolerância da
        leitura incremental (60 s: um fim "até agora" também serve); senão None (o chamador faz uma
        consulta limitada). Não amplia o período guardado nem dispara recargas."""
        with self.lock:
            if (self.loaded_from is None or start_ms < self.loaded_from
                    or (self.last_incremental + self.INCREMENTAL_S)*1000 < end_ms):
                return None
            rows = [r for r in self.records.values() if start_ms <= r.get('timestamp_ms', 0) <= end_ms]
        return sorted(rows, key=lambda r: (r.get('timestamp_ms', 0), r['id']), reverse=True)


def dias_brasilia(inicio_ms, fim_ms):
    """[(início do dia, fim do dia)] em ms dos dias de Brasília que cobrem [inicio_ms, fim_ms]."""
    from datetime import datetime, time as dtime, timedelta
    from zoneinfo import ZoneInfo
    fuso = ZoneInfo('America/Sao_Paulo')
    dia = datetime.fromtimestamp(inicio_ms/1000, fuso).date()
    ultimo = datetime.fromtimestamp(fim_ms/1000, fuso).date()
    saida = []
    while dia <= ultimo:
        comeco = int(datetime.combine(dia, dtime(0, 0), fuso).timestamp()*1000)
        proximo = int(datetime.combine(dia + timedelta(days=1), dtime(0, 0), fuso).timestamp()*1000)
        saida.append((comeco, proximo - 1))
        dia += timedelta(days=1)
    return saida


class DayStore:
    """Períodos longos (> 7 dias), lidos em fatias de um dia de Brasília.

    Um dia que terminou há mais de FECHADO_MS (a mesma tolerância de atrasados da leitura incremental) não muda
    mais: a fatia inteira fica num LRU do servidor, só com os campos usados pela tela (enxugar). Repetir a
    consulta relê só os dias ainda abertos (o dia corrente), recortados ao período. Nunca há recarga automática."""
    FECHADO_MS = HistoryStore.OVERLAP_MS

    def __init__(self, max_entries=120, max_bytes=40_000_000, clock=time.time):
        self.fatias = ImageCache(max_entries=max_entries, max_bytes=max_bytes)
        self.clock = clock

    def fetch(self, chave, query, inicio_ms, fim_ms, enxugar=None):
        """query(início, fim) -> {id: registro}; chave identifica (projeto, nó, dispositivo).
        Devolve os registros de [inicio_ms, fim_ms], do mais novo ao mais antigo."""
        import json
        agora_ms = int(self.clock()*1000)
        prepara = lambda bruto: [enxugar(dict(r, id=r.get('id', k))) if enxugar else dict(r, id=r.get('id', k))
                                 for k, r in (bruto or {}).items()]
        linhas = []
        for comeco, fim_dia in dias_brasilia(inicio_ms, fim_ms):
            if fim_dia < agora_ms - self.FECHADO_MS:
                fatia = self.fatias.get((*chave, comeco))
                if fatia is None:
                    fatia = prepara(query(comeco, fim_dia))
                    tamanho = len(json.dumps(fatia, separators=(',', ':'), ensure_ascii=False, default=str).encode())
                    self.fatias.put((*chave, comeco), fatia, tamanho)
            else:   # dia ainda aberto: só o trecho pedido, sem guardar
                fatia = prepara(query(max(inicio_ms, comeco), min(fim_ms, fim_dia)))
            linhas.extend(r for r in fatia if inicio_ms <= r.get('timestamp_ms', 0) <= fim_ms)
        return sorted(linhas, key=lambda r: (r.get('timestamp_ms', 0), r['id']), reverse=True)


class TTLCache:
    """Valores pequenos com validade em segundos (ex.: primeira e última captura de cada dispositivo)."""
    def __init__(self, ttl_s, clock=time.time):
        self.ttl_s, self.clock, self.items, self.lock = ttl_s, clock, {}, threading.Lock()

    def get(self, key):
        with self.lock:
            item = self.items.get(key)
            if item is None or self.clock() - item[0] >= self.ttl_s:
                return None
            return item[1]

    def put(self, key, value):
        with self.lock:
            self.items[key] = (self.clock(), value)


_LOCK = threading.Lock()
_STORES = {}
IMAGES = ImageCache(max_entries=64)
# Originais do bucket (até 1 MB cada), baixados só pelo botão "Ver imagem original".
ORIGINAIS = ImageCache(max_entries=8, max_bytes=8_000_000)
# Máscaras PNG do bucket (item 19, ~1,2 KB cada), baixadas só por "Ver máscaras" na Galeria.
MASCARAS = ImageCache(max_entries=64, max_bytes=4_000_000)
# imagem_url já lidas (texto curto; só as que existem), para "Detalhes" mostrar o caminho gravado.
ORIGINAIS_URL = ImageCache(max_entries=512)
# Consultas de intervalos personalizados já fechados: 8 entradas e no máximo 30 MB no total
# (8 consultas de 7 dias somariam cerca de 60 MB na memória do Streamlit Cloud).
RANGES = ImageCache(max_entries=8, max_bytes=30_000_000)
# Primeira e última captura por (projeto, dispositivo), para os limites do calendário de período:
# duas consultas de 1 item (~100 B) a cada 5 min por servidor, só enquanto alguém usa as telas de período.
LIMITES = TTLCache(ttl_s=300)
# Períodos longos (> 7 dias): fatias diárias fechadas, enxutas, até 120 dias-nó e 40 MB (JSON) por servidor
# (30 dias de análises enxutas: ~15 MB).
DIAS = DayStore()


def history(*key):
    """Um HistoryStore por (projeto, nó, device), compartilhado entre as sessões do servidor."""
    with _LOCK:
        if key not in _STORES:
            _STORES[key] = HistoryStore()
        return _STORES[key]
