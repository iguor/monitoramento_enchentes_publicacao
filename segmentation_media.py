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


def previews(result):
    # Últimas quatro análises: imagem reduzida e máscara SEM compressão com perdas.
    # Isso permite consultar a Home sem a Pi e sem exigir um bucket Storage.
    image = open_image(base64.b64decode(result['image_base64'], validate=True))
    image.thumbnail((256, 256))
    mask = open_image(base64.b64decode(result['mask_base64'], validate=True))
    return dict(image_base64=encode(image, 'JPEG', quality=72),
                mask_base64=encode(mask, optimize=True),
                overlay_base64=encode(open_image(base64.b64decode(result['overlay_base64'], validate=True)), 'JPEG', quality=72))
