"""Fase 3: webcam USB, original preservado e modo de campo sem imagens de teste.
Picamera2 e timedatectl são simulados para rodar no Windows."""
import base64
from datetime import datetime
import hashlib
from io import BytesIO
import json
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest.mock import patch
import numpy as np
from PIL import Image

import analysis_store
from heartbeat import Heartbeat
from ia.calibration import DEFAULT
from ia.inference import load_image, png, quality
from main import collect
from storage import Storage
import vision_source

REAL_NTP = vision_source.ntp_synchronized
C270 = {'Model': 'UVC Camera (046d:0825)', 'Id': '/base/scb/pcie@7d500000/pci@0,0/usb@0,0-1.1:1.0-046d:0825', 'Num': 1}
OTHER = {'Model': 'imx219', 'Id': '/base/soc/i2c0mux/i2c@1/imx219@10', 'Num': 0}


def fake_picamera(cameras, opened):
    class Picamera2:
        @staticmethod
        def global_camera_info():
            return list(cameras)

        def __init__(self, camera_num=0):
            opened.append(camera_num)

        def create_still_configuration(self, main):
            self.size = main['size']
            return main

        def configure(self, _):
            pass

        def start(self):
            pass

        def capture_image(self, _='main'):
            rng = np.random.default_rng(0)
            pixels = rng.integers(0, 256, (self.size[1], self.size[0], 3), dtype=np.uint8)
            return Image.fromarray(pixels)

        def close(self):
            pass
    return types.SimpleNamespace(Picamera2=Picamera2)


class FakeSegmenter:
    """Mesmo contrato de saída do Segmenter, sem o runtime TFLite."""
    def __init__(self, fail=False):
        self.received = []
        self.fail = fail

    def analyze(self, content, calibration):
        self.received.append(content)
        if self.fail:
            raise ValueError('falha simulada da inferência')
        image = load_image(content)
        small = Image.new('RGB', (8, 8))
        encoded = base64.b64encode(png(small)).decode()
        analysis = dict(valid=False, reason='Calibração não confirmada; apenas segmentação disponível.',
                        nivel_cm=None, water_fraction=0.25, model_sha256='0'*64, inference_ms=12.5,
                        resolution=list(image.size), quality=quality(image))
        return dict(analysis=analysis, image_base64=encoded, mask_base64=encoded, overlay_base64=encoded)


class CameraCaptureTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.inputs = self.root / 'input'
        self.inputs.mkdir()
        Image.new('RGB', (64, 48), 'blue').save(self.inputs / 'teste_rio.png')
        self.segmenter = FakeSegmenter()
        self.config = dict(device_id='pi-teste', scenario='normal', critical_level_cm=270, hysteresis_cm=10,
                           runtime_dir=self.root / 'runtime', interval_seconds=120, source_mode='camera',
                           input_dir=self.inputs, calibration=DEFAULT, camera_model='046d:0825',
                           capture_size=[1280, 720], originals_dir=self.root / 'originais',
                           analysis_database=self.root / 'analyses.sqlite3', firebase_project_id='iarah-c569a',
                           _segmenter=self.segmenter)
        self.store = Storage(self.root / 'medicoes.sqlite3')
        self.addCleanup(self.store.close)
        for target in ('time.sleep', 'ntp_synchronized'):
            patcher = patch.object(vision_source.time, 'sleep') if target == 'time.sleep' else \
                patch.object(vision_source, 'ntp_synchronized', return_value=True)
            patcher.start()
            self.addCleanup(patcher.stop)

    def cameras(self, cameras):
        self.opened = []
        patcher = patch.dict(sys.modules, picamera2=fake_picamera(cameras, self.opened))
        patcher.start()
        self.addCleanup(patcher.stop)

    def records(self):
        return analysis_store.records('iarah-c569a', 'pi-teste', self.config['analysis_database'])

    def test_camera_mode_without_camera_creates_nothing(self):
        self.cameras([OTHER])
        for attempt in (1, 2, 3):
            with self.assertRaisesRegex(RuntimeError, 'câmera não encontrada'):
                collect(self.config, self.store)
            self.assertEqual(self.config['_camera_failures'], attempt)
        self.assertEqual(self.records(), [])
        self.assertEqual(self.segmenter.received, [])  # nenhuma imagem de teste analisada
        self.assertEqual(self.config['_camera_status'], 'offline')
        self.assertIn('câmera não encontrada', self.config['_camera_last_error'])
        self.assertFalse(self.config['originals_dir'].exists())
        self.assertEqual(self.store.summary()['medicoes'], 0)

    def test_failures_reset_and_go_to_heartbeat(self):
        self.cameras([])
        with self.assertRaises(RuntimeError):
            collect(self.config, self.store)
        beat = Heartbeat(self.root / 'token.txt')
        beat.update(self.config, 0)
        self.assertEqual((beat.snapshot['camera_status'], beat.snapshot['camera_failures']), ('offline', 1))
        self.assertIn('câmera não encontrada', beat.snapshot['camera_last_error'])
        self.cameras([C270])
        collect(self.config, self.store)
        beat.update(self.config, 0)
        self.assertEqual((beat.snapshot['camera_failures'], beat.snapshot['camera_last_error']), (0, ''))
        self.assertEqual(beat.snapshot['camera_status'], 'online na última captura')

    def test_total_de_falhas_nao_zera_no_sucesso(self):
        # Item 5: o total acumulado e a última falha ficam depois que a câmera volta.
        self.cameras([])
        for _ in range(2):
            with self.assertRaises(RuntimeError):
                collect(self.config, self.store)
        self.cameras([C270])
        collect(self.config, self.store)
        beat = Heartbeat(self.root / 'token.txt')
        beat.update(self.config, 0)
        self.assertEqual((beat.snapshot['camera_failures'], beat.snapshot['camera_failures_total']), (0, 2))
        self.assertIn('câmera não encontrada', beat.snapshot['camera_ultima_falha_erro'])
        self.assertTrue(beat.snapshot['camera_ultima_falha'].endswith('+00:00'))

    def test_selects_camera_by_model(self):
        self.cameras([OTHER, C270])
        collect(self.config, self.store)
        self.assertEqual(self.opened, [1])
        self.assertEqual(self.records()[0]['source_name'], 'Webcam USB Logitech C270')

    def test_original_saved_with_matching_sha256(self):
        self.cameras([C270])
        collect(self.config, self.store)
        capture = self.records()[0]['capture']
        self.assertRegex(capture['original_path'], r'^originais/\d{4}-\d{2}-\d{2}/[0-9a-f]{32}\.jpg$')
        path = self.config['originals_dir'] / capture['original_path'].split('/', 1)[1]
        content = path.read_bytes()
        self.assertEqual(hashlib.sha256(content).hexdigest(), capture['original_sha256'])
        self.assertEqual(len(content), capture['original_bytes'])
        self.assertEqual(Image.open(BytesIO(content)).format, 'JPEG')
        self.assertEqual(Image.open(BytesIO(content)).size, (1280, 720))
        self.assertEqual(list(path.parent.glob('*.tmp')), [])
        self.assertEqual(self.segmenter.received, [content])  # inferência sobre os bytes gravados
        self.assertEqual(path.stem, self.records()[0]['id'])

    def test_new_metadata_present(self):
        self.cameras([C270])
        collect(self.config, self.store)
        record = self.records()[0]
        capture = record['capture']
        self.assertEqual(capture['camera_model'], C270['Model'])
        self.assertEqual(capture['camera_id'], C270['Id'])
        self.assertTrue(datetime.fromisoformat(capture['captured_at_utc']).utcoffset().total_seconds() == 0)
        self.assertIs(capture['ntp_synchronized'], True)
        self.assertEqual(capture['resolution'], [1280, 720])
        for field in ('capture_ms', 'inference_ms', 'save_ms'):
            self.assertIsInstance(capture[field], float)
        self.assertEqual(record['timestamp'], capture['captured_at_utc'])
        self.assertEqual(record['acquisition'], 'camera')
        self.assertEqual(record['model_sha256'], '0'*64)
        self.assertEqual(set(record['quality']) >= {'brightness_mean', 'saturated_pct', 'laplacian_var',
                                                     'imagem_inadequada', 'motivo'}, True)
        self.assertNotIn('/home/', str(record))

    def test_auto_mode_labels_test_images(self):
        self.cameras([OTHER])
        self.config['source_mode'] = 'auto'
        collect(self.config, self.store)
        record = self.records()[0]
        self.assertEqual(record['source_name'], 'Imagem de teste: teste_rio.png')
        self.assertEqual(record['acquisition'], 'images')
        self.assertNotIn('capture', record)
        self.assertFalse(self.config['originals_dir'].exists())

    def test_analysis_failure_keeps_original(self):
        self.cameras([C270])
        self.config['_segmenter'] = FakeSegmenter(fail=True)
        with self.assertLogs(level='ERROR') as logs, self.assertRaises(ValueError):
            collect(self.config, self.store)
        saved = list(self.config['originals_dir'].rglob('*.jpg'))
        self.assertEqual(len(saved), 1)
        self.assertIn(saved[0].stem, '\n'.join(logs.output))
        self.assertEqual(self.records(), [])

    def test_discards_unstable_first_frame(self):
        # 1º quadro escuro (antes do ajuste automático), depois estável: guarda um quadro estável.
        frames = [Image.new('RGB', (64, 36), (v, v, v)) for v in (110, 135, 136, 136)]
        camera = types.SimpleNamespace(capture_image=lambda _='main': frames.pop(0))
        frame, info = vision_source.stable_frame(camera)
        self.assertEqual(frame.getpixel((0, 0)), (136, 136, 136))
        self.assertEqual((info['frames_discarded'], info['stabilized']), (2, True))
        self.assertEqual(info['frame_brightness'], [110.0, 135.0, 136.0])

    def test_unstable_scene_is_flagged_not_blocked(self):
        values = iter([20, 120] * 5)
        camera = types.SimpleNamespace(capture_image=lambda _='main': Image.new('RGB', (64, 36), (next(values),)*3))
        frame, info = vision_source.stable_frame(camera)
        self.assertIsNotNone(frame)
        self.assertEqual((info['stabilized'], info['frames_discarded']), (False, 9))

    def test_stabilization_in_metadata(self):
        self.cameras([C270])
        collect(self.config, self.store)
        capture = self.records()[0]['capture']
        self.assertIs(capture['stabilized'], True)
        self.assertEqual(capture['frames_discarded'], 2)

    def test_model_failure_keeps_capture_without_fallback(self):
        self.cameras([C270])
        del self.config['_segmenter']
        self.config['model'] = self.root / 'unet_iarah_resnet_final.tflite'
        attempts = []

        def broken(model):
            attempts.append(Path(model).name)
            raise ValueError('SHA-256 de unet_iarah_resnet_final.tflite não confere com o contrato')
        with patch.object(vision_source, 'Segmenter', side_effect=broken):
            for _ in range(2):
                with self.assertRaisesRegex(RuntimeError, 'Modelo indisponível'):
                    collect(self.config, self.store)
        self.assertEqual(attempts, ['unet_iarah_resnet_final.tflite'] * 2)  # nunca troca para o antigo
        self.assertEqual(self.records(), [])
        originals = sorted(self.config['originals_dir'].rglob('*.jpg'))
        markers = sorted(self.config['originals_dir'].rglob('*.sem_analise.json'))
        self.assertEqual(len(originals), 2)
        self.assertEqual([m.name.split('.')[0] for m in markers], [o.stem for o in originals])
        marker = json.loads(markers[0].read_text(encoding='utf-8'))
        self.assertEqual(marker['tipo'], 'modelo_indisponivel')
        self.assertIn('SHA-256', marker['motivo'])
        self.assertEqual(marker['capture']['original_sha256'],
                         hashlib.sha256(originals[0].read_bytes()).hexdigest())
        beat = Heartbeat(self.root / 'token.txt')
        beat.update(self.config, 0)
        self.assertIn('SHA-256', beat.snapshot['model_error'])
        self.assertEqual(beat.snapshot['model'], 'unet_iarah_resnet_final.tflite')
        self.assertEqual(beat.snapshot['camera_status'], 'online na última captura')
        # Modelo corrigido: volta a analisar no ciclo seguinte e limpa o erro.
        with patch.object(vision_source, 'Segmenter', return_value=self.segmenter):
            collect(self.config, self.store)
        beat.update(self.config, 0)
        self.assertEqual(beat.snapshot['model_error'], '')
        self.assertEqual(len(self.records()), 1)

    def test_model_key_in_config(self):
        from configuration import load_config
        base = dict(device_id='pi-teste', interval_seconds=120, scenario='normal', critical_level_cm=270,
                    hysteresis_cm=10, runtime_dir='runtime', api_url='')
        path = self.root / 'raspberry' / 'config.json'
        path.parent.mkdir()
        path.write_text(json.dumps(base), encoding='utf-8')
        self.assertIsNone(load_config(path)['model'])
        path.write_text(json.dumps(dict(base, model='../ia/unet_iarah_resnet_final.tflite')), encoding='utf-8')
        self.assertEqual(load_config(path)['model'], (self.root / 'ia/unet_iarah_resnet_final.tflite').resolve())
        path.write_text(json.dumps(dict(base, model='modelo.h5')), encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'tflite'):
            load_config(path)

    def test_ntp_query_simulated(self):
        # Função real, com o timedatectl simulado.
        with patch.object(vision_source.subprocess, 'run',
                          return_value=types.SimpleNamespace(stdout='yes\n')):
            self.assertIs(REAL_NTP(), True)
        with patch.object(vision_source.subprocess, 'run',
                          return_value=types.SimpleNamespace(stdout='no\n')):
            self.assertIs(REAL_NTP(), False)
        with patch.object(vision_source.subprocess, 'run', side_effect=FileNotFoundError):
            self.assertIsNone(REAL_NTP())


if __name__ == '__main__':
    unittest.main()
