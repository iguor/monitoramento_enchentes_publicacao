import base64
from datetime import datetime,timezone
from pathlib import Path
import tempfile
import threading
import sys
import unittest
from unittest.mock import patch,Mock
from urllib.request import urlopen
import json
import numpy as np
from PIL import Image

ROOT=Path(__file__).resolve().parents[2]
for folder in ('','raspberry','backend','painel'):
    sys.path.insert(0,str(ROOT/folder))
from ia.inference import PALETTE,png
from ia.calibration import DEFAULT
from segmentation_media import layers,previews
from vision_source import analyze_capture
from main import collect
from storage import Storage
from server import create_server
from services.api_client import ApiClient
import analysis_store


def sample():
    labels=np.arange(256,dtype=np.uint8)[None,:]//64
    mask=png(Image.fromarray(PALETTE[np.repeat(labels,256,axis=0)]))
    encoded=base64.b64encode(mask).decode()
    return dict(analysis=dict(valid=False,nivel_cm=None,reason='Calibração ausente',water_fraction=.25,
                              inference_ms=5,model_sha256='a'*64),image_base64=encoded,
                mask_base64=encoded,overlay_base64=encoded)


class PortTests(unittest.TestCase):
    def test_exact_layers_and_lossless_remote_mask(self):
        result=sample()
        decoded=base64.b64decode(previews(result)['mask_base64'])
        masks=layers(decoded)
        self.assertEqual([round(item[2]) for item in masks],[25,25,25,25])
        self.assertEqual([item[0] for item in masks],['Fundo','Vegetação','Margem','Água'])

    def test_uncalibrated_collector_persists_and_api_displays_segmentation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            store=Storage(root/'readings.sqlite3')
            config=dict(device_id='pi-001',firebase_project_id='iarah-c569a',analysis_database=root/'analyses.sqlite3',
                        runtime_dir=root,scenario='normal',source_mode='images',critical_level_cm=270)
            try:
                with patch('vision_source.analyze_capture',return_value=sample()):
                    reading,alert=collect(config,store)
                self.assertIsNone(reading)
                self.assertFalse(alert)
                self.assertEqual(store.summary()['medicoes'],0)
                server=create_server(root/'api.sqlite3',0,analysis_database=root/'analyses.sqlite3')
                worker=threading.Thread(target=server.serve_forever,daemon=True);worker.start()
                try:
                    client=ApiClient(f'http://127.0.0.1:{server.server_port}','pi-001')
                    records=client.analyses()
                    self.assertEqual(len(records),1)
                    self.assertEqual(records[0]['processing_site'],'raspberry')
                    self.assertNotIn('nivel_cm',records[0])
                    self.assertEqual(client.analysis_image(records[0]['id'],'mask_base64'),base64.b64decode(sample()['mask_base64']))
                finally:
                    server.shutdown();worker.join();server.server_close()
            finally:
                store.close()

    def test_auto_selects_camera_only_when_detected(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp);(folder/'teste.png').write_bytes(b'input')
            model=Mock();model.analyze.return_value=sample()
            # Fase 3: câmera escolhida pelo Model; captura vira JPEG gravado em originals_dir.
            config=dict(source_mode='auto',input_dir=folder,calibration=DEFAULT,_segmenter=model,
                        camera_model='046d:0825',capture_size=[1280,720],originals_dir=folder/'originais')
            with patch('vision_source.camera_available',return_value=False):
                analyze_capture(config,0)
            self.assertEqual(config['_acquisition'],'images')
            camera=Mock()
            camera.capture_image.return_value=Image.new('RGB',(1280,720),'gray')
            api=Mock();api.global_camera_info.return_value=[{'Model':'UVC Camera (046d:0825)','Id':'usb','Num':0}];api.return_value=camera
            with patch.dict(sys.modules,{'picamera2':Mock(Picamera2=api)}),patch('vision_source.camera_available',return_value=True),patch('time.sleep'),patch('vision_source.ntp_synchronized',return_value=None):
                analyze_capture(config,1,'abc123')
            self.assertEqual(config['_acquisition'],'camera')
            saved=next((folder/'originais').rglob('abc123.jpg'))
            self.assertEqual(model.analyze.call_args.args[0],saved.read_bytes())
            camera.close.assert_called_once()
