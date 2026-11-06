"""Serviço em memória; pontos FIREBASE indicam integração futura, não ativa."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from hashlib import pbkdf2_hmac
from hmac import compare_digest
from math import sin, isfinite
import re
import secrets
from uuid import uuid4
import pandas as pd


def utcnow():
    return datetime.now(timezone.utc)


def password_hash(password, salt):
    return pbkdf2_hmac("sha256", password.encode(), salt, 120_000)


class MockBackend:
    def __init__(self, generate_data=True):
        self._users, self._sessions = {}, {}
        self._access = []
        self._settings = dict(pixels_per_meter=100.0, critical_level_cm=270.0)
        self._create("Administrador", "adm@demo.com", "Adm@12345", "ADM")
        self._create("Visitante", "visitante@demo.com", "Visita@12345", "Visitante")
        self._measurements = self._generate_history(utcnow().replace(second=0, microsecond=0)) if generate_data else pd.DataFrame(columns=["timestamp", "nivel_cm"])
        self._alerts = self._crossings(self._measurements, 270.0)

    def _create(self, name, email, password, role):
        uid, salt = uuid4().hex, secrets.token_bytes(16)
        self._users[uid] = dict(uid=uid, name=name, email=email, role=role,
                               salt=salt, password_hash=password_hash(password, salt))
        return uid

    @staticmethod
    def _public(user):
        return {k:user[k] for k in ("uid", "name", "email", "role")}

    def _log(self, email, event):
        self._access.append(dict(timestamp=utcnow(), email=email, evento=event))

    def authenticate(self, email, password):
        # FIREBASE: login por pyrebase/REST; verificar ID token com firebase-admin.
        # firebase-admin não faz login por senha. Perfil deve vir de claims verificadas.
        email = email.strip().lower()
        user = next((u for u in self._users.values() if u["email"] == email), None)
        if not user or not compare_digest(password_hash(password, user["salt"]), user["password_hash"]):
            self._log(email, "Login recusado")
            return None
        token = secrets.token_urlsafe(32)
        self._sessions[token] = user["uid"]
        self._log(email, "Login permitido")
        return dict(token=token, user=self._public(user))

    def current_user(self, token):
        uid = self._sessions.get(token)
        if uid not in self._users:
            raise PermissionError("Acesso não permitido")
        return self._public(self._users[uid])

    def _admin(self, token):
        user = self.current_user(token)
        if user["role"] != "ADM":
            raise PermissionError("Acesso não permitido")
        return user

    def logout(self, token):
        uid = self._sessions.pop(token, None)
        if uid in self._users:
            self._log(self._users[uid]["email"], "Logout")

    @staticmethod
    def _generate_history(end):
        times = pd.date_range(end=end, periods=5041, freq="2min")
        return pd.DataFrame(dict(timestamp=times, nivel_cm=[round(220+44*sin(t.timestamp()/11000)+12*sin(t.timestamp()/2300),1) for t in times]))

    @staticmethod
    def _crossings(frame, limit):
        crossed = (frame.nivel_cm >= limit) & (frame.nivel_cm.shift(1) < limit)
        result = frame.loc[crossed].copy()
        result["limiar_cm"], result["canal"], result["status"] = limit, "E-mail / Push", "Evento registrado"
        return result

    def refresh(self, token):
        self.current_user(token)
        # FIREBASE: consultar medições novas por timestamp, com índice e paginação.
        last = self._measurements.iloc[-1].timestamp.to_pydatetime()
        steps = int((utcnow()-last).total_seconds()//120)
        if steps <= 0:
            return 0
        updated = self._generate_history(last+timedelta(minutes=2*steps))
        events = self._crossings(updated, self._settings["critical_level_cm"])
        self._alerts = pd.concat([self._alerts, events.loc[events.timestamp > last]], ignore_index=True)
        self._measurements = updated
        return steps

    def measurements(self, token, hours=24):
        self.current_user(token)
        if hours not in (6,24,72,168):
            raise ValueError("Intervalo inválido")
        end = utcnow()
        frame = self._measurements
        return frame.loc[(frame.timestamp >= end-timedelta(hours=hours)) & (frame.timestamp <= end)].copy()

    def recent_images(self, token):
        self.current_user(token)
        # FIREBASE: metadados no RTDB; bytes reais no Storage.
        return [dict(id=row.timestamp.strftime("img_%Y%m%d_%H%M"), timestamp=row.timestamp,
                     level_cm=row.nivel_cm, asset_index=i, description="Canal experimental")
                for i,row in enumerate(self._measurements.tail(4).iloc[::-1].itertuples())]

    def settings(self, token):
        self.current_user(token)
        return deepcopy(self._settings)

    def save_settings(self, token, pixels_per_meter, critical_level_cm):
        actor = self._admin(token)
        if not all(isfinite(float(v)) and float(v)>0 for v in (pixels_per_meter,critical_level_cm)):
            raise ValueError("Informe valores positivos e finitos.")
        # FIREBASE: validar permissão antes de gravar; Admin SDK pode ignorar Rules.
        self._settings = dict(pixels_per_meter=float(pixels_per_meter),critical_level_cm=float(critical_level_cm))
        self._log(actor["email"], "Calibração atualizada")

    def device(self, token):
        self.current_user(token)
        # FIREBASE: telemetria do dispositivo; calcular Online pelo heartbeat.
        return dict(id="pi-001", model="Raspberry Pi 4 • 4 GB",camera="Online",cpu_c=45.0,
                    response_ms=545,database="Online",firmware="1.0",
                    last_seen=self._measurements.iloc[-1].timestamp,processing_ms=30,
                    processed=len(self._measurements),errors=40,synced=100,retention_days=10,queue=25,local=20)

    def logs(self, token, kind, start_ms=None, end_ms=None):
        self.current_user(token)
        if kind == "acessos":
            frame = pd.DataFrame(self._access,columns=["timestamp","email","evento"]).iloc[::-1].copy()
            if start_ms is not None and not frame.empty:
                moments = pd.to_datetime(frame.timestamp, utc=True, format="mixed")
                end = pd.Timestamp.now(tz="UTC") if end_ms is None else pd.Timestamp(end_ms, unit="ms", tz="UTC")
                frame = frame[(moments >= pd.Timestamp(start_ms, unit="ms", tz="UTC")) & (moments <= end)]
            return frame
        if kind == "alertas":
            return self._alerts.tail(20).iloc[::-1].copy()
        if kind == "processamento":
            frame = self._measurements.tail(30).iloc[::-1].copy()
            frame["imagem"] = frame.timestamp.dt.strftime("img_%Y%m%d_%H%M")
            frame["tempo_ms"] = [28+i%7 for i in range(len(frame))]
            frame["status"] = ["Pendente de sincronização"]+["Sincronizada"]*(len(frame)-1)
            return frame
        raise ValueError("Tipo de log desconhecido")

    def list_users(self, token):
        self._admin(token)
        return [self._public(u) for u in self._users.values()]

    def add_user(self, token, name, email, password, role):
        actor = self._admin(token)
        name,email = name.strip(),email.strip().lower()
        if not name or not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+",email):
            raise ValueError("Informe nome e e-mail válidos.")
        if len(password)<8:
            raise ValueError("A senha deve ter pelo menos 8 caracteres.")
        if role not in ("ADM","Visitante"):
            raise ValueError("Perfil inválido.")
        if any(u["email"]==email for u in self._users.values()):
            raise ValueError("Este e-mail já está cadastrado.")
        # FIREBASE: auth.create_user; claims somente após verificar ADM.
        uid = self._create(name,email,password,role)
        self._log(actor["email"],f"Usuário criado: {email} ({role})")
        return uid

    def delete_user(self, token, uid):
        actor = self._admin(token)
        user = self._users.get(uid)
        if user is None:
            raise ValueError("Usuário não encontrado.")
        if uid == actor["uid"] or user["role"]=="ADM":
            raise ValueError("Administradores e a própria conta não podem ser removidos.")
        # FIREBASE: auth.delete_user e remoção do perfil; tratar falhas parciais.
        del self._users[uid]
        self._sessions = {t:u for t,u in self._sessions.items() if u!=uid}
        self._log(actor["email"],f"Usuário removido: {user['email']}")
