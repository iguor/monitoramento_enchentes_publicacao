import json
import sys
from pathlib import Path
from datetime import datetime, timezone, timedelta
import tempfile
import threading
import unittest
from urllib.request import Request, urlopen
from urllib.error import HTTPError
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"backend"))
from server import create_server, connection
from heartbeat import temperature

class HeartbeatTests(unittest.TestCase):
    def test_temperature_optional(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"temp"
            self.assertIsNone(temperature(p))
            p.write_text("45000")
            self.assertEqual(temperature(p),45)
            p.write_text("nan")
            self.assertIsNone(temperature(p))

    def test_auth_persistence_and_stale(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); config=root/"config.json"
            config.write_text(json.dumps(dict(device_id="pi-001",interval_seconds=20,critical_level_cm=270,hysteresis_cm=10)))
            server=create_server(root/"db.sqlite3",0,config)
            thread=threading.Thread(target=server.serve_forever,daemon=True); thread.start()
            url=f"http://127.0.0.1:{server.server_port}"
            def get():
                with urlopen(url+"/heartbeat?device_id=pi-001") as response: return json.load(response)
            try:
                self.assertIsNone(get()["heartbeat"])
                payload=dict(device_id="pi-001",interval_seconds=20,critical_level_cm=270,hysteresis_cm=10,pending=4,cpu_c=45,sampled_at=datetime.now(timezone.utc).isoformat())
                request=Request(url+"/heartbeat",data=json.dumps(payload).encode())
                with self.assertRaises(HTTPError): urlopen(request)
                request.add_header("Authorization","Bearer "+(root/"control-token.txt").read_text())
                with urlopen(request) as response: self.assertEqual(response.status,200)
                self.assertTrue(get()["active"])
                self.assertEqual(get()["heartbeat"]["pending"],4)
                with connection(root/"db.sqlite3") as db:
                    db.execute("UPDATE heartbeats SET received_at=?",((datetime.now(timezone.utc)-timedelta(seconds=40)).isoformat(),))
                self.assertFalse(get()["active"])
            finally:
                server.shutdown(); thread.join(); server.server_close()
