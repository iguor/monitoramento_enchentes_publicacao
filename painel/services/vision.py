"""IA em processo isolado e fila local persistente para imagens enviadas pelo painel."""
import base64
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import uuid

ROOT = Path(__file__).resolve().parents[2]
# Mesmo modelo da Pi em campo (chave `model` do config da Raspberry). Sem isto, ia/inference.py
# cai no modelo antigo e a Análise IA não bate com a Galeria. IARAH_MODEL definido no ambiente prevalece.
MODELO_PAINEL = ROOT/'ia/unet_iarah_resnet_final.tflite'
sys.path.insert(0, str(ROOT))
from raspberry.storage import Storage
from raspberry.sync import synchronize


def analyze(content, calibration):
    python = os.environ.get('MONITORAMENTO_IA_PYTHON')
    if not python:
        candidate = ROOT / 'ia/.venv' / ('Scripts/python.exe' if os.name == 'nt' else 'bin/python')
        python = str(candidate) if candidate.is_file() else sys.executable
    runtime = ROOT / 'runtime/ia'
    runtime.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=runtime) as tmp:
        folder = Path(tmp)
        (folder/'input').write_bytes(content)
        (folder/'calibration.json').write_text(json.dumps(calibration), encoding='utf-8')
        flags = {'creationflags': subprocess.CREATE_NO_WINDOW} if os.name == 'nt' else {}
        env = dict(os.environ)
        env.setdefault('IARAH_MODEL', str(MODELO_PAINEL))
        result = subprocess.run([python, str(ROOT/'ia/analyze.py'), '--image', str(folder/'input'),
                                 '--calibration', str(folder/'calibration.json'), '--output', str(folder/'result.json')],
                                capture_output=True, timeout=180, env=env, **flags)
        if result.returncode:
            raise ValueError('Não foi possível executar a IA. Confira o ambiente em ia/.venv e docs/INTEGRACAO_IA.md. ' + result.stderr.decode('utf-8', errors='replace')[-700:])
        output = json.loads((folder/'result.json').read_text(encoding='utf-8'))
    output.update(id=uuid.uuid4().hex, timestamp=datetime.now(timezone.utc).isoformat())
    return output


def queue_result(result, client, settings):
    if not result['analysis']['valid']:
        raise ValueError('Resultado sem medição válida')
    runtime = ROOT/'runtime/ia'
    (runtime/'images').mkdir(parents=True, exist_ok=True)
    store = Storage(runtime/'monitoramento.sqlite3')
    try:
        destination = runtime/'destination.json'
        expected = {'endpoint': client.endpoint}
        if destination.exists() and json.loads(destination.read_text()) != expected and store.summary()['envios_pendentes']:
            raise ValueError('Há pendências para outra API. Envie-as antes de mudar o destino.')
        destination.write_text(json.dumps(expected), encoding='utf-8')
        found = store.db.execute('SELECT device_id FROM readings WHERE id=?', (result['id'],)).fetchone()
        if found and found[0] != client.device:
            raise ValueError('Análise já registrada para outro dispositivo')
        if not found:
            path = runtime/'images'/f"{result['id']}.png"
            path.write_bytes(base64.b64decode(result['image_base64']))
            details = dict(result['analysis'], acquisition='upload', timestamp_kind='processing')
            reading = dict(id=result['id'], device_id=client.device, timestamp=result['timestamp'],
                           nivel_cm=details['nivel_cm'], image_path='images/'+path.name, source='ia', scenario='upload',
                           critical_level_cm=settings['critical_level_cm'],
                           extra=dict(analysis=details, mask_base64=result['mask_base64']))
            try:
                store.save(reading, settings['hysteresis_cm'])
            except Exception:
                path.unlink(missing_ok=True)
                raise
    finally:
        store.close()
    return flush(client)


def flush(client):
    runtime = ROOT/'runtime/ia'
    runtime.mkdir(parents=True, exist_ok=True)
    store = Storage(runtime/'monitoramento.sqlite3')
    try:
        # A fila é separada por destino para não reenviar dados a uma API diferente.
        destination = runtime/'destination.json'
        expected = {'endpoint': client.endpoint}
        if destination.exists() and json.loads(destination.read_text()) != expected and store.summary()['envios_pendentes']:
            raise ValueError('Há pendências para outra API. Restaure o endereço anterior antes de enviar.')
        destination.write_text(json.dumps(expected), encoding='utf-8')
        if hasattr(client, 'submit'):
            sent = 0
            for reading in store.pending():
                payload = dict(reading)
                path = (runtime/payload.pop('image_path')).resolve()
                if path.parent != (runtime/'images').resolve():
                    raise ValueError('Imagem fora da fila local')
                payload['image_base64'] = base64.b64encode(path.read_bytes()).decode()
                try:
                    ack = client.submit(payload)
                except PermissionError:
                    raise
                except Exception:
                    break
                if ack.get('accepted') is not True or ack.get('id') != payload['id'] or ack.get('device_id') != payload['device_id']:
                    break
                store.mark_sent(payload['id'])
                sent += 1
        else:
            sent = synchronize(dict(runtime_dir=runtime, api_url=client.endpoint, token_path=Path(os.environ.get('MONITORAMENTO_API_TOKEN_FILE', str(ROOT/'runtime/api-token.txt')))), store, budget_seconds=10)
        return dict(enviados=sent, **store.summary())
    finally:
        store.close()
