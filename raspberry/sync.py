"""Fila persistente: somente confirmação explícita marca o registro enviado."""
import base64
import json
import logging
from urllib.request import Request, urlopen
from urllib.error import URLError


def synchronize(config, store):
    endpoint = config.get("api_url")
    if not endpoint:
        return 0
    sent = 0
    for reading in store.pending():
        try:
            payload = dict(reading)
            path = (config["runtime_dir"] / payload.pop("image_path")).resolve()
            if not path.is_relative_to(config["runtime_dir"].resolve()):
                raise ValueError("Imagem fora da pasta runtime")
            payload["image_base64"] = base64.b64encode(path.read_bytes()).decode("ascii")
            request = Request(endpoint.rstrip("/") + "/readings", data=json.dumps(payload).encode(), headers={"Content-Type": "application/json"}, method="POST")
            with urlopen(request, timeout=10) as response:
                ack = json.loads(response.read(4096))
            if not isinstance(ack, dict) or ack.get("accepted") is not True or ack.get("id") != payload["id"] or ack.get("device_id") != payload["device_id"]:
                raise ValueError("Confirmação inválida")
            store.mark_sent(payload["id"])
            sent += 1
        except (OSError, URLError, ValueError):
            logging.warning("Envio não confirmado; registro %s permanece pendente", reading["id"])
            break
    return sent
