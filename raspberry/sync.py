"""Fila persistente: somente confirmação explícita marca o registro enviado."""
import base64
import json
import logging
import time
from urllib.request import Request, urlopen
from urllib.error import URLError


def synchronize(config, store, budget_seconds=None, stop=None):
    endpoint = config.get("api_url")
    if not endpoint:
        return 0
    sent = 0
    deadline = None if budget_seconds is None else time.monotonic() + budget_seconds
    for reading in store.pending():
        if stop is not None and stop.is_set():
            break
        remaining = 10 if deadline is None else deadline - time.monotonic()
        if remaining <= 0:
            break
        try:
            payload = dict(reading)
            path = (config["runtime_dir"] / payload.pop("image_path")).resolve()
            if not path.is_relative_to(config["runtime_dir"].resolve()):
                raise ValueError("Imagem fora da pasta runtime")
            payload["image_base64"] = base64.b64encode(path.read_bytes()).decode("ascii")
            headers = {"Content-Type": "application/json"}
            token_path = config.get('token_path')
            if token_path is None:
                from pathlib import Path
                token_path = Path(__file__).resolve().parents[1] / 'backend/runtime/control-token.txt'
            if payload['source'] == 'ia':
                headers['Authorization'] = 'Bearer ' + token_path.read_text().strip()
            request = Request(endpoint.rstrip("/") + "/readings", data=json.dumps(payload).encode(), headers=headers, method="POST")
            with urlopen(request, timeout=min(10, remaining)) as response:
                ack = json.loads(response.read(4096))
            if not isinstance(ack, dict) or ack.get("accepted") is not True or ack.get("id") != payload["id"] or ack.get("device_id") != payload["device_id"]:
                raise ValueError("Confirmação inválida")
            store.mark_sent(payload["id"])
            sent += 1
        except (OSError, URLError, ValueError):
            logging.warning("Envio não confirmado; registro %s permanece pendente", reading["id"])
            break
    return sent
