"""Calibração marcada nas coordenadas da foto original e convertida para o plano 256 × 256 da IA.

Sem Streamlit (só biblioteca padrão; o PIL é importado apenas em `desenhar`), para ser reaproveitada no
reprocessamento offline dos originais (item 11 do docs/PENDENCIAS.md). O resultado segue o contrato de
ia/calibration.py (mesmo formato gravado em configuracoes/{d}/calibration): a Pi não muda.

Conversão alinhada a ia/inference.resize_pixels (a foto inteira vai a 256 × 256 sem manter a proporção, por
bilinear com centro de pixel: o pixel j do plano é amostrado na posição (j + 0,5) × altura / 256 − 0,5 da foto):
  pontos dados como índice de pixel (marcas e linha de referência):
      x_256 = (X + 0,5) × 256 / largura − 0,5      y_256 = (Y + 0,5) × 256 / altura − 0,5
  pixels_per_cm = |Y_B − Y_A| × 256 / altura / distância_cm   (diferença: o meio pixel se cancela; só o
      componente vertical, porque o nível é calculado pela linha, ia/inference.estimate)
  ROI dada por bordas (X1, Y1, X2, Y2, fim exclusivo): o pixel j do plano cobre as bordas [j, j + 1) × altura / 256
      da foto, então a borda converte por X × 256 / largura; início arredondado para baixo e fim para cima (os
      pixels do plano que tocam a área marcada), depois as regras atuais de ia/calibration.validate.
Teste de resolução: 10 cm de régua ocupam pelo menos 23 px de altura na foto original."""
from dataclasses import dataclass
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from ia.calibration import DEFAULT, validate  # noqa: E402

PLANO = 256
MIN_PX_EM_10_CM = 23
INCLINACAO_MAX_GRAUS = 10   # acima disso, aviso: a régua deve estar na vertical da imagem


def ponto_no_plano(valor, tamanho):
    """Índice de pixel da foto (centro) -> coordenada no plano 256, como o resize_pixels amostra."""
    return (valor + .5) * PLANO / tamanho - .5


def ponto_na_foto(valor, tamanho):
    """Inverso de ponto_no_plano."""
    return (valor + .5) * tamanho / PLANO - .5


@dataclass(frozen=True)
class MarcacaoOriginal:
    """Valores digitados em pixels da foto original (origem no canto superior esquerdo)."""
    largura: int
    altura: int
    marca_a: tuple          # (X, Y) de uma marca da régua ou referência física
    marca_b: tuple          # (X, Y) da outra marca
    distancia_cm: float     # distância real entre as duas marcas
    referencia_y: float     # Y da linha de referência
    nivel_referencia_cm: float
    roi: tuple              # (X1, Y1, X2, Y2), fim exclusivo
    min_confidence: float = DEFAULT['min_confidence']
    enabled: bool = False


def _numero(valor, nome):
    if isinstance(valor, bool) or not isinstance(valor, (int, float)) or not math.isfinite(valor):
        raise ValueError(f'{nome}: valor inválido.')
    return float(valor)


def converter(m):
    """dict(calibracao=<contrato do plano 256>, plano=<valores do plano sem arredondar>, resolucao, avisos).
    ValueError com mensagem clara se algum valor não puder ser convertido ou violar as regras atuais."""
    largura, altura = int(m.largura), int(m.altura)
    if largura < PLANO or altura < PLANO:
        raise ValueError(f'Foto de {largura} × {altura}: a original deve ter pelo menos {PLANO} px de largura e de altura.')
    xa, ya = (_numero(v, 'Marca A') for v in m.marca_a)
    xb, yb = (_numero(v, 'Marca B') for v in m.marca_b)
    for nome, x, y in (('Marca A', xa, ya), ('Marca B', xb, yb)):
        if not (0 <= x <= largura and 0 <= y <= altura):
            raise ValueError(f'{nome} fora da foto ({largura} × {altura}).')
    distancia = _numero(m.distancia_cm, 'Distância entre as marcas')
    if distancia <= 0:
        raise ValueError('A distância real entre as marcas deve ser maior que zero.')
    dy, dx = abs(yb - ya), abs(xb - xa)
    if dy == 0:
        raise ValueError('As marcas estão na mesma altura: a escala usa a distância vertical entre elas.')
    px_por_cm = dy / distancia
    resolucao = dict(px_por_cm_original=px_por_cm, px_em_10_cm=10 * px_por_cm, minimo_px=MIN_PX_EM_10_CM,
                     aprovado=10 * px_por_cm >= MIN_PX_EM_10_CM - 1e-9)   # tolerância de arredondamento
    avisos = []
    inclinacao = math.degrees(math.atan2(dx, dy))
    if inclinacao > INCLINACAO_MAX_GRAUS:
        avisos.append(f'As marcas estão inclinadas {inclinacao:.0f}° em relação à vertical. A escala usa só a distância '
                      'vertical; confira se a régua está de pé na imagem.')
    ref = _numero(m.referencia_y, 'Linha de referência')
    ref_min, ref_max = ponto_na_foto(0, altura), ponto_na_foto(255, altura)
    if not ref_min <= ref <= ref_max:
        raise ValueError(f'Linha de referência em Y = {ref:g}: deve ficar entre {ref_min:g} e {ref_max:g} '
                         f'(o plano {PLANO} aceita de 0 a 255).')
    x1, y1, x2, y2 = (_numero(v, 'ROI') for v in m.roi)
    if not (0 <= x1 < x2 <= largura and 0 <= y1 < y2 <= altura):
        raise ValueError(f'ROI inválida: use 0 ≤ X inicial < X final ≤ {largura} e 0 ≤ Y inicial < Y final ≤ {altura}.')
    sx, sy = PLANO / largura, PLANO / altura
    pa = [ponto_no_plano(xa, largura), ponto_no_plano(ya, altura)]
    pb = [ponto_no_plano(xb, largura), ponto_no_plano(yb, altura)]
    plano = dict(pixels_per_cm=dy * sy / distancia, reference_y=min(255.0, max(0.0, ponto_no_plano(ref, altura))),
                 roi=[x1 * sx, y1 * sy, x2 * sx, y2 * sy], marca_a=pa, marca_b=pb)
    roi = [math.floor(x1 * sx), math.floor(y1 * sy), min(PLANO, math.ceil(x2 * sx)), min(PLANO, math.ceil(y2 * sy))]
    calibracao = dict(enabled=bool(m.enabled), pixels_per_cm=plano['pixels_per_cm'], reference_y=plano['reference_y'],
                      reference_level_cm=_numero(m.nivel_referencia_cm, 'Nível conhecido'), roi=roi,
                      min_confidence=_numero(m.min_confidence, 'Probabilidade mínima'))
    try:
        calibracao = validate(calibracao)
    except ValueError as exc:
        if 'ROI' in str(exc):
            raise ValueError(f'ROI pequena demais: no plano {PLANO} ficou {roi}, e as regras pedem pelo menos 8 px de '
                             f'largura e de altura (≥ {math.ceil(8 / sx)} × {math.ceil(8 / sy)} px na foto original).') from None
        raise
    if not (roi[1] <= calibracao['reference_y'] < roi[3]):
        avisos.append('A linha de referência está fora da ROI.')
    return dict(calibracao=calibracao, plano=plano, resolucao=resolucao, avisos=avisos)


def de_calibracao(calibracao, largura, altura):
    """Pré-preenchimento a partir da calibração atual (plano 256): mesma linha, ROI e escala na foto original.
    A calibração guardada não tem as marcas; elas são sugeridas na vertical, 10 cm acima da referência."""
    c = calibracao or DEFAULT
    sx, sy = largura / PLANO, altura / PLANO
    x1, y1, x2, y2 = c['roi']
    # Três casas decimais: a volta para o plano reproduz a calibração atual (a linha cai entre pixels da foto).
    ref = round(ponto_na_foto(c['reference_y'], altura), 3)
    centro = round((x1 + x2) / 2 * sx)
    marca_b_y = round(max(0.0, ref - 10 * c['pixels_per_cm'] * sy), 3)
    return MarcacaoOriginal(largura=largura, altura=altura, marca_a=(centro, ref), marca_b=(centro, marca_b_y),
                            distancia_cm=round((ref - marca_b_y) / (c['pixels_per_cm'] * sy), 3) if ref > marca_b_y else 10.0,
                            referencia_y=ref, nivel_referencia_cm=float(c['reference_level_cm']),
                            roi=(round(x1 * sx), round(y1 * sy), round(x2 * sx), round(y2 * sy)),
                            min_confidence=float(c['min_confidence']), enabled=bool(c['enabled']))


def desenhar(imagem, m, calibracao):
    """(original com a referência, as marcas e a ROI; plano 256 × 256 com os valores convertidos), ambos RGB.
    Branco: linha de referência; vermelho: marcas; amarelo: ROI, como na sobreposição da IA."""
    from PIL import Image, ImageDraw
    original = imagem.convert('RGB').copy()
    draw = ImageDraw.Draw(original)
    espessura = max(2, original.width // 320)
    x1, y1, x2, y2 = m.roi
    draw.rectangle((x1, y1, x2 - 1, y2 - 1), outline='yellow', width=espessura)
    draw.line((0, m.referencia_y, original.width, m.referencia_y), fill='white', width=espessura)
    raio = 3 * espessura
    for x, y in (m.marca_a, m.marca_b):
        draw.ellipse((x - raio, y - raio, x + raio, y + raio), outline='red', width=espessura)
    draw.line((*m.marca_a, *m.marca_b), fill='red', width=max(1, espessura // 2))
    plano = imagem.convert('RGB').resize((PLANO, PLANO), Image.BILINEAR)
    draw = ImageDraw.Draw(plano)
    a, b, c, d = calibracao['roi']
    draw.rectangle((a, b, c - 1, d - 1), outline='yellow', width=2)
    linha = round(calibracao['reference_y'])   # pixel do plano mais próximo da linha (o PIL truncaria)
    draw.line((0, linha, PLANO - 1, linha), fill='white', width=1)
    return original, plano
