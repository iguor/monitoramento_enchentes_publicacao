import importlib
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
import ia.inference as inference


class RuntimeOptionsTests(unittest.TestCase):
    def test_default_is_two_threads_and_respects_single_core(self):
        with patch.dict(os.environ):
            os.environ.pop('IARAH_THREADS', None)
            with patch('os.cpu_count', return_value=4):
                self.assertEqual(inference.default_threads(), 2)
            with patch('os.cpu_count', return_value=1):
                self.assertEqual(inference.default_threads(), 1)

    def test_threads_variable_is_validated(self):
        for value, expected in (('3', 3), ('1', 1), ('0', 2), ('99', 2), ('abc', 2), ('', 2)):
            with self.subTest(value=value), patch.dict(os.environ, {'IARAH_THREADS': value}), patch('os.cpu_count', return_value=4):
                self.assertEqual(inference.default_threads(), expected)

    def test_model_can_be_overridden_by_environment(self):
        self.addCleanup(importlib.reload, inference)
        with patch.dict(os.environ, {'IARAH_MODEL': 'outra_variante.tflite'}):
            self.assertEqual(importlib.reload(inference).MODEL.name, 'outra_variante.tflite')
        with patch.dict(os.environ):
            os.environ.pop('IARAH_MODEL', None)
            self.assertEqual(importlib.reload(inference).MODEL.name, 'unet_iarah_model.tflite')


if __name__ == '__main__':
    unittest.main()
