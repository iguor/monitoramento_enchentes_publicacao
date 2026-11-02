"""Leituras autorizadas do RTDB e de imagens privadas no Storage."""
import base64
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
import sqlite3
import sys
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[2]/'backend'))
from firebase_support import identifier
from firebase_sync import Publisher
from server import validate as validate_reading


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

    def readings(self):
        try:
            rows = self._reference('medicoes/'+self.device).order_by_child('timestamp_ms').limit_to_last(10001).get() or {}
            values = sorted(rows.values(), key=lambda r:r['timestamp'], reverse=True)
            return dict(readings=values[:10000], truncated=len(values)>10000)
        except PermissionError:
            raise
        except Exception:
            raise ConnectionError('Não foi possível carregar as medições do Firebase') from None

    def analyses(self):
        try:
            rows=self._reference('analises/'+self.device).order_by_child('timestamp_ms').limit_to_last(1000).get() or {}
            return sorted(rows.values(),key=lambda row:row['timestamp'],reverse=True)
        except PermissionError:
            raise
        except Exception:
            raise ConnectionError('Não foi possível consultar as análises Firebase') from None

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

    def gallery_count(self, start_ms, end_ms):
        """Total de capturas no período pelo índice leve galeria_tempos (só o horário de cada id)."""
        try:
            rows = (self._reference('galeria_tempos/'+self.device).order_by_value()
                    .start_at(start_ms).end_at(end_ms).get()) or {}
        except PermissionError:
            raise
        except Exception:
            raise ConnectionError('Não foi possível contar as imagens da Galeria') from None
        return len(rows)

    def analysis_image(self, name, kind='image_base64'):
        identifier(name)
        if kind not in ('image_base64','mask_base64','overlay_base64'):
            raise ValueError('Imagem inválida')
        preview=self._get('previews/'+self.device+'/'+name)
        if preview and kind in preview:
            return base64.b64decode(preview[kind],validate=True)
        metadata=self._get('analises/'+self.device+'/'+name)
        if not metadata:
            raise OSError('Análise inexistente')
        if metadata.get('images_location') == 'firebase_storage' and self.publisher.bucket:
            suffix={'image_base64':'.png','mask_base64':'-mask.png','overlay_base64':'-overlay.png'}[kind]
            return self.publisher.bucket.blob(f'analises/{self.device}/{name}{suffix}').download_as_bytes(timeout=10,retry=None)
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
        if self.publisher.bucket is not None:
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

    def heartbeat(self):
        beat = self._get('dispositivos/'+self.device)
        if not beat:
            return dict(heartbeat=None, active=False)
        age = max(0, (datetime.now(timezone.utc)-datetime.fromisoformat(beat['received_at'])).total_seconds())
        return dict(heartbeat=beat, received_at=beat['received_at'], age_seconds=age, active=age<=35)

    def submit(self, payload):
        self.backend._admin(self.token)
        if payload['device_id'] != self.device or payload['source'] != 'ia':
            raise ValueError('Origem ou dispositivo inválido')
        image = validate_reading(payload)
        self.publisher.publish(payload, image)
        return dict(accepted=True, id=payload['id'], device_id=payload['device_id'])
