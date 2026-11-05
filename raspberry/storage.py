"""Medições, alertas e estado persistente da fila de envio."""
import sqlite3
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from regras_alerta import avaliar


class Storage:
    def __init__(self, path):
        self.db = sqlite3.connect(path, timeout=10)
        self.db.execute("PRAGMA foreign_keys=ON")
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS readings (
                id TEXT PRIMARY KEY, device_id TEXT NOT NULL, timestamp TEXT NOT NULL,
                nivel_cm REAL NOT NULL, image_path TEXT NOT NULL,
                source TEXT NOT NULL, scenario TEXT NOT NULL,
                critical_level_cm REAL NOT NULL,
                sync_status TEXT NOT NULL DEFAULT 'pending'
            );
            CREATE TABLE IF NOT EXISTS alerts (
                id INTEGER PRIMARY KEY, reading_id TEXT NOT NULL UNIQUE
                REFERENCES readings(id), critical_level_cm REAL NOT NULL
            );
            CREATE TABLE IF NOT EXISTS state (
                device_id TEXT PRIMARY KEY, cycle INTEGER NOT NULL,
                alert_active INTEGER NOT NULL
            );
        """)

        columns = {row[1] for row in self.db.execute('PRAGMA table_info(readings)')}
        if 'extra_json' not in columns:
            with self.db:
                self.db.execute("ALTER TABLE readings ADD COLUMN extra_json TEXT NOT NULL DEFAULT '{}'")

    def state(self, device):
        return self.db.execute("SELECT cycle, alert_active FROM state WHERE device_id=?", (device,)).fetchone() or (0, 0)

    def save(self, reading, hysteresis):
        cycle, active = self.state(reading["device_id"])
        # Mesma regra da API na nuvem (regras_alerta.py, na raiz do repositório).
        triggered, active = avaliar(reading["nivel_cm"], reading["critical_level_cm"], hysteresis, active)
        limit = reading["critical_level_cm"]
        with self.db:
            self.db.execute("""INSERT INTO readings
                (id,device_id,timestamp,nivel_cm,image_path,source,scenario,critical_level_cm)
                VALUES (:id,:device_id,:timestamp,:nivel_cm,:image_path,:source,:scenario,:critical_level_cm)
            """, reading)
            self.db.execute('UPDATE readings SET extra_json=? WHERE id=?',
                            (json.dumps(reading.get('extra', {}), allow_nan=False), reading['id']))
            if triggered:
                self.db.execute("INSERT INTO alerts (reading_id,critical_level_cm) VALUES (?,?)", (reading["id"], limit))
            self.db.execute("INSERT INTO state VALUES (?,?,?) ON CONFLICT(device_id) DO UPDATE SET cycle=excluded.cycle, alert_active=excluded.alert_active", (reading["device_id"], cycle + 1, active))
        return bool(triggered)

    def summary(self):
        return {"medicoes": self.db.execute("SELECT COUNT(*) FROM readings").fetchone()[0],
                "alertas": self.db.execute("SELECT COUNT(*) FROM alerts").fetchone()[0],
                "envios_pendentes": self.db.execute("SELECT COUNT(*) FROM readings WHERE sync_status='pending'").fetchone()[0]}

    def close(self):
        self.db.close()

    def pending(self):
        cursor = self.db.execute("""SELECT r.id, r.device_id, r.timestamp,
            r.nivel_cm, r.image_path, r.source, r.scenario, r.critical_level_cm, r.extra_json,
            EXISTS(SELECT 1 FROM alerts a WHERE a.reading_id=r.id) AS alert_triggered
            FROM readings r WHERE sync_status='pending' ORDER BY r.rowid LIMIT 50""")
        rows = [dict(zip([c[0] for c in cursor.description], row)) for row in cursor.fetchall()]
        for row in rows:
            row["alert_triggered"] = bool(row["alert_triggered"])
            row.update(json.loads(row.pop("extra_json")))
        return rows

    def mark_sent(self, identifier):
        with self.db:
            self.db.execute("UPDATE readings SET sync_status='sent' WHERE id=?", (identifier,))
