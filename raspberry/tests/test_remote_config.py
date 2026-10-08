import json
import sys
from pathlib import Path
import tempfile
import threading
import unittest
from urllib.request import Request, urlopen
from urllib.error import HTTPError
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"backend"))
from server import create_server
from main import reload_controls
from configuration import load_config

class RemoteConfigTests(unittest.TestCase):
    def test_auth_validation_conflict_and_reload(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            path=root/"config.json"
            initial=dict(device_id="pi-001",interval_seconds=120,critical_level_cm=270,hysteresis_cm=10,scenario="subida",runtime_dir="runtime",api_url="")
            path.write_text(json.dumps(initial))
            config=load_config(path)
            server=create_server(root/"received.sqlite3",0,path)
            thread=threading.Thread(target=server.serve_forever,daemon=True); thread.start()
            url=f"http://127.0.0.1:{server.server_port}"
            try:
                with urlopen(url+"/configuration?device_id=pi-001") as response: current=json.load(response)
                change=dict(device_id="pi-001",revision=current["revision"],interval_seconds=5,critical_level_cm=300)
                def put(value,secret=""):
                    return urlopen(Request(url+"/configuration",method="PUT",data=json.dumps(value).encode(),headers={"Authorization":"Bearer "+secret}))
                with self.assertRaises(HTTPError) as error: put(change)
                self.assertEqual(error.exception.code,403)
                secret=(root/"control-token.txt").read_text()
                with self.assertRaises(HTTPError) as error: put(dict(change,critical_level_cm=5),secret)
                self.assertEqual(error.exception.code,400)
                self.assertEqual(json.loads(path.read_text()),initial)
                with put(change,secret) as response: saved=json.load(response)
                self.assertEqual(saved["critical_level_cm"],300)
                reload_controls(config,path)
                self.assertEqual(config["interval_seconds"],5)
                self.assertEqual(config["critical_level_cm"],300)
                self.assertEqual(json.loads(path.read_text())["scenario"],"subida")
                with self.assertRaises(HTTPError) as error: put(change,secret)
                self.assertEqual(error.exception.code,409)
            finally:
                server.shutdown(); thread.join(); server.server_close()
