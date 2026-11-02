"""Telemetria independente do intervalo de coleta; sem acesso concorrente ao SQLite."""
from datetime import datetime, timezone
import json
import logging
import math
from pathlib import Path
import threading
import shutil
from urllib.request import Request, urlopen


def temperature(path=Path('/sys/class/thermal/thermal_zone0/temp')):
    try:
        value = float(path.read_text().strip()) / 1000
        return value if math.isfinite(value) and -40 <= value <= 150 else None
    except (OSError, ValueError):
        return None


class Heartbeat:
    def __init__(self, token_path):
        self.token_path = Path(token_path)
        self.lock = threading.Lock()
        self.snapshot = None
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self.run, daemon=True)

    def update(self, config, pending):
        if config.get('analysis_database') and config.get('firebase_project_id'):
            import analysis_store
            config['_analysis_pending']=analysis_store.summary(config['firebase_project_id'],config['device_id'],config['analysis_database'])['analises_pendentes']
        with self.lock:
            self.snapshot = {k:config[k] for k in ('device_id','interval_seconds','critical_level_cm','hysteresis_cm')}
            self.snapshot.update(api_url=config.get('api_url',''), pending=pending,
                                 sampled_at=datetime.now(timezone.utc).isoformat())
            self.snapshot.update(source_mode=config.get('source_mode', 'synthetic'),
                                 calibration=config.get('calibration'),
                                 last_success=config.get('_last_success'), last_error=config.get('_last_error', ''),
                                 camera_status=config.get('_camera_status', 'não utilizada'),
                                 camera_failures=config.get('_camera_failures', 0),
                                 camera_last_error=config.get('_camera_last_error', ''),
                                 model=Path(str(config.get('model') or 'unet_iarah_model.tflite')).name,
                                 model_error=config.get('_model_error', ''))
            self.snapshot.update(last_analysis=config.get('_last_analysis'),analysis_pending=config.get('_analysis_pending',0))
            try:
                disk = shutil.disk_usage(config['runtime_dir'])
                self.snapshot.update(disk_free_bytes=disk.free, disk_total_bytes=disk.total)
            except OSError:
                self.snapshot.update(disk_free_bytes=None, disk_total_bytes=None)

    def start(self):
        self.thread.start()

    def run(self):
        while not self.stop.is_set():
            with self.lock:
                data = dict(self.snapshot) if self.snapshot else None
            if data and data['api_url']:
                endpoint = data.pop('api_url')
                data['cpu_c'] = temperature()
                try:
                    secret = self.token_path.read_text().strip()
                    request = Request(endpoint.rstrip('/')+'/heartbeat', data=json.dumps(data).encode(),
                                      headers={'Content-Type':'application/json','Authorization':'Bearer '+secret})
                    with urlopen(request, timeout=3) as response:
                        response.read(1024)
                except (OSError, ValueError):
                    logging.warning('Sinal de atividade não enviado; nova tentativa em 10 segundos')
            self.stop.wait(10)

    def close(self):
        self.stop.set()
        self.thread.join(timeout=5)
