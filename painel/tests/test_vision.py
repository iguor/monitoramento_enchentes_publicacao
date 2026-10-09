import base64
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
from streamlit.testing.v1 import AppTest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from services import vision
from services.api_client import ApiClient
from ia.calibration import DEFAULT
sys.path.insert(0, str(ROOT/'backend'))
from server import create_server


class VisionTests(unittest.TestCase):
    def result(self):
        from PIL import Image
        from io import BytesIO
        buffer = BytesIO()
        Image.new('RGB', (256, 256), 'blue').save(buffer, format='PNG')
        image = base64.b64encode(buffer.getvalue()).decode()
        return dict(id='test', timestamp=datetime.now(timezone.utc).isoformat(),
                    image_base64=image, mask_base64=image, overlay_base64=image,
                    analysis=dict(valid=True, reason='', nivel_cm=50., inference_ms=10.,
                                  water_fraction=.5, waterline_px=128., surface_coverage=1., model_sha256='a'*64,
                                  calibration=dict(DEFAULT, enabled=True, pixels_per_cm=2, reference_y=228)))

    def test_register_and_display_through_real_api(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config = root/'config.json'
            config.write_text(json.dumps(dict(device_id='pi-001', interval_seconds=120, critical_level_cm=40,
                                             hysteresis_cm=10, scenario='normal', runtime_dir='runtime')))
            server = create_server(root/'received.sqlite3', 0, config)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                with patch.object(vision, 'ROOT', root), patch.dict(os.environ, {
                    'MONITORAMENTO_API_URL': f'http://127.0.0.1:{server.server_port}', 'MONITORAMENTO_FONTE': 'api',
                    'MONITORAMENTO_DEVICE_ID': 'pi-001', 'MONITORAMENTO_API_TOKEN_FILE': str(root/'control-token.txt')}):
                    app = AppTest.from_file(str(ROOT/'app.py'), default_timeout=30).run()
                    app.text_input[0].set_value('adm@demo.com')
                    app.text_input[1].set_value('Adm@12345')
                    app.button[0].click().run()
                    app.sidebar.radio[0].set_value('Análise IA').run()
                    app.session_state['ia_result'] = self.result()
                    app.run()
                    next(b for b in app.button if b.label == 'Registrar medição no histórico').click().run()
                    self.assertFalse(app.exception)
                    self.assertTrue(any('Medição registrada' in s.value for s in app.success))
                    app.sidebar.radio[0].set_value('Dashboard').run()
                    self.assertFalse(app.exception)
                    self.assertEqual(app.metric[0].value, '50.0 cm')
                    app.sidebar.radio[0].set_value('Home').run()
                    self.assertFalse(app.exception)
                    self.assertTrue(any(m.label == 'Tempo de inferência' for m in app.metric))
            finally:
                server.shutdown()
                thread.join()
                server.server_close()

    def test_offline_queue_persists_and_prevents_duplicate(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(vision, 'ROOT', Path(tmp)), patch.object(vision, 'synchronize', return_value=0):
            client = ApiClient('http://127.0.0.1:8010', 'test-device')
            settings = dict(critical_level_cm=40, hysteresis_cm=10)
            first = vision.queue_result(self.result(), client, settings)
            second = vision.queue_result(self.result(), client, settings)
            self.assertEqual(first['medicoes'], 1)
            self.assertEqual(second['medicoes'], 1)
            self.assertEqual(second['envios_pendentes'], 1)
            with self.assertRaises(ValueError):
                vision.flush(ApiClient('http://127.0.0.1:9999', 'test-device'))

    def test_analysis_ui_and_invalid_result(self):
        with patch.dict(os.environ, {'MONITORAMENTO_API_URL': ''}):
            app = AppTest.from_file(str(ROOT/'app.py'), default_timeout=30).run()
            app.text_input[0].set_value('adm@demo.com')
            app.text_input[1].set_value('Adm@12345')
            app.button[0].click().run()
            app.sidebar.radio[0].set_value('Análise IA').run()
            app.session_state['ia_result'] = self.result()
            app.run()
            self.assertFalse(app.exception)
            self.assertTrue(any(m.value == '50.0 cm' for m in app.metric))
            invalid = self.result()
            invalid['analysis'].update(valid=False, reason='Calibração ausente')
            app.session_state['ia_result'] = invalid
            app.run()
            self.assertFalse(app.exception)
            self.assertTrue(any('Calibração ausente' in w.value for w in app.warning))
            self.assertFalse(any(m.label == 'Nível estimado' for m in app.metric))
