"""Leitura de um conjunto estático. Nenhuma conexão externa ou escrita de dados."""
from copy import deepcopy
from datetime import timedelta
import json
from pathlib import Path
import secrets
import pandas as pd

DATA_FILE = Path(__file__).resolve().parents[1] / "data" / "static_data.json"


class MockBackend:
    """Mantém o contrato de leitura das páginas com dados fixos do arquivo JSON."""
    def __init__(self):
        self._data = json.loads(DATA_FILE.read_text(encoding="utf-8"))
        self._sessions = set()
        self.reference_time = pd.Timestamp(self._data["reference_time"])

    def open_local_session(self):
        token = secrets.token_urlsafe(32)
        self._sessions.add(token)
        return token

    def current_user(self, token):
        if token not in self._sessions:
            raise PermissionError("Sessão indisponível")
        return dict(uid="local-panel", name="Sessão local", email="Sessão local", role="ADM")

    @staticmethod
    def _frame(rows):
        frame = pd.DataFrame(deepcopy(rows))
        if "timestamp" in frame:
            frame["timestamp"] = pd.to_datetime(frame["timestamp"], utc=True)
        return frame

    def refresh(self, token):
        # Compatibilidade: atualizar a página nunca avança o conjunto de dados.
        self.current_user(token)

    def measurements(self, token, hours=24):
        self.current_user(token)
        if hours not in (6, 24, 72, 168):
            raise ValueError("Intervalo inválido")
        frame = self._frame(self._data["measurements"])
        end = self.reference_time
        return frame.loc[(frame.timestamp >= end-timedelta(hours=hours)) & (frame.timestamp <= end)].copy()

    def recent_images(self, token):
        self.current_user(token)
        images = deepcopy(self._data["images"])
        for item in images:
            item["timestamp"] = pd.Timestamp(item["timestamp"])
        return images

    def settings(self, token):
        self.current_user(token)
        return deepcopy(self._data["settings"])

    def device(self, token):
        self.current_user(token)
        device = deepcopy(self._data["device"])
        device["last_seen"] = pd.Timestamp(device["last_seen"])
        return device

    def logs(self, token, kind):
        self.current_user(token)
        if kind not in self._data["logs"]:
            raise ValueError("Tipo de log desconhecido")
        return self._frame(self._data["logs"][kind])

    def list_users(self, token):
        self.current_user(token)
        return deepcopy(self._data["users"])

    def save_settings(self, token, pixels_per_meter, critical_level_cm):
        self.current_user(token)
        raise ValueError("Dados disponíveis somente para leitura.")

    def add_user(self, token, name, email, password, role):
        self.current_user(token)
        raise ValueError("Dados disponíveis somente para leitura.")

    def delete_user(self, token, uid):
        self.current_user(token)
        raise ValueError("Dados disponíveis somente para leitura.")
