"""Modelo TFLite e estimativa geométrica. Sem captura, rede ou efeitos no painel."""
import base64
import hashlib
import os
from io import BytesIO
from pathlib import Path
import threading
import time
import numpy as np
from PIL import Image, ImageOps, ImageDraw
from .calibration import validate
from segmentation_media import COLORS

# IARAH_MODEL permite testar outra variante do mesmo modelo sem substituir o arquivo entregue.
MODEL = Path(os.environ.get('IARAH_MODEL') or Path(__file__).with_name('unet_iarah_model.tflite'))
PALETTE = np.array(COLORS, dtype=np.uint8)


def default_threads():
    """Threads do TFLite: variável IARAH_THREADS (1 a 16); sem ela, 2 (melhor valor medido na Raspberry Pi 4)."""
    try:
        value = int(os.environ.get('IARAH_THREADS', ''))
    except ValueError:
        value = 0
    return value if 1 <= value <= 16 else max(1, min(2, os.cpu_count() or 2))


def png(image):
    buffer = BytesIO()
    image.save(buffer, format='PNG', optimize=True)
    return buffer.getvalue()


def load_image(content):
    if len(content) > 20_000_000:
        raise ValueError('Imagem maior que 20 MB')
    with Image.open(BytesIO(content)) as original:
        if original.width * original.height > 20_000_000:
            raise ValueError('Imagem excede 20 milhões de pixels')
        return ImageOps.exif_transpose(original).convert('RGB')


def resize_input(image):
    # Bilinear com centros de pixels: mesma convenção do tf.image.resize do treino.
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


# Limites PROVISÓRIOS, só para registro: os definitivos virão das capturas reais de campo.
QUALITY_LIMITS = dict(min_brightness=40, max_brightness=220, max_saturated_pct=5.0, min_laplacian_var=50.0)


def quality(image, limits=QUALITY_LIMITS):
    """Brilho médio, % saturado e nitidez (variância do laplaciano) na resolução cheia. Não bloqueia a análise."""
    gray = np.asarray(image.convert('L'), dtype=np.float32)
    brightness = float(gray.mean())
    saturated = float((gray >= 250).mean()*100)
    if min(gray.shape) >= 3:
        laplacian = (gray[:-2, 1:-1] + gray[2:, 1:-1] + gray[1:-1, :-2] + gray[1:-1, 2:] - 4*gray[1:-1, 1:-1])
        sharpness = float(laplacian.var())
    else:
        sharpness = 0.0
    reasons = []
    if brightness < limits['min_brightness']:
        reasons.append('escura')
    if brightness > limits['max_brightness']:
        reasons.append('clara demais')
    if saturated > limits['max_saturated_pct']:
        reasons.append('saturada')
    if sharpness < limits['min_laplacian_var']:
        reasons.append('desfocada ou sem textura')
    return dict(brightness_mean=round(brightness, 2), saturated_pct=round(saturated, 3),
                laplacian_var=round(sharpness, 2), imagem_inadequada=bool(reasons),
                motivo=', '.join(reasons), limits='provisorios')


def estimate(probabilities, calibration):
    config = validate(calibration)
    if probabilities.shape != (256, 256, 4) or not np.isfinite(probabilities).all():
        raise ValueError('Saída do modelo inválida')
    labels = probabilities.argmax(axis=-1)
    water = (labels == 3) & (probabilities[:, :, 3] >= config['min_confidence'])
    x1, y1, x2, y2 = config['roi']
    boundaries = []
    # Busca um início de água sustentado por 5 pixels, após uma região não água.
    for x in range(x1, x2):
        column = water[y1:y2, x]
        for y in range(1, len(column)-4):
            if not column[y-1] and column[y:y+5].all():
                boundaries.append(y+y1)
                break
    row = float(np.median(boundaries)) if boundaries else None
    result = dict(valid=False, reason='', nivel_cm=None, waterline_px=row,
                  water_fraction=float((labels == 3).mean()),
                  surface_coverage=len(boundaries)/(x2-x1), calibration=config)
    if not config['enabled']:
        result['reason'] = 'Calibração não confirmada; apenas segmentação disponível.'
    elif len(boundaries)/(x2-x1) < .6:
        result['reason'] = 'Não foi encontrada uma superfície de água consistente na região selecionada.'
    elif float(np.median(np.abs(np.array(boundaries)-row))) > 15:
        result['reason'] = 'Superfície irregular; revise a região e a posição da câmera.'
    else:
        level = config['reference_level_cm'] + (config['reference_y']-row)/config['pixels_per_cm']
        if not 0 <= level <= 100000:
            result['reason'] = 'Nível fora da faixa permitida; revise a calibração.'
        else:
            result.update(valid=True, nivel_cm=round(level, 3), reason='')
    return labels, result


class Segmenter:
    def __init__(self, model=MODEL, num_threads=None):
        try:
            from ai_edge_litert.interpreter import Interpreter
        except ImportError:
            try:
                from tensorflow.lite.python.interpreter import Interpreter
            except ImportError as exc:
                raise RuntimeError('Instale o runtime de IA conforme docs/INTEGRACAO_IA.md.') from exc
        self.model = Path(model)
        self.sha256 = hashlib.sha256(self.model.read_bytes()).hexdigest()
        self.interpreter = Interpreter(model_path=str(self.model), num_threads=num_threads or default_threads())
        self.interpreter.allocate_tensors()
        self.input = self.interpreter.get_input_details()[0]
        self.output = self.interpreter.get_output_details()[0]
        if tuple(self.input['shape']) != (1, 256, 256, 3) or tuple(self.output['shape']) != (1, 256, 256, 4) or self.input['dtype'] != np.float32:
            raise ValueError('Modelo incompatível com RGB 256 x 256 e quatro classes')
        self.lock = threading.Lock()

    def analyze(self, content, calibration):
        image = load_image(content)
        tensor = resize_input(image)
        with self.lock:
            start = time.perf_counter()
            self.interpreter.set_tensor(self.input['index'], tensor)
            self.interpreter.invoke()
            probs = self.interpreter.get_tensor(self.output['index'])[0]
            elapsed = (time.perf_counter()-start)*1000
        labels, result = estimate(probs, calibration)
        # Resolução e qualidade medidas na imagem cheia, antes da miniatura abaixo.
        result.update(model_sha256=self.sha256, inference_ms=round(elapsed, 2),
                      resolution=list(image.size), quality=quality(image))
        preview = Image.fromarray(np.uint8(np.clip(tensor[0]*255, 0, 255)))
        mask = Image.fromarray(PALETTE[labels])
        overlay = Image.blend(preview, mask, .4)
        draw = ImageDraw.Draw(overlay)
        x1, y1, x2, y2 = calibration['roi']
        draw.rectangle((x1, y1, x2-1, y2-1), outline='yellow', width=2)
        draw.line((0, calibration['reference_y'], 255, calibration['reference_y']), fill='white', width=1)
        if result['waterline_px'] is not None:
            draw.line((x1, result['waterline_px'], x2-1, result['waterline_px']), fill='red', width=2)
        image.thumbnail((512, 512))
        return dict(analysis=result, image_base64=base64.b64encode(png(image)).decode(),
                    mask_base64=base64.b64encode(png(mask)).decode(),
                    overlay_base64=base64.b64encode(png(overlay)).decode())
