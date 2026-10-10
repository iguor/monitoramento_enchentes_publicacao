"""Teste real do runtime/modelo; não mede acurácia nem erro físico em centímetros."""
import json
import argparse
from pathlib import Path
import sys
import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ia.calibration import DEFAULT
from ia.inference import Segmenter, png, resize_input


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path)
    args=parser.parse_args()
    segmenter = Segmenter()
    result = segmenter.analyze(png(Image.new('RGB', (320, 240), (40, 70, 90))), DEFAULT)
    assert not result['analysis']['valid'], 'Não pode medir sem calibração'
    assert result['mask_base64'] and result['image_base64']
    # Quando TensorFlow está disponível, confere numericamente o pré-processamento.
    try:
        import tensorflow as tf
    except ImportError:
        resize_check = 'TensorFlow não instalado; comparação opcional não executada'
    else:
        array = np.random.default_rng(42).integers(0, 256, (123, 357, 3), dtype=np.uint8)
        expected = tf.image.resize(array, (256, 256)).numpy()/255
        np.testing.assert_allclose(resize_input(Image.fromarray(array))[0], expected, atol=2e-6)
        resize_check = 'igual ao tf.image.resize dentro de tolerância 2e-6'
    report=json.dumps(dict(model_sha256=segmenter.sha256, inference_ms=result['analysis']['inference_ms'],
                         mask_generated=True, uncalibrated_measurement_rejected=True,
                         preprocessing=resize_check, accuracy_test=False), indent=2, ensure_ascii=False)
    if args.output:
        args.output.parent.mkdir(parents=True,exist_ok=True)
        args.output.write_text(report,encoding='utf-8')
    print(report)


if __name__ == '__main__':
    main()
