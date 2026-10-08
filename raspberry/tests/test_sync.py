import sys
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))
from server import create_server, connection
from main import collect
from storage import Storage
from sync import synchronize
from urllib.error import URLError

class SyncTests(unittest.TestCase):
    def test_retry_and_duplicate(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            server = create_server(root / "received.sqlite3", 0)
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()
            store = Storage(root / "local.sqlite3")
            config = dict(device_id="test", scenario="subida", critical_level_cm=270,
                          hysteresis_cm=10, runtime_dir=root,
                          api_url=f"http://127.0.0.1:{server.server_port}")
            try:
                reading, _ = collect(config, store)
                with patch("sync.urlopen", side_effect=URLError("offline")):
                    self.assertEqual(synchronize(config,store),0)
                self.assertEqual(store.summary()["envios_pendentes"],1)
                self.assertEqual(synchronize(config,store),1)
                self.assertEqual(store.summary()["envios_pendentes"],0)
                with store.db:
                    store.db.execute("UPDATE readings SET sync_status='pending'")
                self.assertEqual(synchronize(config,store),1)
                import sqlite3
                with connection(root / "received.sqlite3") as db:
                    self.assertEqual(db.execute("SELECT COUNT(*) FROM received").fetchone()[0],1)
                with store.db:
                    store.db.execute("UPDATE readings SET sync_status='pending',nivel_cm=999")
                self.assertEqual(synchronize(config,store),0)
                self.assertEqual(store.summary()["envios_pendentes"],1)
            finally:
                store.close()
                server.shutdown()
                worker.join()
                server.server_close()
