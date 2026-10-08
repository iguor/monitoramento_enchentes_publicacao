"""Leitura da API local via túnel SSH; sem substituição silenciosa por mock."""
import json
from urllib.parse import urlencode, urlsplit
from urllib.request import urlopen


class ApiClient:
    def __init__(self, endpoint, device):
        parsed = urlsplit(endpoint)
        if parsed.scheme != "http" or parsed.hostname not in ("localhost", "127.0.0.1") or parsed.path not in ("", "/") or parsed.query or parsed.fragment or parsed.username:
            raise ValueError("Configure uma API local HTTP, usando túnel SSH para a Raspberry.")
        self.endpoint, self.device = endpoint.rstrip("/"), device

    def readings(self):
        try:
            with urlopen(self.endpoint + "/readings?" + urlencode({"device_id": self.device}), timeout=10) as response:
                data = json.load(response)
            if not isinstance(data, dict) or not isinstance(data.get("readings"), list):
                raise ValueError("Resposta inválida")
            return data
        except (OSError, ValueError) as exc:
            raise ConnectionError("API indisponível ou resposta inválida") from exc

    def image(self, identifier):
        with urlopen(self.endpoint + "/image?" + urlencode({"device_id": self.device, "id": identifier}), timeout=10) as response:
            return response.read(1_000_001)
