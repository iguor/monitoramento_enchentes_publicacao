"""Alterações limitadas e atômicas na configuração do coletor local."""
import hashlib
import json
import math
import os
from pathlib import Path
import secrets
import tempfile
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ia.calibration import DEFAULT, validate as validate_calibration


class ConflictError(ValueError):
    pass


class ConfigStore:
    def __init__(self, path, token_path):
        self.path = Path(path)
        token_path = Path(token_path)
        token_path.parent.mkdir(parents=True, exist_ok=True)
        if not token_path.exists():
            fd = os.open(token_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w") as stream:
                stream.write(secrets.token_urlsafe(32))
        self.token = token_path.read_text().strip()
        if len(self.token) < 32:
            raise ValueError("Chave de controle inválida")

    def read(self):
        raw = self.path.read_bytes()
        data = json.loads(raw)
        return data, hashlib.sha256(raw).hexdigest()

    def public(self):
        data, revision = self.read()
        return {**{k: data[k] for k in ("device_id", "interval_seconds", "critical_level_cm", "hysteresis_cm")}, "revision": revision, "calibration": data.get("calibration", DEFAULT), "source_mode": data.get("source_mode", "synthetic")}

    def update(self, change):
        data, revision = self.read()
        if change.get("device_id") != data["device_id"]:
            raise ValueError("Dispositivo diferente do coletor desta API")
        if change.get("revision") != revision:
            raise ConflictError("Configuração mudou. Recarregue antes de salvar.")
        if set(change) - {"calibration"} != {"device_id", "revision", "interval_seconds", "critical_level_cm"}:
            raise ValueError("Campos inválidos")
        for field, minimum, maximum in (("interval_seconds", 1, 86400), ("critical_level_cm", 0.01, 100000)):
            value = change[field]
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not minimum <= value <= maximum:
                raise ValueError(f"{field} fora dos limites permitidos")
        if change["critical_level_cm"] <= data["hysteresis_cm"]:
            raise ValueError("Limite crítico deve ser maior que a histerese")
        data.update({k:change[k] for k in ("interval_seconds", "critical_level_cm")})
        if "calibration" in change:
            data["calibration"] = validate_calibration(change["calibration"])
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.path.parent, delete=False) as stream:
                temporary = Path(stream.name)
                json.dump(data, stream, indent=2, ensure_ascii=False, allow_nan=False)
                stream.write("\n")
                stream.flush()
                os.fsync(stream.fileno())
            # Detecta edição externa durante a preparação; o servidor HTTP é serial.
            if self.read()[1] != revision:
                raise ConflictError("Configuração mudou. Recarregue antes de salvar.")
            temporary.replace(self.path)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
        return self.public()
