"""Visualização das quatro classes; independente do runtime de inferência."""
import base64
from io import BytesIO
import numpy as np
from PIL import Image

CLASSES = ('Fundo', 'Vegetação', 'Margem', 'Água')
# Cores conforme o TCC: Fundo preto, Vegetação verde, Margem marrom, Água azul.
COLORS = ((0, 0, 0), (55, 150, 70), (160, 110, 70), (35, 155, 235))
# Cor do Fundo usada até 15/10/2026; mantida para ler máscaras já gravadas no Firebase e no SQLite.
LEGACY_COLORS = {0: (35, 45, 65)}


def open_image(content):
    if len(content) > 1_000_000:
        raise ValueError('Imagem excede o limite')
    with Image.open(BytesIO(content)) as image:
        if image.width * image.height > 1_000_000:
            raise ValueError('Dimensões da imagem inválidas')
        return image.convert('RGB')


def layers(mask_content):
    mask = np.asarray(open_image(mask_content))
    output = []
    for index, (name, color) in enumerate(zip(CLASSES, COLORS)):
        selected = (mask == color).all(axis=-1)
        if index in LEGACY_COLORS:
            selected |= (mask == LEGACY_COLORS[index]).all(axis=-1)
        layer = np.zeros_like(mask)
        layer[selected] = color
        output.append((name, Image.fromarray(layer), float(selected.mean()) * 100))
    return output


def encode(image, format='PNG', **options):
    stream = BytesIO()
    image.save(stream, format=format, **options)
    return base64.b64encode(stream.getvalue()).decode('ascii')


GALLERY_WIDTH = 320
GALLERY_MAX_BASE64 = 20_000


def gallery_thumbnail(image_base64, width=GALLERY_WIDTH, limit=GALLERY_MAX_BASE64):
    """Miniatura da Galeria: JPEG com 320 px de largura (320 x 240 no 4:3), qualidade 70.
    Se o base64 passar de 20 KB, reduz a qualidade de 5 em 5 até 50. Devolve (base64, qualidade)."""
    image = open_image(base64.b64decode(image_base64, validate=True))
    height = max(1, round(image.height * width / image.width))
    image = image.resize((width, height), Image.LANCZOS)
    for quality in range(70, 45, -5):
        encoded = encode(image, 'JPEG', quality=quality, optimize=True)
        if len(encoded) <= limit:
            break
    return encoded, quality


def gallery_entry(metadata, result):
    """Registro de galeria/{device}/{id}: miniatura e metadados curtos. Só para capturas da câmera."""
    if metadata.get('acquisition') != 'camera':
        return None
    thumbnail, quality = gallery_thumbnail(result['image_base64'])
    diagnosis = metadata.get('quality') or {}
    return dict(timestamp_ms=metadata['timestamp_ms'], acquisition='camera', source_name=metadata.get('source_name', ''),
                water_fraction=metadata.get('water_fraction'), model_name=metadata.get('model_name', ''),
                model_sha256=str(metadata.get('model_sha256', ''))[:16],
                imagem_inadequada=bool(diagnosis.get('imagem_inadequada', False)), motivo=diagnosis.get('motivo', ''),
                thumbnail_base64=thumbnail, thumbnail_quality=quality)


def previews(result):
    # Últimas quatro análises: imagem reduzida e máscara SEM compressão com perdas.
    # Isso permite consultar a Home sem a Pi e sem exigir um bucket Storage.
    image = open_image(base64.b64decode(result['image_base64'], validate=True))
    image.thumbnail((256, 256))
    mask = open_image(base64.b64decode(result['mask_base64'], validate=True))
    return dict(image_base64=encode(image, 'JPEG', quality=72),
                mask_base64=encode(mask, optimize=True),
                overlay_base64=encode(open_image(base64.b64decode(result['overlay_base64'], validate=True)), 'JPEG', quality=72))
