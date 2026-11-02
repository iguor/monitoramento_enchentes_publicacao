"""Configuração independente do diretório de onde o comando foi chamado."""
import json
import math
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ia.calibration import DEFAULT, validate as validate_calibration


def load_config(path):
    path = Path(path).resolve()
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data.get("device_id"), str) or not data["device_id"].strip():
        raise ValueError("device_id deve ser um texto não vazio")
    for name in ("interval_seconds", "critical_level_cm", "hysteresis_cm"):
        value = data.get(name)
        if isinstance(value, bool) or not isinstance(value, (float, int)) or not math.isfinite(value):
            raise ValueError(f"{name} deve ser um número finito")
    if data["interval_seconds"] <= 0 or data["critical_level_cm"] <= 0:
        raise ValueError("Intervalo e limite devem ser positivos")
    if not 0 <= data["hysteresis_cm"] < data["critical_level_cm"]:
        raise ValueError("Histerese deve ser não negativa e menor que o limite")
    if data.get("scenario") not in ("normal", "subida", "transbordamento"):
        raise ValueError("Cenário inválido")
    if not isinstance(data.get("runtime_dir"), str) or not data["runtime_dir"].strip():
        raise ValueError("runtime_dir deve indicar uma pasta")
    data["runtime_dir"] = (path.parent / data["runtime_dir"]).resolve()
    endpoint = data.get("api_url", "")
    if not isinstance(endpoint, str):
        raise ValueError("api_url deve ser texto")
    if endpoint:
        from urllib.parse import urlsplit
        parsed = urlsplit(endpoint)
        if parsed.scheme != "http" or parsed.hostname not in ("127.0.0.1", "localhost") or parsed.path not in ("", "/") or parsed.query or parsed.fragment or parsed.username:
            raise ValueError("Use uma API HTTP local via 127.0.0.1 ou localhost; acesso remoto por túnel SSH")
    data['source_mode'] = data.get('source_mode', 'synthetic')
    if data['source_mode'] not in ('synthetic', 'images', 'camera', 'auto'):
        raise ValueError('Fonte inválida')
    data['camera_model'] = data.get('camera_model', '046d:0825')
    if not isinstance(data['camera_model'], str) or not data['camera_model'].strip():
        raise ValueError('camera_model deve ser um texto não vazio')
    size = data.get('capture_size', [1280, 720])
    if (not isinstance(size, list) or len(size) != 2
            or any(isinstance(v, bool) or not isinstance(v, int) or not 16 <= v <= 4096 for v in size)):
        raise ValueError('capture_size deve ser [largura, altura] em pixels')
    data['capture_size'] = size
    # Modelo de IA: caminho do .tflite (com o .json do contrato ao lado); sem a chave, o modelo antigo.
    model = data.get('model')
    if model is not None and (not isinstance(model, str) or not model.strip().endswith('.tflite')):
        raise ValueError('model deve indicar um arquivo .tflite')
    data['model'] = (path.parent / model).resolve() if model else None
    data['originals_dir'] =(path.parent / data.get('originals_dir', '../runtime/originais')).resolve()
    data['calibration'] = validate_calibration(data.get('calibration', DEFAULT))
    data['input_dir'] = (path.parent / data.get('input_dir', '../ia/input')).resolve()
    data['analysis_database'] = (path.parent / data.get('analysis_database', '../runtime/analyses.sqlite3')).resolve()
    from firebase_support import identifier
    data['firebase_project_id'] = data.get('firebase_project_id', 'iarah-c569a')
    identifier(data['device_id'])
    return data
