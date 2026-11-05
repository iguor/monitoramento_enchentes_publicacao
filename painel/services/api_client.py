"""Leitura da API local via túnel SSH; sem substituição silenciosa por mock."""
import json
import os
from urllib.parse import urlencode, urlsplit
from urllib.request import urlopen, Request
from urllib.error import HTTPError
from pathlib import Path


class ApiClient:
    def __init__(self, endpoint, device):
        parsed = urlsplit(endpoint)
        if parsed.scheme != "http" or parsed.hostname not in ("localhost", "127.0.0.1") or parsed.path not in ("", "/") or parsed.query or parsed.fragment or parsed.username:
            raise ValueError("Configure uma API local HTTP, usando túnel SSH para a Raspberry.")
        self.endpoint, self.device = endpoint.rstrip("/"), device

    def readings(self, since_ms=None, until_ms=None):  # aceitos por compatibilidade; a API local já limita e o painel recorta o período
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

    def mask(self, identifier):
        with urlopen(self.endpoint + '/mask?' + urlencode({'device_id': self.device, 'id': identifier}), timeout=10) as response:
            return response.read(200_001)

    def analyses(self, since_ms=None, until_ms=None):
        try:
            with urlopen(self.endpoint+'/analyses?'+urlencode({'device_id':self.device}),timeout=10) as response:
                return json.load(response)['analyses']
        except HTTPError as exc:
            if exc.code == 404:
                return []  # API anterior à segmentação sem calibração.
            raise ConnectionError('Análises indisponíveis') from exc
        except (OSError,KeyError,ValueError) as exc:
            raise ConnectionError('Análises indisponíveis') from exc

    def analysis_image(self,name,kind='image_base64'):
        with urlopen(self.endpoint+'/analysis-image?'+urlencode({'device_id':self.device,'id':name,'kind':kind}),timeout=10) as response:
            return response.read(1_000_001)

    def configuration(self):
        return self._configuration_request(Request(self.endpoint + "/configuration?" + urlencode({"device_id": self.device})))

    def heartbeat(self):
        return self._configuration_request(Request(self.endpoint + "/heartbeat?" + urlencode({"device_id": self.device})))

    def save_configuration(self, revision, interval, limit, calibration=None):
        token_path = Path(os.environ.get("MONITORAMENTO_API_TOKEN_FILE", str(Path(__file__).resolve().parents[2] / "runtime/api-token.txt")))
        try:
            token = token_path.read_text().strip()
        except OSError as exc:
            raise ValueError("Instale a chave de controle conforme docs/CONFIGURACAO_REMOTA.md.") from exc
        payload = dict(device_id=self.device, revision=revision, interval_seconds=interval, critical_level_cm=limit)
        if calibration is not None:
            payload["calibration"] = calibration
        request = Request(self.endpoint + "/configuration", method="PUT", data=json.dumps(payload).encode(), headers={"Content-Type":"application/json", "Authorization":"Bearer " + token})
        return self._configuration_request(request)

    def _configuration_request(self, request):
        try:
            with urlopen(request, timeout=10) as response:
                return json.load(response)
        except HTTPError as exc:
            messages = {403:"Chave de controle inválida ou ausente.", 409:"A configuração mudou. Clique em Recarregar configuração antes de salvar.", 404:"Dispositivo ou configuração remota não encontrado. Atualize a API."}
            raise ValueError(messages.get(exc.code, "Não foi possível ler ou salvar. Verifique os valores, a histerese e a API.")) from exc
        except (OSError, ValueError) as exc:
            raise ConnectionError("API indisponível") from exc
