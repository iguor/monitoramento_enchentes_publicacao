"""Análises de segmentação e fila própria; não gera medições físicas nem alertas."""
import base64
from contextlib import contextmanager
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
from firebase_support import identifier

DATABASE = Path(__file__).resolve().parent/'runtime/analyses.sqlite3'


@contextmanager
def connection(database=DATABASE):
    database=Path(database)
    database.parent.mkdir(parents=True,exist_ok=True)
    db=sqlite3.connect(database,timeout=10)
    try:
        db.execute('''CREATE TABLE IF NOT EXISTS analyses (
            project_id TEXT, device_id TEXT, id TEXT, metadata TEXT NOT NULL,
            result TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'pending',
            PRIMARY KEY(project_id,device_id,id))''')
        # Fila por status: sem ele cada COUNT/SELECT de pendentes lia o banco inteiro (860 MB em 10/11/2026,
        # 2,2 s de CPU por consulta no sincronizador). Num banco grande a criação é lenta: fazer com os serviços
        # parados (deploy/manutencao_banco.py --indice) ou começar com banco novo (--arquivar).
        db.execute('CREATE INDEX IF NOT EXISTS analyses_fila ON analyses (project_id, device_id, status)')
        with db:
            yield db
    finally:
        db.close()


def save(result, project, device, source_name, database=DATABASE, processing_site='panel', acquisition='upload',
         horario_confiavel=None):
    identifier(device); identifier(result['id'])
    details=result['analysis']
    for field, maximum in [('image_base64',1_000_000),('mask_base64',200_000),('overlay_base64',200_000)]:
        data=base64.b64decode(result[field],validate=True)
        if not data.startswith(b'\x89PNG\r\n\x1a\n') or len(data)>maximum:
            raise ValueError('Imagem da análise inválida')
    metadata=dict(id=result['id'],device_id=device,source='ia',source_name=source_name,
                  timestamp=result['timestamp'],timestamp_ms=int(datetime.fromisoformat(result['timestamp']).timestamp()*1000),
                  timestamp_kind='capture' if acquisition == 'camera' else 'processing',
                  processing_site=processing_site,acquisition=acquisition,
                  water_fraction=details['water_fraction'],inference_ms=details['inference_ms'],
                  model_sha256=details['model_sha256'],calibrated=bool(details['valid']),
                  reason=details['reason'],images_location='panel_local')
    # Só texto: o arquivo original fica na Pi; o caminho é relativo (originais/AAAA-MM-DD/<id>.jpg).
    for field in ('resolution', 'quality', 'model_name', 'model_input_size'):
        if details.get(field) is not None:
            metadata[field]=details[field]
    if result.get('capture'):
        metadata['capture']=result['capture']
    if horario_confiavel is not None:
        # False: capturada antes do acerto de hora (sem RTC na Pi); o horário pode estar atrasado.
        metadata['horario_confiavel']=bool(horario_confiavel)
    # Nível só pertence ao contrato de medição; a análise de segmentação não o inventa.
    with connection(database) as db:
        db.execute('INSERT OR IGNORE INTO analyses (project_id,device_id,id,metadata,result) VALUES (?,?,?,?,?)',
                   (project,device,result['id'],json.dumps(metadata,allow_nan=False),json.dumps(result,allow_nan=False)))
    return result['id']


def records(project, device, database=DATABASE):
    identifier(device)
    with connection(database) as db:
        rows=db.execute('SELECT metadata FROM analyses WHERE project_id=? AND device_id=? ORDER BY json_extract(metadata,\'$.timestamp_ms\') DESC LIMIT 1000', (project,device)).fetchall()
    return [json.loads(row[0]) for row in rows]


def summary(project, device, database=DATABASE):
    with connection(database) as db:
        total,pending=db.execute("SELECT COUNT(*),COALESCE(SUM(status='pending'),0) FROM analyses WHERE project_id=? AND device_id=?",(project,device)).fetchone()
    return dict(analises=total,analises_pendentes=pending)


def result(project, device, name, database=DATABASE):
    identifier(device); identifier(name)
    with connection(database) as db:
        row=db.execute('SELECT result FROM analyses WHERE project_id=? AND device_id=? AND id=?',(project,device,name)).fetchone()
    if not row:
        raise OSError('Imagens da análise não disponíveis neste servidor')
    return json.loads(row[0])


def synchronize(project, device, publisher, database=DATABASE):
    with connection(database) as db:
        rows=db.execute("SELECT id,metadata,result FROM analyses WHERE project_id=? AND device_id=? AND status='pending' ORDER BY rowid LIMIT 50",(project,device)).fetchall()
    sent=0
    for name,metadata,content in rows:
        try:
            publisher.publish_analysis(json.loads(metadata),json.loads(content))
        except Exception:
            break
        with connection(database) as db:
            db.execute("UPDATE analyses SET status='sent' WHERE project_id=? AND device_id=? AND id=?",(project,device,name))
        sent+=1
    with connection(database) as db:
        pending=db.execute("SELECT COUNT(*) FROM analyses WHERE project_id=? AND device_id=? AND status='pending'",(project,device)).fetchone()[0]
    return dict(enviados=sent,pendentes=pending)
