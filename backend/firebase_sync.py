"""Segunda fila persistente: SQLite da API -> Firebase. Executável independente."""
import argparse
from contextlib import contextmanager
import base64
from datetime import datetime, timezone
import json
import logging
from pathlib import Path
import signal
import sqlite3
import sys
import threading
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from firebase_support import Settings, app as firebase_app


@contextmanager
def connection(database):
    db = sqlite3.connect(database, timeout=10)
    try:
        with db:
            yield db
    finally:
        db.close()


def prepare(database):
    with connection(database) as db:
        db.execute('''CREATE TABLE IF NOT EXISTS firebase_exports (
            device_id TEXT, id TEXT, status TEXT NOT NULL, attempts INTEGER NOT NULL,
            last_error TEXT, updated_at TEXT, PRIMARY KEY(device_id,id))''')
        db.execute('CREATE TABLE IF NOT EXISTS firebase_controls (device_id TEXT PRIMARY KEY, revision TEXT)')


def status(database):
    prepare(database)
    with connection(database) as db:
        pending = db.execute("""SELECT COUNT(*) FROM received r LEFT JOIN firebase_exports f
            ON r.device_id=f.device_id AND r.id=f.id WHERE json_extract(r.payload,'$.source')='ia'
            AND COALESCE(f.status,'pending')!='sent'""").fetchone()[0]
        sent = db.execute("SELECT COUNT(*) FROM firebase_exports WHERE status='sent'").fetchone()[0]
        last = db.execute('SELECT status,updated_at,last_error FROM firebase_exports ORDER BY updated_at DESC LIMIT 1').fetchone()
    return dict(pending=pending, sent=sent, last_status=last[0] if last else None,
                last_update=last[1] if last else None, last_error=last[2] if last else None)


class Publisher:
    def __init__(self, settings=None):
        from firebase_admin import db, storage
        self.settings = settings or Settings.load()
        self.app = firebase_app(self.settings)
        self.db = db
        self.bucket = storage.bucket(app=self.app) if self.settings.storage_bucket else None

    PREVIEWS_KEPT = 4
    SUMMARY_FIELDS = ('id','timestamp','timestamp_ms','acquisition','source_name','water_fraction','inference_ms',
                      'model_name','model_sha256','calibrated','reason')

    def _ref(self, path):
        return self.db.reference(path,app=self.app)

    def summary_of(self, metadata):
        """Última análise em poucos campos, para o painel atualizar a cada 10 s sem ler o histórico."""
        item={key:metadata[key] for key in self.SUMMARY_FIELDS if metadata.get(key) is not None}
        quality=metadata.get('quality') or {}
        item.update(imagem_inadequada=bool(quality.get('imagem_inadequada',False)),motivo=quality.get('motivo',''))
        return item

    def publish_analysis(self, metadata, result):
        from segmentation_media import previews
        device,name=metadata['device_id'],metadata['id']
        record=dict(metadata)
        preview=dict(previews(result),timestamp_ms=metadata['timestamp_ms'])
        # (a) Prévia nova primeiro, com set na própria chave: sem transação no nó (antes baixava ~85 KB por análise).
        self._ref(f'previews/{device}/{name}').set(preview)
        record['images_location']='rtdb_preview'
        # Galeria: uma miniatura por captura da câmera, gravada na chave da análise (sem transação no nó).
        # galeria_tempos guarda só o horário, para contar o período sem baixar as miniaturas.
        from segmentation_media import gallery_entry
        entry=gallery_entry(metadata,result)
        if entry is not None:
            self.db.reference(f"galeria/{metadata['device_id']}/{metadata['id']}",app=self.app).set(entry)
            self.db.reference(f"galeria_tempos/{metadata['device_id']}/{metadata['id']}",app=self.app).set(metadata['timestamp_ms'])
        if self.bucket is not None:
            prefix=f"analises/{metadata['device_id']}/{metadata['id']}"
            for field,suffix in [('image_base64','.png'),('mask_base64','-mask.png'),('overlay_base64','-overlay.png')]:
                self.bucket.blob(prefix+suffix).upload_from_string(base64.b64decode(result[field]),content_type='image/png',timeout=15,retry=None)
            record['images_location']='firebase_storage'
        self.db.reference(f"analises/{metadata['device_id']}/{metadata['id']}",app=self.app).set(record)
        # (b) Resumo: última análise e as 4 prévias mantidas. Uma análise atrasada (mais antiga) não vira "última".
        current=self._ref('resumo/'+device).get() or {}
        kept=dict(current.get('previews') or {})
        kept[name]=metadata['timestamp_ms']
        ordered=sorted(kept.items(),key=lambda item:(item[1],item[0]))
        kept=dict(ordered[-self.PREVIEWS_KEPT:])
        latest=current.get('ultima') or {}
        if not latest or (metadata['timestamp_ms'],name) >= (latest.get('timestamp_ms',0),latest.get('id','')):
            latest=self.summary_of(metadata)
        self._ref('resumo/'+device).set(dict(ultima=latest,previews=kept,atualizado_em=datetime.now(timezone.utc).isoformat()))
        # (c) Só depois apaga as prévias que saíram: o painel nunca aponta para uma prévia inexistente.
        for old,_ in ordered[:-self.PREVIEWS_KEPT]:
            self._ref(f'previews/{device}/{old}').delete()

    def reconcile_previews(self, device):
        """Na inicialização: deixa previews/{device} com no máximo 4 itens, todos listados no resumo.
        Usa leitura rasa (só as chaves); só baixa as prévias se o resumo ainda não existir."""
        keys=set((self._ref('previews/'+device).get(shallow=True) or {}).keys())
        summary=self._ref('resumo/'+device).get()
        created=False
        if not summary:
            if not keys:
                return dict(removidas=0,resumo='ausente')
            created=True
            items=self._ref('previews/'+device).get() or {}
            ordered=sorted(((k,v.get('timestamp_ms',0)) for k,v in items.items()),key=lambda item:(item[1],item[0]))
            kept=dict(ordered[-self.PREVIEWS_KEPT:])
            newest=ordered[-1][0]
            metadata=self._ref(f'analises/{device}/{newest}').get() or dict(id=newest,timestamp_ms=kept[newest])
            summary=dict(ultima=self.summary_of(dict(metadata,id=newest)),previews=kept,atualizado_em=datetime.now(timezone.utc).isoformat())
            self._ref('resumo/'+device).set(summary)
        kept=set((summary.get('previews') or {}).keys())
        extra=sorted(keys-kept)
        for name in extra:
            self._ref(f'previews/{device}/{name}').delete()
        return dict(removidas=len(extra),resumo='criado' if created else 'existente')

    def publish(self, metadata, image):
        device, identifier = metadata['device_id'], metadata['id']
        record = {k:v for k,v in metadata.items() if k not in ('mask_base64','image_base64','overlay_base64')}
        record.update(timestamp_ms=int(datetime.fromisoformat(metadata['timestamp']).timestamp()*1000),
                      nivel_m=metadata['nivel_cm']/100, limite_ultrapassado=metadata['nivel_cm'] >= metadata['critical_level_cm'],
                      images_location='local_api')
        analysis = metadata.get('analysis', {})
        # Campos da modelagem do TCC. Informações não medidas não recebem valores fictícios.
        record['metadados'] = dict(id_medicao=identifier,
                                  tempo_inferencia_ms=analysis.get('inference_ms'),
                                  temperatura_cpu=metadata.get('cpu_temperature_c'),
                                  condicao_luminosidade=metadata.get('lighting_condition'),
                                  origem=metadata.get('source'))
        if self.bucket is not None:
            prefix = f'imagens/{device}/{identifier}'
            self.bucket.blob(prefix+'.png').upload_from_string(image, content_type='image/png', timeout=15, retry=None)
            self.bucket.blob(prefix+'-mask.png').upload_from_string(base64.b64decode(metadata['mask_base64']), content_type='image/png', timeout=15, retry=None)
            record.update(image_path=prefix+'.png', mask_path=prefix+'-mask.png', images_location='firebase_storage')
            # URL identifica o objeto privado; o painel lê via SDK autenticado.
            record['imagem_url'] = 'https://storage.googleapis.com/'+quote(self.bucket.name, safe='')+'/'+quote(prefix+'.png', safe='/')
        updates = {f'medicoes/{device}/{identifier}': record}
        if metadata['alert_triggered']:
            updates[f'alertas/{device}/{identifier}'] = dict(id=identifier, id_medicao=identifier, nivel_cm=metadata['nivel_cm'],
                timestamp_alerta=metadata['timestamp'], timestamp=metadata['timestamp'],
                timestamp_ms=record['timestamp_ms'],  # consulta por período nos Logs (índice em database.rules.json)
                mensagem='Nível crítico atingido', notificacao_status='nao_configurada')
        # Chave estável: uma repetição da fila não cria uma segunda medição/alerta.
        self.db.reference('/', app=self.app).update(updates)

    def controls(self, database, config_path):
        from config_store import ConfigStore
        store = ConfigStore(config_path, Path(database).parent/'control-token.txt')
        local = store.public()
        reference = self.db.reference('configuracoes/'+local['device_id'], app=self.app)
        desired = reference.transaction(lambda current: current or local)
        with connection(database) as db:
            row = db.execute('SELECT revision FROM firebase_controls WHERE device_id=?', (local['device_id'],)).fetchone()
        if not row or row[0] != desired['revision']:
            change = {k:desired[k] for k in ('device_id', 'interval_seconds', 'critical_level_cm')}
            change.update(revision=local['revision'], calibration=desired['calibration'])
            store.update(change)
            with connection(database) as db:
                db.execute('INSERT INTO firebase_controls VALUES (?,?) ON CONFLICT(device_id) DO UPDATE SET revision=excluded.revision', (local['device_id'], desired['revision']))
        with connection(database) as db:
            beat = db.execute('SELECT received_at,payload FROM heartbeats WHERE device_id=?', (local['device_id'],)).fetchone()
        if beat:
            self.db.reference('dispositivos/'+local['device_id'], app=self.app).set(dict(json.loads(beat[1]), received_at=beat[0]))


def synchronize(database, publisher, limit=10):
    prepare(database)
    with connection(database) as db:
        rows = db.execute("""SELECT r.device_id,r.id,r.payload,r.image FROM received r LEFT JOIN firebase_exports f
            ON r.device_id=f.device_id AND r.id=f.id WHERE json_extract(r.payload,'$.source')='ia'
            AND COALESCE(f.status,'pending')!='sent' ORDER BY r.rowid LIMIT ?""", (limit,)).fetchall()
    count = 0
    for device, identifier, payload, image in rows:
        state, error = 'sent', None
        try:
            publisher.publish(json.loads(payload), image)
        except Exception as exc:
            state, error = 'pending', type(exc).__name__
            logging.warning('Firebase não confirmou o registro %s; fila preservada (%s)', identifier, error)
        with connection(database) as db:
            db.execute('''INSERT INTO firebase_exports VALUES (?,?,?,1,?,?)
                ON CONFLICT(device_id,id) DO UPDATE SET status=excluded.status,
                attempts=attempts+1,last_error=excluded.last_error,updated_at=excluded.updated_at''',
                (device, identifier, state, error, datetime.now(timezone.utc).isoformat()))
        if state != 'sent':
            break
        count += 1
    return count


SYNC_MODES = ('firebase_direto', 'cloud_run')


def sync_mode(config_path):
    """Chave sync_mode do raspberry/config.json: 'firebase_direto' (padrão, igual a antes) ou 'cloud_run'.
    Sem troca automática: um valor desconhecido impede o início."""
    try:
        value = json.loads(Path(config_path).read_text(encoding='utf-8')).get('sync_mode', 'firebase_direto')
    except (OSError, ValueError):
        value = 'firebase_direto'
    if value not in SYNC_MODES:
        raise SystemExit(f'sync_mode inválido: {value!r} (use firebase_direto ou cloud_run)')
    return value


def run_cloud(args):
    """Modo cloud_run: envia pela API na nuvem (backend/envio_nuvem.py); não usa a conta de serviço."""
    from envio_nuvem import EnvioNuvem
    config = json.loads(Path(args.config).read_text(encoding='utf-8'))
    originals = (Path(args.config).parent/config.get('originals_dir', '../runtime/originais')).resolve()
    try:
        sender = EnvioNuvem(args.config, args.database, args.analysis_database, originals,
                            project_id=config.get('firebase_project_id', 'iarah-c569a'))
    except (OSError, ValueError) as exc:
        logging.error('Modo cloud_run sem credencial válida: %s', exc)
        return 1
    if args.status:
        print(json.dumps(sender.fila(), indent=2, ensure_ascii=False))
        return 0
    stop = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.set())
    logging.info('Sincronizador no modo cloud_run, como %s', sender.nuvem)
    while not stop.is_set():
        print(json.dumps(sender.ciclo(), ensure_ascii=False), flush=True)
        if args.once:
            break
        stop.wait(15)
    return 0


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--database', type=Path, default=Path(__file__).parent/'runtime/received.sqlite3')
    parser.add_argument('--config', type=Path, default=Path(__file__).resolve().parents[1]/'raspberry/config.json')
    parser.add_argument('--once', action='store_true')
    parser.add_argument('--status', action='store_true')
    parser.add_argument('--analysis-database', type=Path, default=Path(__file__).resolve().parents[1]/'runtime/analyses.sqlite3')
    args = parser.parse_args()
    if not args.database.exists():
        parser.exit(1, 'Inicie a API local primeiro.\n')
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')
    prepare(args.database)
    mode = sync_mode(args.config)
    if mode == 'cloud_run':
        raise SystemExit(run_cloud(args))
    if args.status:
        print(json.dumps(status(args.database), indent=2))
        raise SystemExit(0)
    publisher = Publisher()
    stop = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.set())
    reconciled = False
    while not stop.is_set():
        try:
            publisher.controls(args.database, args.config)
            import analysis_store
            from config_store import ConfigStore
            device=ConfigStore(args.config,args.database.parent/'control-token.txt').public()['device_id']
            if not reconciled:
                logging.info('Prévias reconciliadas: %s', json.dumps(publisher.reconcile_previews(device)))
                reconciled = True
            analyses=analysis_store.synchronize(publisher.settings.project_id,device,publisher,args.analysis_database)
            print(json.dumps(dict(enviados=synchronize(args.database, publisher),analises_enviadas=analyses['enviados'],analises_pendentes=analyses['pendentes'], **status(args.database))), flush=True)
        except Exception as exc:
            logging.error('Sincronização Firebase indisponível; nova tentativa em 15 segundos (%s)', type(exc).__name__)
            if args.once:
                raise SystemExit(1)
        if args.once:
            break
        stop.wait(15)
