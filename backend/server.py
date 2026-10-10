"""Receptor HTTP local de protótipo. Use túnel SSH para acesso remoto."""
from contextlib import contextmanager
import argparse
import base64
from datetime import datetime, timezone
import hashlib
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import math
from pathlib import Path
import re
import sqlite3
import secrets
from config_store import ConfigStore, ConflictError
from urllib.parse import urlsplit, parse_qs

MAX_BODY = 3_000_000


@contextmanager
def connection(path):
    db = sqlite3.connect(path)
    try:
        with db:
            yield db
    finally:
        db.close()



def validate(data):
    if not isinstance(data, dict):
        raise ValueError("Objeto JSON esperado")
    for key in ("id", "device_id"):
        if not isinstance(data.get(key), str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", data[key]):
            raise ValueError(f"{key} inválido")
    timestamp = datetime.fromisoformat(data["timestamp"])
    if timestamp.tzinfo is None:
        raise ValueError("Horário sem fuso")
    for key in ("nivel_cm", "critical_level_cm"):
        value = data[key]
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
            raise ValueError(f"{key} inválido")
    if not ((data["source"] == "synthetic" and data["scenario"] in ("normal", "subida", "transbordamento")) or (data["source"] == "ia" and data["scenario"] in ("images", "camera", "upload"))):
        raise ValueError("Origem ou cenário inválido")
    if not isinstance(data["alert_triggered"], bool):
        raise ValueError("Alerta inválido")
    image = base64.b64decode(data["image_base64"], validate=True)
    if not image.startswith(b"\x89PNG\r\n\x1a\n") or len(image) > 1_000_000:
        raise ValueError("Imagem PNG inválida ou muito grande")
    if data['source'] == 'ia':
        details = data.get('analysis')
        if not isinstance(details, dict) or details.get('valid') is not True:
            raise ValueError('Análise inválida')
        from ia.calibration import validate as validate_calibration
        calibration = validate_calibration(details['calibration'])
        if not calibration['enabled'] or details['nivel_cm'] != data['nivel_cm']:
            raise ValueError('Calibração ou nível incompatível')
        for key in ('inference_ms', 'waterline_px', 'water_fraction', 'surface_coverage'):
            value = details[key]
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
                raise ValueError('Metadado inválido')
        if not 0 <= details['waterline_px'] <= 255 or not 0 <= details['water_fraction'] <= 1 or not .6 <= details['surface_coverage'] <= 1:
            raise ValueError('Superfície inválida')
        expected = calibration['reference_level_cm'] + (calibration['reference_y']-details['waterline_px'])/calibration['pixels_per_cm']
        if abs(expected - data['nivel_cm']) > .002:
            raise ValueError('Nível diverge da calibração')
        if not re.fullmatch(r'[a-f0-9]{64}', details.get('model_sha256', '')):
            raise ValueError('Versão do modelo inválida')
        mask = base64.b64decode(data['mask_base64'], validate=True)
        if not mask.startswith(b'\x89PNG\r\n\x1a\n') or len(mask) > 200_000:
            raise ValueError('Máscara inválida')
    return image


def create_server(database, port=8000, config_path=None, analysis_database=None, project='iarah-c569a'):
    database = Path(database)
    database.parent.mkdir(parents=True, exist_ok=True)
    import analysis_store
    analysis_database = Path(analysis_database) if analysis_database else database.parent/'analyses.sqlite3'
    config_store = ConfigStore(config_path, database.parent / "control-token.txt") if config_path is not None else None
    with connection(database) as db:
        db.execute("CREATE TABLE IF NOT EXISTS heartbeats (device_id TEXT PRIMARY KEY, received_at TEXT NOT NULL, payload TEXT NOT NULL)")
        db.execute("""CREATE TABLE IF NOT EXISTS received (
            device_id TEXT, id TEXT, payload TEXT NOT NULL, digest TEXT NOT NULL,
            image BLOB NOT NULL, PRIMARY KEY(device_id,id))""")

    class Handler(BaseHTTPRequestHandler):
        def setup(self):
            super().setup()
            self.connection.settimeout(10)

        def reply(self, code, data):
            body = json.dumps(data).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            url = urlsplit(self.path)
            query = parse_qs(url.query)
            if url.path in ('/analyses', '/analysis-image'):
                device = query.get('device_id',['pi-001'])[0]
                try:
                    if url.path == '/analyses':
                        return self.reply(200, {'analyses':analysis_store.records(project,device,analysis_database)})
                    kind=query.get('kind',['image_base64'])[0]
                    if kind not in ('image_base64','mask_base64','overlay_base64'):
                        raise ValueError('Imagem inválida')
                    result=analysis_store.result(project,device,query.get('id',[''])[0],analysis_database)
                    content=base64.b64decode(result[kind])
                    self.send_response(200)
                    self.send_header('Content-Type','image/png')
                    self.send_header('Content-Length',str(len(content)))
                    self.end_headers()
                    self.wfile.write(content)
                    return
                except (OSError,ValueError,KeyError):
                    return self.reply(404,{'error':'Análise ou imagem indisponível'})
            if url.path == '/firebase-status':
                from firebase_sync import status
                return self.reply(200, status(database))
            if url.path == "/heartbeat":
                with connection(database) as db:
                    row = db.execute("SELECT received_at,payload FROM heartbeats WHERE device_id=?", (query.get("device_id", [""])[0],)).fetchone()
                if row is None:
                    return self.reply(200, {"heartbeat": None, "active": False})
                age = max(0, (datetime.now(timezone.utc)-datetime.fromisoformat(row[0])).total_seconds())
                return self.reply(200, {"heartbeat":json.loads(row[1]), "received_at":row[0], "age_seconds":age, "active":age <= 35})
            if url.path == "/configuration":
                if config_store is None:
                    return self.reply(503, {"error": "Configuração remota não habilitada nesta API"})
                try:
                    settings = config_store.public()
                    if query.get("device_id", [""])[0] != settings["device_id"]:
                        return self.reply(404, {"error": "Dispositivo não encontrado"})
                    return self.reply(200, settings)
                except (OSError, ValueError, KeyError):
                    return self.reply(503, {"error": "Configuração local indisponível"})
            if url.path == "/readings":
                device = query.get("device_id", ["pi-001"])[0]
                with connection(database) as db:
                    rows = db.execute("SELECT payload FROM received WHERE device_id=? ORDER BY julianday(json_extract(payload,'$.timestamp')) DESC, id DESC LIMIT 10001", (device,)).fetchall()
                return self.reply(200, {"readings": [{k:v for k,v in json.loads(row[0]).items() if k != "mask_base64"} for row in rows[:10000]], "truncated": len(rows) > 10000})
            if url.path == '/mask':
                with connection(database) as db:
                    row = db.execute('SELECT payload FROM received WHERE device_id=? AND id=?', (query.get('device_id', [''])[0], query.get('id', [''])[0])).fetchone()
                encoded = json.loads(row[0]).get('mask_base64') if row else None
                if not encoded:
                    return self.reply(404, {'error': 'Máscara inexistente'})
                content = base64.b64decode(encoded)
                self.send_response(200)
                self.send_header('Content-Type', 'image/png')
                self.send_header('Content-Length', str(len(content)))
                self.end_headers()
                self.wfile.write(content)
                return
            if url.path == "/image":
                with connection(database) as db:
                    row = db.execute("SELECT image FROM received WHERE device_id=? AND id=?", (query.get("device_id", [""])[0], query.get("id", [""])[0])).fetchone()
                if row is None:
                    return self.reply(404, {"error": "Imagem inexistente"})
                self.send_response(200)
                self.send_header("Content-Type", "image/png")
                self.send_header("Content-Length", str(len(row[0])))
                self.end_headers()
                self.wfile.write(row[0])
                return
            if self.path != "/health":
                return self.reply(404, {"error": "Rota inexistente"})
            with connection(database) as db:
                count = db.execute("SELECT COUNT(*) FROM received").fetchone()[0]
            self.reply(200, {"status": "ok", "received": count})

        def do_PUT(self):
            if self.path != "/configuration" or config_store is None:
                return self.reply(404, {"error": "Configuração remota indisponível"})
            if not secrets.compare_digest(self.headers.get("Authorization", ""), "Bearer " + config_store.token):
                return self.reply(403, {"error": "Chave de controle ausente ou inválida"})
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= 4096:
                    return self.reply(413, {"error": "Tamanho inválido"})
                change = json.loads(self.rfile.read(size))
                if not isinstance(change, dict):
                    raise ValueError("Objeto JSON esperado")
                result = config_store.update(change)
                return self.reply(200, result)
            except ConflictError as exc:
                return self.reply(409, {"error": str(exc)})
            except (ValueError, KeyError, TypeError) as exc:
                return self.reply(400, {"error": str(exc)})
            except OSError:
                return self.reply(503, {"error": "Não foi possível salvar a configuração"})

        def do_POST(self):
            if self.path == "/heartbeat":
                if config_store is None or not secrets.compare_digest(self.headers.get("Authorization", ""), "Bearer " + config_store.token):
                    return self.reply(403, {"error":"Sinal não autorizado"})
                try:
                    size = int(self.headers.get("Content-Length", "0"))
                    if not 0 < size <= 4096:
                        raise ValueError("Tamanho inválido")
                    data = json.loads(self.rfile.read(size))
                    if not isinstance(data, dict) or data["device_id"] != config_store.public()["device_id"]:
                        raise ValueError("Dispositivo inválido")
                    for field in ("interval_seconds", "critical_level_cm", "hysteresis_cm"):
                        value = data[field]
                        if isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value) or value < 0:
                            raise ValueError("Valor inválido")
                    if type(data["pending"]) is not int or data["pending"] < 0:
                        raise ValueError("Fila inválida")
                    if datetime.fromisoformat(data["sampled_at"]).tzinfo is None:
                        raise ValueError("Horário inválido")
                    temp = data["cpu_c"]
                    if temp is not None and (isinstance(temp,bool) or not isinstance(temp,(float,int)) or not math.isfinite(temp) or not -40 <= temp <= 150):
                        raise ValueError("Temperatura inválida")
                    with connection(database) as db:
                        db.execute("INSERT INTO heartbeats VALUES (?,?,?) ON CONFLICT(device_id) DO UPDATE SET received_at=excluded.received_at,payload=excluded.payload", (data["device_id"],datetime.now(timezone.utc).isoformat(),json.dumps(data,allow_nan=False)))
                    return self.reply(200, {"accepted":True})
                except (ValueError, KeyError, TypeError):
                    return self.reply(400, {"error":"Sinal inválido"})
                except (OSError, sqlite3.Error):
                    return self.reply(503, {"error":"Telemetria indisponível"})
            if self.path != "/readings":
                return self.reply(404, {"error": "Rota inexistente"})
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= MAX_BODY:
                    return self.reply(413, {"error": "Tamanho inválido"})
                data = json.loads(self.rfile.read(size))
                image = validate(data)
                if data['source'] == 'ia' and config_store is not None:
                    if not secrets.compare_digest(self.headers.get('Authorization', ''), 'Bearer ' + config_store.token):
                        return self.reply(403, {'error': 'Envio de IA exige chave de controle'})
                metadata = {key: data[key] for key in ("id", "device_id", "timestamp", "nivel_cm", "critical_level_cm", "source", "scenario", "alert_triggered")}
                if data['source'] == 'ia':
                    metadata.update(analysis=data['analysis'], mask_base64=data['mask_base64'])
                payload = json.dumps(metadata, sort_keys=True, allow_nan=False)
                digest = hashlib.sha256(payload.encode() + image).hexdigest()
                with connection(database) as db:
                    existing = db.execute("SELECT digest FROM received WHERE device_id=? AND id=?", (data["device_id"], data["id"])).fetchone()
                    if existing and existing[0] != digest:
                        return self.reply(409, {"error": "Identificador já usado para outro conteúdo"})
                    db.execute("INSERT OR IGNORE INTO received VALUES (?,?,?,?,?)", (data["device_id"], data["id"], payload, digest, image))
                self.reply(200, {"accepted": True, "id": data["id"], "device_id": data["device_id"]})
            except (ValueError, KeyError, TypeError, OSError):
                self.reply(400, {"error": "Registro inválido"})
            except sqlite3.Error:
                self.reply(503, {"error": "Armazenamento indisponível"})

    return HTTPServer(("127.0.0.1", port), Handler)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--database", type=Path, default=Path(__file__).parent / "runtime/received.sqlite3")
    parser.add_argument("--config", type=Path, default=Path(__file__).resolve().parents[1] / "raspberry/config.json")
    parser.add_argument('--analysis-database',type=Path,default=Path(__file__).resolve().parents[1]/'runtime/analyses.sqlite3')
    parser.add_argument('--project',default='iarah-c569a')
    args = parser.parse_args()
    server = create_server(args.database, args.port, args.config,args.analysis_database,args.project)
    print(f"API local: http://127.0.0.1:{server.server_port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
