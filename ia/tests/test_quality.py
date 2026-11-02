"""Diagnóstico de qualidade (Fase 3): só registrado, com limites provisórios."""
from pathlib import Path
import sys
import unittest
import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from ia.inference import quality


class QualityTests(unittest.TestCase):
    def test_textured_image_is_adequate(self):
        pixels = np.random.default_rng(1).integers(60, 200, (720, 1280, 3), dtype=np.uint8)
        result = quality(Image.fromarray(pixels))
        self.assertFalse(result['imagem_inadequada'])
        self.assertEqual(result['motivo'], '')
        self.assertGreater(result['laplacian_var'], 50)

    def test_dark_flat_image_is_flagged(self):
        result = quality(Image.new('RGB', (1280, 720), (10, 10, 10)))
        self.assertTrue(result['imagem_inadequada'])
        self.assertIn('escura', result['motivo'])
        self.assertIn('desfocada', result['motivo'])
        self.assertEqual(result['laplacian_var'], 0)

    def test_saturated_image_is_flagged(self):
        result = quality(Image.new('RGB', (64, 64), (255, 255, 255)))
        self.assertEqual(result['saturated_pct'], 100)
        self.assertIn('saturada', result['motivo'])
        self.assertIn('clara demais', result['motivo'])


if __name__ == '__main__':
    unittest.main()
