"""Converte as máscaras RGB exportadas do CVAT em índices 0 a 3 e gera máscaras coloridas do TCC.

Uso (na raiz do projeto):
    python ia/converter_mascaras.py --verificar
    python ia/converter_mascaras.py --gerar-indices ia/Masks_Convert_novo --gerar-visual ia/Masks_RGB_TCC

Cores da exportação do CVAT (conferidas pixel a pixel nas 113 máscaras do projeto):
    preto (0,0,0) e verde (0,128,0) -> 0 Fundo (preto = sem rótulo; verde = rótulo Fundo)
    azul-marinho (0,0,128)          -> 1 Vegetação
    verde-oliva (128,128,0)         -> 2 Margem
    vermelho escuro (128,0,0)       -> 3 Água
As máscaras coloridas geradas usam a convenção do TCC: Fundo preto, Vegetação verde, Margem marrom, Água azul.
Nada na pasta original é alterado; qualquer cor fora da tabela interrompe a conversão.
"""
import argparse
import sys
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent))
from segmentation_media import CLASSES, COLORS  # noqa: E402

Image.MAX_IMAGE_PIXELS = None
CVAT_PARA_INDICE = {(0, 0, 0): 0, (0, 128, 0): 0, (0, 0, 128): 1, (128, 128, 0): 2, (128, 0, 0): 3}


def _tabela():
    tabela = np.full(1 << 24, 255, dtype=np.uint8)
    for (r, g, b), indice in CVAT_PARA_INDICE.items():
        tabela[(r << 16) | (g << 8) | b] = indice
    return tabela


TABELA = _tabela()


def para_indices(caminho):
    rgb = np.asarray(Image.open(caminho).convert('RGB')).astype(np.uint32)
    saida = TABELA[(rgb[..., 0] << 16) | (rgb[..., 1] << 8) | rgb[..., 2]]
    desconhecidos = int((saida == 255).sum())
    if desconhecidos:
        raise ValueError(f'{Path(caminho).name}: {desconhecidos} pixels com cor fora da tabela do CVAT')
    return saida


def para_visual(indices):
    return np.asarray(COLORS, dtype=np.uint8)[indices]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--rgb', type=Path, default=ROOT / 'Masks_RGB')
    ap.add_argument('--referencia', type=Path, default=ROOT / 'Masks_Convert', help='máscaras de índice já usadas no treino')
    ap.add_argument('--verificar', action='store_true', help='compara a conversão com a pasta de referência')
    ap.add_argument('--gerar-indices', type=Path)
    ap.add_argument('--gerar-visual', type=Path)
    args = ap.parse_args()
    arquivos = sorted(args.rgb.glob('*.png'))
    if not arquivos:
        ap.error(f'Nenhuma máscara PNG em {args.rgb}')
    for pasta in (args.gerar_indices, args.gerar_visual):
        if pasta:
            pasta.mkdir(parents=True, exist_ok=True)
    diferentes, total = [], np.zeros(4, dtype=np.int64)
    for arquivo in arquivos:
        indices = para_indices(arquivo)
        total += np.bincount(indices.ravel(), minlength=4)
        if args.verificar:
            referencia = args.referencia / arquivo.name
            if not referencia.exists() or not np.array_equal(np.asarray(Image.open(referencia)), indices):
                diferentes.append(arquivo.name)
        if args.gerar_indices:
            Image.fromarray(indices, 'L').save(args.gerar_indices / arquivo.name, compress_level=3)
        if args.gerar_visual:
            Image.fromarray(para_visual(indices)).save(args.gerar_visual / arquivo.name, compress_level=3)
    print(f'{len(arquivos)} máscaras convertidas. Pixels por classe:')
    for nome, n in zip(CLASSES, total):
        print(f'  {nome:10s} {n / total.sum() * 100:6.2f}%')
    if args.verificar:
        print('Conversão idêntica à pasta de referência.' if not diferentes else f'DIFERENTES: {diferentes}')
        return 1 if diferentes else 0


if __name__ == '__main__':
    sys.exit(main())
