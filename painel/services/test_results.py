"""Resultados entregues pela equipe de IA; sem gerar níveis ou horários."""
from io import BytesIO
from pathlib import Path
import pandas as pd
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
DIRECTORY = ROOT / 'ia/RESULTADOS_TESTES'


def samples():
    return sorted(DIRECTORY.glob('predicao_*.png'))


def parts(path):
    # Montagens Matplotlib recebidas: entrada, previsão e anotação em três painéis.
    with Image.open(path) as image:
        if image.size != (1500, 500):
            raise ValueError('Formato da montagem de teste mudou')
        return tuple(image.crop(box).convert('RGB') for box in
                     ((20, 16, 490, 485), (515, 16, 985, 485), (1010, 16, 1480, 485)))


def input_bytes(path):
    image = parts(path)[0]
    buffer = BytesIO()
    image.save(buffer, format='PNG')
    return buffer.getvalue()


def metrics():
    return pd.read_csv(DIRECTORY/'tabela_iou.csv')


def experiments():
    return pd.read_csv(DIRECTORY/'tabela_experimentos.csv')


def inventory():
    return pd.DataFrame([{'Teste': p.stem.replace('predicao_', ''), 'Arquivo': p.name,
                          'Tamanho (KB)': round(p.stat().st_size/1024, 1),
                          'Conteúdo': 'Imagem, previsão e anotação de referência'} for p in samples()])
