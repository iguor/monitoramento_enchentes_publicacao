import base64
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from unittest.mock import patch
import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT/'backend'))
sys.path.insert(0, str(ROOT/'raspberry'))
from ia.calibration import DEFAULT, validate
from ia.inference import estimate, resize_input, png
from server import create_server
from main import collect
from storage import Storage
from sync import synchronize
from configuration import load_config


def output():
    probs = np.zeros((256, 256, 4), dtype=np.float32)
    probs[:128, :, 0] = 1
    probs[128:, :, 3] = 1
    _, details = estimate(probs, dict(DEFAULT, enabled=True, pixels_per_cm=2, reference_y=228))
    details.update(model_sha256='a'*64, inference_ms=12.5)
    picture = base64.b64encode(png(Image.new('RGB', (256, 256), 'blue'))).decode()
    return dict(analysis=details, image_base64=picture, mask_base64=picture,overlay_base64=picture)


class PipelineTests(unittest.TestCase):
    def test_geometry_and_invalid_surfaces(self):
        result = output()
        self.assertEqual(result['analysis']['nivel_cm'], 50)
        probs = np.zeros((256, 256, 4), dtype=np.float32)
        probs[:, :, 0] = 1
        self.assertFalse(estimate(probs, dict(DEFAULT, enabled=True))[1]['valid'])
        probs[:, :, 0] = 0
        probs[:, :, 3] = 1
        self.assertFalse(estimate(probs, dict(DEFAULT, enabled=True))[1]['valid'])
        probs[:128, :, 3] = 0
        probs[:128, :, 0] = 1
        self.assertFalse(estimate(probs, DEFAULT)[1]['valid'])
        probs[:] = np.nan
        with self.assertRaises(ValueError):
            estimate(probs, DEFAULT)
        with self.assertRaises(ValueError):
            validate(dict(DEFAULT, roi=[100, 0, 90, 256]))
        with self.assertRaises(ValueError):
            validate(dict(DEFAULT, pixels_per_cm=0))

    def test_resize_and_normalization(self):
        image = Image.new('RGB', (500, 100), (255, 0, 128))
        tensor = resize_input(image)
        self.assertEqual(tensor.shape, (1, 256, 256, 3))
        np.testing.assert_allclose(tensor[0, 0, 0], [1, 0, 128/255], rtol=1e-6)

    def test_authenticated_queue_mask_and_duplicate(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            settings = dict(device_id='pi-001', scenario='subida', source_mode='images', interval_seconds=120,
                            critical_level_cm=40, hysteresis_cm=10, runtime_dir='runtime',
                            calibration=dict(DEFAULT, enabled=True))
            config_path = root/'config.json'
            config_path.write_text(json.dumps(settings))
            server = create_server(root/'api/received.sqlite3', 0, config_path)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            config = load_config(config_path)
            config['analysis_database']=root/'analyses.sqlite3'
            config['runtime_dir'].mkdir()
            config.update(api_url=f'http://127.0.0.1:{server.server_port}', token_path=root/'api/control-token.txt')
            store = Storage(root/'local.sqlite3')
            try:
                with patch('vision_source.analyze_capture', return_value=output()):
                    reading, alert = collect(config, store)
                self.assertTrue(alert)
                self.assertEqual(store.summary()['envios_pendentes'], 1)
                # Sem chave correta, a fila não pode ser apagada.
                token = config['token_path']
                config['token_path'] = root/'missing-token'
                self.assertEqual(synchronize(config, store), 0)
                wrong_token = root/'wrong-token'
                wrong_token.write_text('invalid')
                config['token_path'] = wrong_token
                self.assertEqual(synchronize(config, store), 0)
                self.assertEqual(store.summary()['envios_pendentes'], 1)
                config['token_path'] = token
                self.assertEqual(synchronize(config, store), 1)
                with urlopen(config['api_url']+'/readings?device_id=pi-001') as response:
                    saved = json.load(response)['readings'][0]
                self.assertEqual(saved['analysis']['nivel_cm'], 50)
                self.assertNotIn('mask_base64', saved)
                with urlopen(config['api_url']+'/mask?device_id=pi-001&id='+reading['id']) as response:
                    self.assertEqual(response.read(), base64.b64decode(output()['mask_base64']))
                with store.db:
                    store.db.execute("UPDATE readings SET sync_status='pending'")
                self.assertEqual(synchronize(config, store), 1)
                with urlopen(config['api_url']+'/health') as response:
                    self.assertEqual(json.load(response)['received'], 1)
                invalid = output()
                invalid['analysis']['valid'] = False
                invalid['analysis']['reason'] = 'Sem superfície'
                with patch('vision_source.analyze_capture', return_value=invalid):
                    uncalibrated,alert=collect(config, store)
                    self.assertIsNone(uncalibrated)
                    self.assertFalse(alert)
                self.assertEqual(store.summary()['medicoes'], 1)
                import analysis_store
                self.assertEqual(analysis_store.summary('iarah-c569a','pi-001',root/'analyses.sqlite3')['analises'],2)
            finally:
                store.close()
                server.shutdown()
                thread.join()
                server.server_close()
