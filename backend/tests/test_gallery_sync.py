"""Galeria: miniatura por captura da câmera gravada pelo sincronizador."""
import base64
from io import BytesIO
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock
import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT/'backend'))
sys.path.insert(0, str(ROOT))
from firebase_sync import Publisher
from segmentation_media import gallery_entry, gallery_thumbnail


def png_base64(image):
    buffer = BytesIO()
    image.save(buffer, format='PNG')
    return base64.b64encode(buffer.getvalue()).decode()


def noisy(width=512, height=384):
    """Pior caso para JPEG: ruído em todos os pixels."""
    return Image.fromarray(np.random.default_rng(0).integers(0, 256, (height, width, 3), dtype=np.uint8))


def scene(width=512, height=384):
    """Cena com gradientes e bordas, mais próxima de uma captura real."""
    y, x = np.mgrid[0:height, 0:width]
    pixels = np.stack([(x*255//width), (y*255//height), ((x+y)//4) % 256], -1).astype(np.uint8)
    pixels[height//2:, :, 2] = 200
    return Image.fromarray(pixels)


def metadata(acquisition='camera', **extra):
    return dict(dict(device_id='pi-001', id='abc123', timestamp_ms=1_762_100_000_000, acquisition=acquisition,
                     source_name='Webcam USB Logitech C270', water_fraction=.364, model_name='unet_iarah_resnet_final.tflite',
                     model_sha256='9f70282ac01183f0db2fe14307ea94fa7e129286fa1182ddff5310dec988be4f',
                     quality=dict(imagem_inadequada=True, motivo='escura')), **extra)


class GalleryThumbnailTests(unittest.TestCase):
    def test_scene_fits_at_quality_70_with_320x240(self):
        encoded, quality = gallery_thumbnail(png_base64(scene()))
        image = Image.open(BytesIO(base64.b64decode(encoded)))
        self.assertEqual((image.format, image.size, quality), ('JPEG', (320, 240), 70))
        self.assertLessEqual(len(encoded), 20_000)

    def test_worst_case_lowers_quality_down_to_50(self):
        encoded, quality = gallery_thumbnail(png_base64(noisy()))
        self.assertLess(quality, 70)
        self.assertGreaterEqual(quality, 50)
        self.assertEqual(Image.open(BytesIO(base64.b64decode(encoded))).size, (320, 240))

    def test_16_9_keeps_aspect(self):
        encoded, _ = gallery_thumbnail(png_base64(scene(512, 288)))
        self.assertEqual(Image.open(BytesIO(base64.b64decode(encoded))).size, (320, 180))

    def test_entry_only_for_camera(self):
        result = dict(image_base64=png_base64(scene()))
        for acquisition in ('images', 'upload', None):
            self.assertIsNone(gallery_entry(metadata(acquisition), result))
        entry = gallery_entry(metadata(), result)
        self.assertEqual(entry['model_sha256'], '9f70282ac01183f0')
        self.assertEqual((entry['timestamp_ms'], entry['acquisition'], entry['imagem_inadequada'], entry['motivo']),
                         (1_762_100_000_000, 'camera', True, 'escura'))
        self.assertEqual(entry['water_fraction'], .364)
        self.assertEqual(entry['model_name'], 'unet_iarah_resnet_final.tflite')


class GalleryPublishTests(unittest.TestCase):
    def publish(self, acquisition):
        publisher = Publisher.__new__(Publisher)
        publisher.db = Mock()
        publisher.bucket = None
        publisher.app = 'app'
        publisher.db.reference.return_value.transaction.side_effect = lambda update: update({})
        image = png_base64(scene())
        publisher.publish_analysis(metadata(acquisition), dict(image_base64=image, mask_base64=image, overlay_base64=image))
        writes = {call.args[0]: None for call in publisher.db.reference.call_args_list}
        sets = [call.args[0] for call in publisher.db.reference.return_value.set.call_args_list]
        return list(writes), sets

    def test_camera_writes_gallery_key_and_time_index(self):
        paths, sets = self.publish('camera')
        self.assertIn('galeria/pi-001/abc123', paths)
        self.assertIn('galeria_tempos/pi-001/abc123', paths)
        self.assertIn(1_762_100_000_000, sets)  # índice leve: só o horário
        gallery = next(value for value in sets if isinstance(value, dict) and 'thumbnail_base64' in value)
        self.assertLessEqual(len(gallery['thumbnail_base64']), 20_000)
        self.assertEqual(sets[-1]['images_location'], 'rtdb_preview')  # registro da análise continua por último
        self.assertEqual(paths.count('previews/pi-001'), 1)  # prévias continuam iguais

    def test_test_images_do_not_enter_gallery(self):
        paths, sets = self.publish('images')
        self.assertFalse(any(path.startswith('galeria') for path in paths))
        self.assertFalse(any(isinstance(value, dict) and 'thumbnail_base64' in value for value in sets))


if __name__ == '__main__':
    unittest.main()
