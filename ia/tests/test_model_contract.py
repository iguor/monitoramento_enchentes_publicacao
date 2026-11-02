"""Fase 4: contrato de entrada por modelo (.json), sem runtime de IA (interpretador simulado)."""
import hashlib
import json
from io import BytesIO
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest.mock import patch
import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from ia import inference
from ia.calibration import DEFAULT


def legacy_resize_input(image):
    """Cópia literal do resize_input anterior à Fase 4 (referência de regressão do modelo antigo)."""
    array = np.asarray(image, dtype=np.float32)
    h, w = array.shape[:2]
    ys = np.clip((np.arange(256, dtype=np.float32)+.5)*h/256-.5, 0, h-1)
    xs = np.clip((np.arange(256, dtype=np.float32)+.5)*w/256-.5, 0, w-1)
    y0, x0 = ys.astype(int), xs.astype(int)
    y1, x1 = np.minimum(y0+1, h-1), np.minimum(x0+1, w-1)
    wy, wx = (ys-y0)[:, None, None], (xs-x0)[None, :, None]
    resized = (array[y0[:, None], x0]*(1-wx) + array[y0[:, None], x1]*wx)*(1-wy)
    resized += (array[y1[:, None], x0]*(1-wx) + array[y1[:, None], x1]*wx)*wy
    return np.asarray(resized[None]/255, dtype=np.float32)


def fake_runtime(size, received, probs=None, input_size=None):
    class Interpreter:
        def __init__(self, model_path, num_threads):
            self.n = input_size or size

        def allocate_tensors(self):
            pass

        def get_input_details(self):
            return [dict(index=0, shape=np.array([1, self.n, self.n, 3]), dtype=np.float32)]

        def get_output_details(self):
            return [dict(index=1, shape=np.array([1, self.n, self.n, 4]), dtype=np.float32)]

        def set_tensor(self, index, tensor):
            received.append(tensor.copy())

        def invoke(self):
            pass

        def get_tensor(self, index):
            if probs is not None:
                return probs[None]
            out = np.zeros((1, self.n, self.n, 4), dtype=np.float32)
            out[..., 0] = 1
            return out
    module = types.ModuleType('ai_edge_litert.interpreter')
    module.Interpreter = Interpreter
    return {'ai_edge_litert': types.ModuleType('ai_edge_litert'), 'ai_edge_litert.interpreter': module}


def photo(width=640, height=480):
    rng = np.random.default_rng(7)
    pixels = rng.integers(0, 256, (height, width, 3), dtype=np.uint8)
    pixels[:, :width//4] = (220, 30, 20)  # faixa vermelha à esquerda: confere a ordem RGB
    return Image.fromarray(pixels)


def jpeg(image):
    buffer = BytesIO()
    image.save(buffer, format='JPEG', quality=95)
    return buffer.getvalue()


class ContractTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)

    def model(self, name, size, scale, embedded, sha=None):
        path = self.folder / f'{name}.tflite'
        path.write_bytes(name.encode() * 100)
        contract = dict(sha256=sha or hashlib.sha256(path.read_bytes()).hexdigest(), input_size=size,
                        input_scale=scale, preprocess_embutido=embedded)
        path.with_suffix('.json').write_text(json.dumps(contract), encoding='utf-8')
        return path

    def test_versioned_contracts_match_known_models(self):
        old = inference.load_contract(ROOT/'ia/unet_iarah_model.tflite')
        final = inference.load_contract(ROOT/'ia/unet_iarah_resnet_final.tflite')
        self.assertEqual((old['input_size'], old['input_scale'], old['preprocess_embutido']), (256, '0-1', False))
        self.assertEqual((final['input_size'], final['input_scale'], final['preprocess_embutido']), (384, '0-255', True))
        self.assertTrue(old['sha256'].startswith('b13da76f') and old['sha256'].endswith('f7fc5067'))
        self.assertTrue(final['sha256'].startswith('9f70282a') and final['sha256'].endswith('88be4f'))
        self.assertEqual(old['sha256'], hashlib.sha256((ROOT/'ia/unet_iarah_model.tflite').read_bytes()).hexdigest())

    def test_old_model_tensor_identical_to_previous_pipeline(self):
        received = []
        path = self.model('antigo', 256, '0-1', False)
        with patch.dict(sys.modules, fake_runtime(256, received)):
            segmenter = inference.Segmenter(path)
            image = photo()
            segmenter.analyze(jpeg(image), DEFAULT)
        expected = legacy_resize_input(inference.load_image(jpeg(image)))
        self.assertEqual(received[0].shape, (1, 256, 256, 3))
        self.assertTrue(np.array_equal(received[0], expected))  # bit a bit
        self.assertLessEqual(received[0].max(), 1.0)

    def test_final_model_gets_raw_pixels_without_second_preprocess(self):
        received = []
        path = self.model('final', 384, '0-255', True)
        with patch.dict(sys.modules, fake_runtime(384, received)):
            segmenter = inference.Segmenter(path)
            image = inference.load_image(jpeg(photo()))
            segmenter.probabilities(image)
        tensor = received[0]
        self.assertEqual(tensor.shape, (1, 384, 384, 3))
        expected = np.asarray(inference.resize_pixels(image, 384), dtype=np.float32)
        self.assertTrue(np.array_equal(tensor[0], expected))  # sem /255 e sem média
        self.assertEqual(tensor.dtype, np.float32)
        self.assertGreater(tensor.max(), 200)
        self.assertGreaterEqual(tensor.min(), 0)  # a subtração da média do ImageNet geraria negativos
        red = tensor[0, :, :60].reshape(-1, 3).mean(0)
        self.assertGreater(red[0], red[2] + 100)  # canal 0 continua R: sem troca para BGR fora do modelo
        np.testing.assert_allclose(inference.resize_input(image, 384) * 255, tensor, rtol=1e-5, atol=1e-3)

    def test_sha_mismatch_is_refused_before_loading(self):
        received = []
        path = self.model('trocado', 384, '0-255', True, sha='0'*64)
        with patch.dict(sys.modules, fake_runtime(384, received)), self.assertRaisesRegex(ValueError, 'SHA-256'):
            inference.Segmenter(path)

    def test_missing_or_invalid_contract_is_refused(self):
        path = self.folder / 'sem_contrato.tflite'
        path.write_bytes(b'x')
        with self.assertRaisesRegex(ValueError, 'ausente'):
            inference.Segmenter(path)
        for bad in (dict(sha256='a'*64, input_size=384, input_scale='0-1', preprocess_embutido=True),
                    dict(sha256='a'*64, input_size=384, input_scale='bgr', preprocess_embutido=False),
                    dict(sha256='a'*64, input_size=384, input_scale='0-255')):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                inference.validate_contract(bad)

    def test_tensors_must_match_contract(self):
        received = []
        path = self.model('formato', 384, '0-255', True)
        with patch.dict(sys.modules, fake_runtime(384, received, input_size=256)), \
                self.assertRaisesRegex(ValueError, 'não batem com o contrato'):
            inference.Segmenter(path)

    def test_final_output_reduced_to_256_plane(self):
        probs = np.zeros((384, 384, 4), dtype=np.float32)
        probs[:, :, 0] = 1
        probs[192:, :, :] = 0
        probs[192:, :, 3] = 1  # metade de baixo: água
        received = []
        path = self.model('final', 384, '0-255', True)
        with patch.dict(sys.modules, fake_runtime(384, received, probs=probs)):
            result = inference.Segmenter(path).analyze(jpeg(photo()), DEFAULT)
        mask = np.asarray(Image.open(BytesIO(__import__('base64').b64decode(result['mask_base64']))))
        overlay = Image.open(BytesIO(__import__('base64').b64decode(result['overlay_base64'])))
        self.assertEqual(mask.shape[:2], (256, 256))
        self.assertEqual(overlay.size, (256, 256))
        self.assertAlmostEqual(result['analysis']['water_fraction'], 0.5, places=3)
        self.assertEqual((result['analysis']['model_name'], result['analysis']['model_input_size']), ('final.tflite', 384))


class AreaReductionTests(unittest.TestCase):
    def test_weights_cover_one_and_a_half_pixels(self):
        weights = inference.area_weights(384, 256)
        np.testing.assert_allclose(weights.sum(1), 1)
        np.testing.assert_allclose(weights[0, :2], [2/3, 1/3])
        np.testing.assert_allclose(weights[1, 1:3], [1/3, 2/3])

    def test_probabilities_conserved(self):
        rng = np.random.default_rng(3)
        logits = rng.normal(size=(384, 384, 4))
        probs = np.exp(logits) / np.exp(logits).sum(-1, keepdims=True)
        reduced = inference.reduce_probabilities(probs.astype(np.float32))
        self.assertEqual(reduced.shape, (256, 256, 4))
        np.testing.assert_allclose(reduced.sum(-1), 1, atol=1e-5)
        np.testing.assert_allclose(reduced.mean((0, 1)), probs.mean((0, 1)), atol=1e-5)

    def test_same_size_is_untouched(self):
        probs = np.random.default_rng(1).random((256, 256, 4)).astype(np.float32)
        self.assertIs(inference.reduce_probabilities(probs), probs)


if __name__ == '__main__':
    unittest.main()
