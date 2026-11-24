"""Etapa 1: comparação do enquadramento das miniaturas com a captura de referência do local.

Cada miniatura (320 × 240) vai para escala de cinza em 80 × 60 e é comparada com a referência por:
- correlação de Pearson dos níveis de cinza (corr_cinza), que cai com mudanças fortes de luz;
- correlação de Pearson da magnitude do gradiente (corr_bordas), que compara o desenho da cena (paredes,
  margens) e é menos sensível ao brilho geral.
Brilho médio da miniatura (0–255) acompanha cada amostra, para separar dia e noite na leitura."""
from io import BytesIO
from pathlib import Path
import numpy as np
from PIL import Image

REFERENCIA = '636ba137b1114566b446475c999e4557'   # 18/11/2026 13:50, enquadramento do local
TAMANHO = (80, 60)


def cinza(jpeg):
    imagem = Image.open(BytesIO(jpeg)).convert('L').resize(TAMANHO, Image.BILINEAR)
    return np.asarray(imagem, dtype=np.float64)


def bordas(g):
    gy, gx = np.gradient(g)
    return np.hypot(gx, gy)


def pearson(a, b):
    a, b = a.ravel() - a.mean(), b.ravel() - b.mean()
    den = np.sqrt((a * a).sum() * (b * b).sum())
    return float((a * b).sum() / den) if den else 0.0


def comparar(jpeg, ref):
    g, r = cinza(jpeg), cinza(ref)
    return dict(brilho=float(g.mean()), corr_cinza=pearson(g, r), corr_bordas=pearson(bordas(g), bordas(r)))


def deslocamento(jpeg, ref):
    """(dx, dy) em pixels da miniatura de 320 × 240 que melhor alinham as bordas da captura com as da referência
    (correlação de fase). Multiplicar por 4 dá pixels da foto de 1280 × 960. Só tem sentido com luz de dia."""
    def bordas_cheias(dados):
        g = np.asarray(Image.open(BytesIO(dados)).convert('L').resize((320, 240), Image.BILINEAR), dtype=np.float64)
        b = bordas(g)
        b -= b.mean()
        return b * np.outer(np.hanning(240), np.hanning(320))   # janela: reduz o efeito das bordas da imagem
    a, r = bordas_cheias(jpeg), bordas_cheias(ref)
    espectro = np.fft.fft2(a) * np.conj(np.fft.fft2(r))
    pico = np.fft.ifft2(espectro / (np.abs(espectro) + 1e-9)).real
    dy, dx = np.unravel_index(np.argmax(pico), pico.shape)
    dy = dy - 240 if dy > 120 else dy
    dx = dx - 320 if dx > 160 else dx
    return int(dx), int(dy)


def guardar(pasta, nome, jpeg):
    Path(pasta).mkdir(parents=True, exist_ok=True)
    arquivo = Path(pasta) / f'{nome}.jpg'
    if not arquivo.exists():
        arquivo.write_bytes(jpeg)
    return arquivo
