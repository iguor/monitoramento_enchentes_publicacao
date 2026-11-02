"""Fase 4 com os modelos reais. Exige o runtime de IA (.venv-otimizar) e ia/unet_iarah_resnet_final.tflite.

No .venv do projeto estes testes aparecem como PULADOS. Para rodar:
    .venv-otimizar\\Scripts\\python.exe -m unittest ia.tests.test_modelo_real -v
"""
import importlib.util
from pathlib import Path
import sys
import unittest
import numpy as np
from PIL import Image, ImageOps

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from ia import inference
from ia.validar_modelo import dividir, iou_imagem, listar

RUNTIME = any(importlib.util.find_spec(name) for name in ('ai_edge_litert', 'tensorflow'))
FINAL = ROOT / 'ia/unet_iarah_resnet_final.tflite'
OLD = ROOT / 'ia/unet_iarah_model.tflite'
RESULTS = {}


def nearest_mask(path, n):
    """Vizinho mais próximo com centro de pixel, como tf.image.resize(method='nearest') no treino."""
    m = np.array(Image.open(path))
    h, w = m.shape[:2]
    ys = np.clip(np.floor((np.arange(n)+.5)*h/n).astype(int), 0, h-1)
    xs = np.clip(np.floor((np.arange(n)+.5)*w/n).astype(int), 0, w-1)
    return m[ys][:, xs].astype(np.int64)


def validation_pairs():
    images = listar(ROOT/'ia/Imagens', ['.png', '.jpg'])
    masks = listar(ROOT/'ia/Masks_Convert', ['.png'])
    assert len(images) == len(masks) and all(Path(a).stem == Path(b).stem for a, b in zip(images, masks))
    val, _ = dividir(len(images))
    return [(images[i], masks[i]) for i in val]


def open_rgb(path):
    with Image.open(path) as image:
        return ImageOps.exif_transpose(image).convert('RGB')


@unittest.skipUnless(RUNTIME, 'exige o runtime de IA (.venv-otimizar)')
class OldModelRegressionTests(unittest.TestCase):
    def test_same_probabilities_as_previous_pipeline(self):
        sys.path.insert(0, str(Path(__file__).parent))
        from test_model_contract import legacy_resize_input
        segmenter = inference.Segmenter(OLD, num_threads=2)
        ious = []
        for image_path, mask_path in validation_pairs():
            image = open_rgb(image_path)
            probs, _ = segmenter.probabilities(image)
            probs = probs.copy()
            segmenter.interpreter.set_tensor(segmenter.input['index'], legacy_resize_input(image))
            segmenter.interpreter.invoke()
            legacy = segmenter.interpreter.get_tensor(segmenter.output['index'])[0]
            self.assertTrue(np.array_equal(probs, legacy), image_path)
            self.assertIs(inference.reduce_probabilities(probs), probs)
            ious.append(iou_imagem(nearest_mask(mask_path, 256), probs.argmax(-1)))
        water = float(np.nanmean(ious, axis=0)[3])
        RESULTS['antigo_256'] = np.nanmean(ious, axis=0)
        self.assertAlmostEqual(water, 0.6819, delta=0.005)  # validacao_reproduzida.csv


@unittest.skipUnless(RUNTIME and FINAL.exists(), 'exige o runtime de IA e ia/unet_iarah_resnet_final.tflite')
class FinalModelTests(unittest.TestCase):
    def test_iou_through_new_pipeline(self):
        segmenter = inference.Segmenter(FINAL, num_threads=2)
        self.assertEqual((segmenter.contract['input_size'], segmenter.contract['input_scale']), (384, '0-255'))
        native, plane = [], []
        for image_path, mask_path in validation_pairs():
            probs, _ = segmenter.probabilities(open_rgb(image_path))
            self.assertEqual(probs.shape, (384, 384, 4))
            native.append(iou_imagem(nearest_mask(mask_path, 384), probs.argmax(-1)))
            plane.append(iou_imagem(nearest_mask(mask_path, 256), inference.reduce_probabilities(probs).argmax(-1)))
        RESULTS['final_384'] = np.nanmean(native, axis=0)
        RESULTS['final_256'] = np.nanmean(plane, axis=0)
        self.assertEqual(len(native), 17)
        self.assertAlmostEqual(float(RESULTS['final_384'][3]), 0.8261, delta=0.005)
        self.assertGreater(float(RESULTS['final_256'][3]), 0.80)


def tearDownModule():
    for name, values in RESULTS.items():
        print(f'\nIoU por imagem (nanmean) {name}: Fundo {values[0]:.4f} | Vegetação {values[1]:.4f} | '
              f'Margem {values[2]:.4f} | Água {values[3]:.4f}', file=sys.stderr)


if __name__ == '__main__':
    unittest.main()
