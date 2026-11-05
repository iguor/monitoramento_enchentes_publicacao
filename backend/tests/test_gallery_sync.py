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
        from test_preview_summary import FakeDB
        publisher = Publisher.__new__(Publisher)
        publisher.db = FakeDB()
        publisher.bucket = None
        publisher.app = 'app'
        image = png_base64(scene())
        publisher.publish_analysis(metadata(acquisition), dict(image_base64=image, mask_base64=image, overlay_base64=image))
        paths = [path for op, path, _ in publisher.db.log if op == 'set']
        return publisher.db.data, paths

    def test_camera_writes_gallery_key_and_time_index(self):
        data, paths = self.publish('camera')
        gallery = data['galeria']['pi-001']['abc123']
        self.assertEqual(data['galeria_tempos']['pi-001']['abc123'], 1_762_100_000_000)  # índice leve: só o horário
        self.assertLessEqual(len(gallery['thumbnail_base64']), 20_000)
        self.assertEqual(gallery['model_sha256'], '9f70282ac01183f0')
        self.assertEqual(data['analises']['pi-001']['abc123']['images_location'], 'rtdb_preview')
        self.assertIn('abc123', data['previews']['pi-001'])  # prévias continuam
        self.assertLess(paths.index('galeria/pi-001/abc123'), paths.index('resumo/pi-001'))

    def test_test_images_do_not_enter_gallery(self):
        data, paths = self.publish('images')
        self.assertNotIn('galeria', data)
        self.assertNotIn('galeria_tempos', data)
        self.assertFalse(any(path.startswith('galeria') for path in paths))


if __name__ == '__main__':
    unittest.main()
