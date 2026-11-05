import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
from datetime import datetime, timezone
import base64
import json
from urllib.request import Request, urlopen
from streamlit.testing.v1 import AppTest
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "raspberry"))
from server import create_server
from source import make_image
from services.api_client import ApiClient

class ConnectedTests(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, {'MONITORAMENTO_FONTE': 'api'})
        env.start()
        self.addCleanup(env.stop)

    def test_received_data_empty_and_unavailable(self):
        with tempfile.TemporaryDirectory() as tmp:
            server = create_server(Path(tmp)/"received.sqlite3", 0)
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()
            endpoint = f"http://127.0.0.1:{server.server_port}"
            try:
                client = ApiClient(endpoint,"pi-001")
                self.assertEqual(client.readings()["readings"], [])
                with patch.dict(os.environ, {"MONITORAMENTO_API_URL":endpoint,"MONITORAMENTO_DEVICE_ID":"pi-001"}):
                    app = AppTest.from_file(str(ROOT/"app.py"),default_timeout=30).run()
                    app.text_input[0].set_value("adm@demo.com")
                    app.text_input[1].set_value("Adm@12345")
                    app.button[0].click().run()
                    self.assertTrue(any("Nenhuma captura neste período" in i.value for i in app.info))
                    picture = make_image(275)
                    payload=dict(id="test001",device_id="pi-001",timestamp=datetime.now(timezone.utc).isoformat(),nivel_cm=275,critical_level_cm=270,source="synthetic",scenario="subida",alert_triggered=True,image_base64=base64.b64encode(picture).decode())
                    with urlopen(Request(endpoint+"/readings",data=json.dumps(payload).encode(),headers={"Content-Type":"application/json"})) as response:
                        self.assertEqual(response.status,200)
                    self.assertEqual(client.image("test001"),picture)
                    for page in app.sidebar.radio[0].options:
                        app.sidebar.radio[0].set_value(page).run()
                        self.assertFalse(app.exception,page)
                        if page == "Dashboard":
                            self.assertFalse(app.metric)
                            self.assertTrue(any('Nenhuma captura neste período' in i.value for i in app.info))
                    with patch("services.api_client.urlopen",side_effect=OSError("offline")):
                        app.sidebar.radio[0].set_value("Home").run()
                        self.assertTrue(app.error)
                        self.assertFalse(app.metric)
                        self.assertFalse(app.exception)
            finally:
                server.shutdown()
                worker.join()
                server.server_close()

    def test_configuration_form(self):
        settings=dict(device_id="pi-001",interval_seconds=120,critical_level_cm=270,hysteresis_cm=10,revision="v1")
        with patch("services.api_client.ApiClient.heartbeat",return_value={"heartbeat":None,"active":False}), patch.dict(os.environ,{"MONITORAMENTO_API_URL":"http://127.0.0.1:8001"}), patch("services.api_client.ApiClient.readings",return_value={"readings":[]}), patch("services.api_client.ApiClient.configuration",return_value=settings), patch("services.api_client.ApiClient.save_configuration",return_value=dict(settings,interval_seconds=5,critical_level_cm=300,revision="v2")) as save:
            app=AppTest.from_file(str(ROOT/"app.py"),default_timeout=30).run()
            app.text_input[0].set_value("adm@demo.com")
            app.text_input[1].set_value("Adm@12345")
            app.button[0].click().run()
            app.sidebar.radio[0].set_value("Configuração").run()
            self.assertFalse(app.exception)
            app.number_input[0].set_value(5)
            app.number_input[1].set_value(300)
            next(b for b in app.button if b.label=="Salvar no coletor").click().run()
            self.assertFalse(app.exception)
            self.assertTrue(app.success)
            save.assert_called_once_with("v1",5,300)
