"""Leituras autorizadas do RTDB e de imagens privadas no Storage."""
import base64
from contextlib import closing
from datetime import datetime, timezone
import os
from pathlib import Path
import sqlite3
import sys
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[2]/'backend'))
from firebase_support import identifier
from firebase_sync import Publisher
from server import validate as validate_reading

TRAFFIC = {}  # bytes por categoria quando IARAH_MEDIR_TRAFEGO=1 (medição de consumo)
ORIGINAL_MAX = 1_000_000  # bytes de um original aceitos pelo painel
MASCARA_MAX = 200_000     # PNG da máscara: mesmo limite da prévia na API (api/modelos.Previa)
PREFIXOS_BUCKET = ('originais', 'mascaras')   # únicos prefixos do bucket que o painel lê, sempre do próprio dispositivo


LONGO_MS = 7 * 24 * 3600 * 1000   # igual a ui/periodo.LONGO_MS: acima disso, leitura em fatias diárias
# Campos de analises usados por Dashboard (gráfico, tabela e CSV); o resto (capture, calibration...) não fica
# na memória dos períodos longos.
CAMPOS_ANALISE = ('id', 'timestamp', 'timestamp_ms', 'acquisition', 'source_name', 'water_fraction', 'inference_ms',
                  'calibrated', 'reason', 'quality', 'model_name', 'model_sha256', 'recebido_em_ms', 'processing_site')


def _enxugar_analise(registro):
    saida = {k: registro[k] for k in CAMPOS_ANALISE if k in registro}
    qualidade = registro.get('quality')
    if isinstance(qualidade, dict):
        saida['quality'] = {k: qualidade[k] for k in ('imagem_inadequada', 'motivo') if k in qualidade}
    return saida


class OriginalAusente(OSError):
    """A captura não tem original no Storage: sem imagem_url (anterior ao envio pela API ou marcado
    como ausente na Pi) ou objeto inexistente no bucket."""


def caminho_original(device, name, timestamp_ms):
    """originais/{device}/{AAAA-MM-DD UTC}/{id}.jpg, como api/servicos.py (dia_utc do horário da captura).
    A pasta usa a data em UTC: capturas das 21:00 às 23:59 de Brasília ficam na pasta do dia seguinte."""
    dia = datetime.fromtimestamp(int(timestamp_ms)/1000, timezone.utc).strftime('%Y-%m-%d')
    return f'originais/{device}/{dia}/{name}.jpg'


class MascaraAusente(OSError):
    """A captura não tem máscara no Storage (anterior ao item 19 e ainda não completada pelo
    deploy/nuvem/mascaras_historico.py, ou upload que falhou na API: evento mascara_nao_gravada)."""


def caminho_mascara(device, name, timestamp_ms):
    """mascaras/{device}/{AAAA-MM-DD UTC}/{id}.png, como api/servicos.gravar_mascara (mesma pasta UTC do original)."""
    return caminho_original(device, name, timestamp_ms).replace('originais/', 'mascaras/', 1)[:-4] + '.png'


def _nao_encontrado(exc):
    return isinstance(exc, FileNotFoundError) or type(exc).__name__ == 'NotFound' or getattr(exc, 'code', None) == 404


class FirebaseClient:
    def __init__(self, backend, token, device):
        self.backend, self.token, self.device = backend, token, identifier(device)
        self.endpoint = 'firebase://'+backend.settings.project_id
        self.publisher = Publisher(backend.settings)

    def _reference(self, path):
        self.backend.current_user(self.token)
        return self.backend.db.reference(path, app=self.backend.app)

    def _get(self,path):
        try:
            return self._reference(path).get()
        except PermissionError:
            raise
        except Exception:
            raise ConnectionError('Não foi possível consultar o Firebase') from None

    def _measured(self, value, category):
        """Contador de bytes baixados (tamanho do JSON), ligado só com IARAH_MEDIR_TRAFEGO=1."""
        if os.environ.get('IARAH_MEDIR_TRAFEGO') == '1':
            import json
            TRAFFIC[category] = TRAFFIC.get(category, 0) + len(json.dumps(value, separators=(',', ':'), ensure_ascii=False).encode())
        return value

    def _history(self, node, since_ms, message, until_ms=None):
        from services.cache import history, DAY_MS, RANGES, HistoryStore
        if since_ms is None:
            since_ms = int(datetime.now(timezone.utc).timestamp()*1000) - DAY_MS
        self.backend.current_user(self.token)  # a sessão é conferida antes de entregar o cache compartilhado
        def query(start, end=None):
            q = self._reference(f'{node}/{self.device}').order_by_child('timestamp_ms').start_at(start)
            if end is not None:
                q = q.end_at(end)
            return self._measured(q.get() or {}, node)
        try:
            if until_ms is not None and until_ms - since_ms > LONGO_MS:
                # Período longo (> 7 dias): fatias diárias; dias fechados ficam no cache do servidor (DIAS).
                from services.cache import DIAS
                enxugar = _enxugar_analise if node == 'analises' else None
                return DIAS.fetch((self.backend.settings.project_id, node, self.device), query, since_ms, until_ms, enxugar)
            store = history(self.backend.settings.project_id, node, self.device)
            if until_ms is None:
                return store.fetch(query, since_ms)
            # Intervalo fechado: (1) memória do histórico compartilhado, se ela cobre o intervalo;
            # (2) LRU de consultas fechadas; (3) consulta limitada por início e fim. Nunca amplia o
            # histórico compartilhado (senão o servidor passaria a recarregar o período maior).
            rows = store.snapshot(since_ms, until_ms)
            if rows is not None:
                return rows
            key = (self.backend.settings.project_id, node, self.device, since_ms, until_ms)
            rows = RANGES.get(key)
            if rows is None:
                raw = query(since_ms, until_ms)
                rows = sorted((dict(row, id=row.get('id', k)) for k, row in raw.items()),
                              key=lambda r: (r.get('timestamp_ms', 0), r['id']), reverse=True)
                now_ms = int(datetime.now(timezone.utc).timestamp()*1000)
                if until_ms < now_ms - HistoryStore.OVERLAP_MS:  # fechado há mais de 10 min: não recebe atrasados
                    import json
                    RANGES.put(key, rows, len(json.dumps(raw, separators=(',', ':'), ensure_ascii=False).encode()))
            return rows
        except PermissionError:
            raise
        except Exception:
            raise ConnectionError(message) from None

    def readings(self, since_ms=None, until_ms=None):
        """Medições do período (padrão: 24 h), com leitura incremental e cache compartilhado.
        Com until_ms, intervalo fechado [since_ms, until_ms] (Período "Personalizado")."""
        rows = self._history('medicoes', since_ms, 'Não foi possível carregar as medições do Firebase', until_ms)
        return dict(readings=rows, truncated=False)

    def analyses(self, since_ms=None, until_ms=None):
        """Análises do período (padrão: 24 h), com leitura incremental e cache compartilhado.
        Com until_ms, intervalo fechado [since_ms, until_ms] (Período "Personalizado")."""
        return self._history('analises', since_ms, 'Não foi possível consultar as análises Firebase', until_ms)

    LOG_MAX = 2000

    def _period(self, node, start_ms, end_ms, message):
        """Itens de {node}/{device} com timestamp_ms em [start_ms, end_ms] (índice em database.rules.json),
        do mais novo para o mais antigo; no máximo LOG_MAX."""
        try:
            rows = (self._reference(f'{node}/{self.device}').order_by_child('timestamp_ms')
                    .start_at(start_ms).end_at(end_ms).limit_to_last(self.LOG_MAX).get()) or {}
        except PermissionError:
            raise
        except Exception:
            raise ConnectionError(message) from None
        rows = self._measured(rows, node)
        return sorted((dict(row, id=row.get('id', key)) for key, row in rows.items()),
                      key=lambda r: (r.get('timestamp_ms', 0), r['id']), reverse=True)

    def alerts(self, start_ms, end_ms):
        """Alertas de nível do período (gravados pela API na nuvem ou pelo sincronizador direto)."""
        return self._period('alertas', start_ms, end_ms, 'Não foi possível consultar os alertas no Firebase')

    def events(self, start_ms, end_ms):
        """Eventos do sistema do período (falha de câmera, envio, configuração...)."""
        return self._period('eventos', start_ms, end_ms, 'Não foi possível consultar os eventos no Firebase')

    def _object_from_url(self, url):
        """Objeto do bucket a partir de imagem_url (gs://<bucket>/originais/<device>/...); None se a URL não
        for deste bucket e deste dispositivo (ou não houver bucket)."""
        bucket = self.publisher.bucket
        prefix = f'gs://{bucket.name}/originais/{self.device}/' if bucket is not None else None
        if not prefix or not isinstance(url, str) or not url.startswith(prefix) or '..' in url:
            return None
        return url[len(f'gs://{bucket.name}/'):]

    def _download_object(self, objeto):
        """Bytes de originais/{device}/... (até ORIGINAL_MAX) ou mascaras/{device}/... (até MASCARA_MAX) no bucket
        privado. OriginalAusente (ou MascaraAusente) se o objeto não existir; OSError para outras falhas."""
        bucket = self.publisher.bucket
        if bucket is None:
            raise OSError('Storage não configurado neste painel')
        prefixo = objeto.split('/', 1)[0] if isinstance(objeto, str) else ''
        if (prefixo not in PREFIXOS_BUCKET or not objeto.startswith(f'{prefixo}/{self.device}/') or '..' in objeto):
            raise ValueError('Caminho de objeto inválido')
        mascara = prefixo == 'mascaras'
        try:
            content = bucket.blob(objeto).download_as_bytes(timeout=10, retry=None)
        except Exception as exc:
            if _nao_encontrado(exc):
                raise (MascaraAusente('Máscara inexistente no Storage') if mascara
                       else OriginalAusente('Original inexistente no Storage')) from None
            raise OSError('Máscara indisponível no Storage' if mascara else 'Imagem original indisponível no Storage') from None
        if len(content) > (MASCARA_MAX if mascara else ORIGINAL_MAX):
            raise OSError('Arquivo excede o limite')
        return content

    def mascara(self, name, timestamp_ms):
        """PNG da máscara de uma captura (item 19), só sob demanda ("Ver máscaras"): 1 download de ~1,2 KB do
        Storage, pelo caminho calculado (sem leitura do RTDB). Cache por id (MASCARAS). MascaraAusente se não houver."""
        identifier(name)
        self.backend.current_user(self.token)
        from services.cache import MASCARAS
        key = (self.backend.settings.project_id, self.device, name)
        cached = MASCARAS.get(key)
        if cached is not None:
            return cached
        content = self._download_object(caminho_mascara(self.device, name, timestamp_ms))
        MASCARAS.put(key, content, len(content))
        return content

    def _original(self, url):
        """JPEG original no bucket privado a partir de imagem_url. Só lê objetos deste bucket e deste
        dispositivo; None se não houver bucket ou URL."""
        objeto = self._object_from_url(url)
        return None if objeto is None else self._download_object(objeto)

    @property
    def originals_available(self):
        return self.publisher.bucket is not None

    def original_path(self, name, timestamp_ms):
        """Caminho calculado do original no bucket (sem consultar nada)."""
        identifier(name)
        return caminho_original(self.device, name, timestamp_ms)

    def original_url(self, name):
        """imagem_url gravada pela API (medição ou, se não houver, análise; ~0,1 KB). None sem original.
        Só URLs encontradas ficam em cache (ORIGINAIS_URL)."""
        identifier(name)
        self.backend.current_user(self.token)
        from services.cache import ORIGINAIS_URL
        key = (self.backend.settings.project_id, self.device, name)
        cached = ORIGINAIS_URL.get(key)
        if cached is not None:
            return cached
        url = (self._get(f'medicoes/{self.device}/{name}/imagem_url')
               or self._get(f'analises/{self.device}/{name}/imagem_url'))
        if url:
            ORIGINAIS_URL.put(key, url)
        return url or None

    def original(self, name):
        """JPEG original de uma captura, só sob demanda (botões "Ver imagem original" e "Baixar original").

        Cache por id (ORIGINAIS, até 8 imagens e 8 MB): reabrir ou a atualização de 10 s não baixam de novo.
        Lê imagem_url da medição ou, se não houver, da análise; OriginalAusente se não houver original."""
        identifier(name)
        self.backend.current_user(self.token)
        from services.cache import ORIGINAIS
        key = (self.backend.settings.project_id, self.device, name)
        cached = ORIGINAIS.get(key)
        if cached is not None:
            return cached
        content = self._original(self.original_url(name))
        if content is None:
            raise OriginalAusente('Original indisponível no bucket')
        ORIGINAIS.put(key, content, len(content))
        return content

    def original_sizes(self, start_ms, end_ms):
        """{id: bytes} dos originais nas pastas de dia UTC que cobrem [start_ms, end_ms] (só ADM).

        Uma listagem por pasta (até 1.000 objetos por página, operação de classe A do Storage) pedindo só
        nome e tamanho (~0,1 KB por objeto); nenhum original é baixado. OSError se a listagem falhar."""
        from datetime import timedelta
        self.backend._admin(self.token)
        bucket = self.publisher.bucket
        if bucket is None:
            raise OSError('Storage não configurado neste painel')
        dia = datetime.fromtimestamp(start_ms/1000, timezone.utc).date()
        ultimo = datetime.fromtimestamp(end_ms/1000, timezone.utc).date()
        tamanhos = {}
        try:
            while dia <= ultimo:
                prefixo = f'originais/{self.device}/{dia.isoformat()}/'
                for blob in bucket.list_blobs(prefix=prefixo, fields='items(name,size),nextPageToken'):
                    nome = blob.name[len(prefixo):]
                    if nome.endswith('.jpg') and '/' not in nome:
                        tamanhos[nome[:-4]] = int(blob.size or 0)
                dia += timedelta(days=1)
        except PermissionError:
            raise
        except Exception:
            raise OSError('Não foi possível listar os originais no Storage') from None
        return tamanhos

    def originais_parte(self, itens, inicio=0, **limites):
        """Uma parte do download em lote (só ADM): ZIP com até 200 originais e 40 MB (originais_lote); com
        mascaras=True, também o PNG da máscara de cada captura."""
        self.backend._admin(self.token)
        from services.originais_lote import montar_parte
        return montar_parte(self, itens, inicio, **limites)

    def summary(self):
        """Resumo leve (resumo/{device}): última análise e ids das 4 prévias. None se ainda não existir."""
        try:
            return self._measured(self._reference('resumo/'+self.device).get(), 'resumo')
        except PermissionError:
            raise
        except Exception:
            raise ConnectionError('Não foi possível consultar o resumo no Firebase') from None

    GALLERY_PAGE = 24

    def gallery_page(self, start_ms, end_ms, before_ms=None, size=GALLERY_PAGE):
        """Uma página da Galeria, da mais nova para a mais antiga, sem baixar o período inteiro.

        Consulta galeria/{device} por timestamp_ms entre start_ms e min(end_ms, before_ms-1), com
        limitToLast(size+1): o item extra só indica se há página seguinte e é descartado."""
        upper = end_ms if before_ms is None else min(end_ms, before_ms-1)
        if upper < start_ms:
            return dict(items=[], next_before=None)
        try:
            rows = (self._reference('galeria/'+self.device).order_by_child('timestamp_ms')
                    .start_at(start_ms).end_at(upper).limit_to_last(size+1).get()) or {}
        except PermissionError:
            raise
        except Exception:
            raise ConnectionError('Não foi possível consultar a Galeria no Firebase') from None
        items = sorted((dict(row, id=key) for key, row in rows.items()), key=lambda r: (r['timestamp_ms'], r['id']), reverse=True)
        more = len(items) > size
        items = items[:size]
        return dict(items=items, next_before=items[-1]['timestamp_ms'] if more and items else None)

    def _gallery_times(self, start_ms, end_ms):
        try:
            return self._measured((self._reference('galeria_tempos/'+self.device).order_by_value()
                                   .start_at(start_ms).end_at(end_ms).get()) or {}, 'galeria_tempos')
        except PermissionError:
            raise
        except Exception:
            raise ConnectionError('Não foi possível contar as imagens da Galeria') from None

    def capture_bounds(self):
        """(primeira, última) captura do dispositivo em ms, pelo índice galeria_tempos: limitToFirst(1) e
        limitToLast(1), ~50 B cada, sem baixar o histórico. None sem capturas. Cache de 5 min (LIMITES)."""
        from services.cache import LIMITES
        self.backend.current_user(self.token)
        key = (self.backend.settings.project_id, self.device)
        cached = LIMITES.get(key)
        if cached is not None:
            return cached or None
        try:
            ref = lambda: self._reference('galeria_tempos/'+self.device).order_by_value()
            primeira = self._measured(ref().limit_to_first(1).get() or {}, 'galeria_tempos')
            ultima = self._measured(ref().limit_to_last(1).get() or {}, 'galeria_tempos')
        except PermissionError:
            raise
        except Exception:
            raise ConnectionError('Não foi possível consultar a primeira e a última captura') from None
        valores = [v for v in (*primeira.values(), *ultima.values()) if isinstance(v, (int, float)) and not isinstance(v, bool)]
        limites = (int(min(valores)), int(max(valores))) if valores else ()
        LIMITES.put(key, limites)
        return limites or None

    def gallery_count(self, start_ms, end_ms):
        """Total de capturas no período pelo índice leve galeria_tempos (só o horário de cada id, ~50 B)."""
        return len(self._gallery_times(start_ms, end_ms))

    def gallery_times(self, start_ms, end_ms):
        """[(timestamp_ms, id)] do período, do mais antigo ao mais novo, pelo índice galeria_tempos."""
        rows = self._gallery_times(start_ms, end_ms)
        return sorted((int(ts), name) for name, ts in rows.items() if isinstance(ts, (int, float)))

    def analysis_image(self, name, kind='image_base64'):
        identifier(name)
        if kind not in ('image_base64','mask_base64','overlay_base64'):
            raise ValueError('Imagem inválida')
        from services.cache import IMAGES
        self.backend.current_user(self.token)
        key = (self.backend.settings.project_id, self.device, name, kind)
        cached = IMAGES.get(key)
        if cached is not None:
            return cached  # a imagem de uma análise não muda depois de gravada
        # Só o campo pedido (~7 a 10 KB), e não a prévia inteira (~21 KB).
        content = self._measured(self._get(f'previews/{self.device}/{name}/{kind}'), 'previews')
        if content:
            data = base64.b64decode(content, validate=True)
            IMAGES.put(key, data)
            return data
        metadata=self._get('analises/'+self.device+'/'+name)
        if not metadata:
            raise OSError('Análise inexistente')
        if metadata.get('images_location') == 'firebase_storage' and self.publisher.bucket:
            # PNGs enviados pelo sincronizador direto quando havia bucket (analises/{d}/{id}*.png).
            suffix={'image_base64':'.png','mask_base64':'-mask.png','overlay_base64':'-overlay.png'}[kind]
            return self.publisher.bucket.blob(f'analises/{self.device}/{name}{suffix}').download_as_bytes(timeout=10,retry=None)
        # Original do bucket (API na nuvem) só pelo botão "Ver imagem original": original(name).
        import analysis_store
        return base64.b64decode(analysis_store.result(self.backend.settings.project_id,self.device,name)[kind])

    def submit_analysis(self, result, source_name):
        self.backend._admin(self.token)
        import analysis_store
        analysis_store.save(result,self.backend.settings.project_id,self.device,source_name)
        return analysis_store.synchronize(self.backend.settings.project_id,self.device,self.publisher)

    def _image(self, name, mask=False):
        identifier(name)
        self.backend.current_user(self.token)
        # Atualização de 10 s: só a prévia do RTDB; o original do bucket fica para original(name).
        preview = self._get(f'previews/{self.device}/{name}/{"mask_base64" if mask else "image_base64"}')
        if preview:
            return base64.b64decode(preview, validate=True)
        if self.publisher.bucket is not None:
            # PNGs que o sincronizador direto envia quando há bucket (imagens/{d}/{id}.png).
            suffix = '-mask.png' if mask else '.png'
            maximum = 200_000 if mask else 1_000_000
            try:
                content = self.publisher.bucket.blob(f'imagens/{self.device}/{name}{suffix}').download_as_bytes(timeout=10, retry=None)
                if len(content)>maximum:
                    raise ValueError('Imagem excede o limite')
                return content
            except Exception:
                raise OSError('Imagem indisponível no Storage') from None
        # Sem bucket: consulta a API existente ou a fila do mesmo servidor do painel.
        import os
        if os.environ.get('MONITORAMENTO_API_URL'):
            from services.api_client import ApiClient
            client = ApiClient(os.environ['MONITORAMENTO_API_URL'], self.device)
            return client.mask(name) if mask else client.image(name)
        root = Path(__file__).resolve().parents[2]/'runtime/ia'
        database = root/'monitoramento.sqlite3'
        if database.exists():
            import json
            with closing(sqlite3.connect(database)) as db:
                row = db.execute('SELECT extra_json,image_path FROM readings WHERE id=? AND device_id=?', (name,self.device)).fetchone()
            if row:
                if mask:
                    return base64.b64decode(json.loads(row[0])['mask_base64'])
                path = (root/row[1]).resolve()
                if path.parent == (root/'images').resolve():
                    return path.read_bytes()
        raise OSError('Imagem permanece no armazenamento local da API; configure Storage ou a conexão da API')

    def image(self, name):
        return self._image(name)

    def mask(self, name):
        return self._image(name, mask=True)

    def configuration(self):
        result = self._get('configuracoes/'+self.device)
        if not result:
            raise ValueError('Configuração não sincronizada. Inicie backend/firebase_sync.py.')
        return result

    def save_configuration(self, revision, interval, limit, calibration=None):
        import math
        from ia.calibration import validate
        self.backend._admin(self.token)
        if any(isinstance(v,bool) or not isinstance(v,(float,int)) or not math.isfinite(v) for v in (interval,limit)) or not 1 <= interval <= 86400 or not .01 <= limit <= 100000:
            raise ValueError('Parâmetros fora dos limites permitidos')
        if calibration is not None:
            validate(calibration)
        def update(current):
            if not current or current.get('revision') != revision:
                raise ValueError('A configuração mudou; recarregue antes de salvar.')
            if limit <= current['hysteresis_cm']:
                raise ValueError('Limite deve ser maior que a histerese')
            result = dict(current, interval_seconds=interval, critical_level_cm=limit, revision=uuid.uuid4().hex)
            if calibration is not None:
                result['calibration'] = calibration
            return result
        return self._reference('configuracoes/'+self.device).transaction(update)

    # ---- alertas por e-mail (destinatários só no RTDB; a API não os devolve à Pi)
    def notification_settings(self):
        self.backend._admin(self.token)
        valor = self._get(f'configuracoes/{self.device}/notificacao_email') or {}
        return dict(destinatarios=list(valor.get('destinatarios') or []), atualizado_em=valor.get('atualizado_em', ''))

    def save_notification_recipients(self, texto):
        """Grava a lista validada sem mudar a revisão da configuração (a Pi não reaplica nada)."""
        sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
        from api.notificacao import validar_destinatarios
        user = self.backend._admin(self.token)
        lista = validar_destinatarios(texto)
        resultado = {}

        def gravar(atual):
            if not atual or 'revision' not in atual:
                raise ValueError('Configuração do dispositivo ainda não sincronizada.')
            resultado['valor'] = dict(destinatarios=lista, atualizado_em=datetime.now(timezone.utc).isoformat(),
                                      atualizado_por=user.get('email', ''))
            return dict(atual, notificacao_email=resultado['valor'])
        try:
            self._reference('configuracoes/'+self.device).transaction(gravar)
        except (ValueError, PermissionError):
            raise
        except Exception:
            raise ConnectionError('Não foi possível salvar os destinatários') from None
        return resultado['valor']

    def send_test_alert(self):
        """POST /v1/alertas/teste na API do Cloud Run com o ID token do ADM: mesmo caminho do alerta real."""
        import json
        from urllib.error import HTTPError, URLError
        from urllib.parse import urlsplit
        from urllib.request import Request, urlopen
        self.backend._admin(self.token)
        base = os.environ.get('IARAH_API_URL', '').strip().rstrip('/')
        partes = urlsplit(base)
        if partes.scheme != 'https' or not partes.hostname or not partes.hostname.endswith('.run.app') or partes.path or partes.query:
            raise ValueError('Configure IARAH_API_URL (https://...run.app) nos Secrets do painel.')
        pedido = Request(base + '/v1/alertas/teste', data=json.dumps({'device_id': self.device}).encode(), method='POST',
                         headers={'Content-Type': 'application/json', 'Authorization': 'Bearer ' + self.backend.id_token(self.token)})
        try:
            with urlopen(pedido, timeout=40) as resposta:   # partida a frio + SMTP
                return json.load(resposta)
        except HTTPError as exc:
            mensagens = {401: 'Sessão expirada; entre novamente.', 403: 'Ação exclusiva do perfil ADM.',
                         404: 'Dispositivo sem configuração na nuvem.', 429: 'Aguarde 1 minuto entre alertas de teste.',
                         503: 'E-mail não configurado na API (segredo SMTP) ou Firebase indisponível.'}
            raise ValueError(mensagens.get(exc.code, f'API respondeu HTTP {exc.code}.')) from None
        except (URLError, OSError, ValueError):
            raise ConnectionError('API na nuvem indisponível') from None

    # "Coletor conectado": heartbeat recebido há até 150 s. Cobre o modo direto (a cada 15 s) e o modo
    # cloud_run da B4 (a cada 60 s, com folga para um reenvio e a partida a frio do Cloud Run).
    LIMITE_ATIVO_S = 150

    def heartbeat(self):
        beat = self._get('dispositivos/'+self.device)
        if not beat:
            return dict(heartbeat=None, active=False)
        age = max(0, (datetime.now(timezone.utc)-datetime.fromisoformat(beat['received_at'])).total_seconds())
        return dict(heartbeat=beat, received_at=beat['received_at'], age_seconds=age, active=age<=self.LIMITE_ATIVO_S,
                    limite_s=self.LIMITE_ATIVO_S)

    def submit(self, payload):
        self.backend._admin(self.token)
        if payload['device_id'] != self.device or payload['source'] != 'ia':
            raise ValueError('Origem ou dispositivo inválido')
        image = validate_reading(payload)
        self.publisher.publish(payload, image)
        return dict(accepted=True, id=payload['id'], device_id=payload['device_id'])
