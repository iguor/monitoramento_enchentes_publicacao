"""Reproduz a validação do modelo TFLite e as condições simuladas, sem TensorFlow de treino.

Uso (na raiz do projeto, com o .venv do projeto):
    python ia/validar_modelo.py [--saida ia/RESULTADOS_TESTES]

- Recria a divisão treino/validação do notebook (sorted + train_test_split, test_size=0,15, seed 42).
- Mede o IoU por classe como o notebook (IoU por imagem, média ignorando NaN) e também agregado.
- Aplica condições simuladas com parâmetros documentados abaixo (os do Experimento 7 do Nathan
  não estão no repositório; compare os resultados e alinhe os parâmetros com ele).
"""
import argparse
import csv
import math
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
CLASSES = ['Fundo', 'Vegetação', 'Margem', 'Água']
ROOT = Path(__file__).resolve().parent


def listar(pasta, extensoes):
    return sorted(str(p) for e in extensoes for p in Path(pasta).glob('*' + e))


def dividir(n, fracao=0.15, seed=42):
    """Mesmos índices de sklearn.model_selection.train_test_split(random_state=42)."""
    permutacao = np.random.RandomState(seed).permutation(n)
    n_val = math.ceil(fracao * n)
    return sorted(permutacao[:n_val].tolist()), sorted(permutacao[n_val:].tolist())


def mascara_256(caminho):
    """Vizinho mais próximo com centro de pixel, como tf.image.resize(method='nearest')."""
    m = np.array(Image.open(caminho))
    h, w = m.shape
    ys = np.clip(np.floor((np.arange(256) + .5) * h / 256).astype(int), 0, h - 1)
    xs = np.clip(np.floor((np.arange(256) + .5) * w / 256).astype(int), 0, w - 1)
    return m[ys][:, xs].astype(np.int64)


def iou_imagem(real, previsto):
    saida = []
    for c in range(4):
        r, p = real == c, previsto == c
        uniao = np.sum(r | p)
        saida.append(np.sum(r & p) / uniao if uniao else float('nan'))
    return saida


def chuva(tensor, rng, intensidade=0.3):
    """Riscos cinza (200) de 5 a 14 px, como _add_rain do notebook, no plano 256 x 256."""
    img = (tensor[0] * 255).copy()
    for _ in range(int(intensidade * 500)):
        x, y, comp = rng.integers(0, 256), rng.integers(0, 256), rng.integers(5, 15)
        img[y:y + comp, x] = 200
    return (np.clip(img, 0, 255) / 255)[None].astype(np.float32)


def noite(tensor, fator=0.25):
    """Escurece multiplicando a luminância; fator documentado, não o do Experimento 7."""
    return np.clip(tensor * fator, 0, 1).astype(np.float32)


def montar_cenarios(fator_noite=0.25, intensidade_chuva=0.3):
    return {
        'baseline': lambda t, rng: t,
        'chuva simulada': lambda t, rng: chuva(t, rng, intensidade_chuva),
        'noite simulada': lambda t, rng: noite(t, fator_noite),
        'noite + chuva': lambda t, rng: chuva(noite(t, fator_noite), rng, intensidade_chuva),
    }


CENARIOS = montar_cenarios()


def avaliar(pares, prever, cenarios=CENARIOS, carregar=None):
    resultado = {}
    for nome, transforma in cenarios.items():
        rng = np.random.default_rng(42)
        por_imagem, inter, uniao = [], np.zeros(4), np.zeros(4)
        for img, msk in pares:
            tensor = carregar(img)
            previsto = prever(transforma(tensor, rng))
            real = mascara_256(msk)
            por_imagem.append(iou_imagem(real, previsto))
            for c in range(4):
                inter[c] += np.sum((real == c) & (previsto == c))
                uniao[c] += np.sum((real == c) | (previsto == c))
        resultado[nome] = (np.nanmean(por_imagem, axis=0), inter / np.maximum(uniao, 1))
    return resultado


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--imagens', default=ROOT / 'Imagens')
    ap.add_argument('--mascaras', default=ROOT / 'Masks_Convert')
    ap.add_argument('--saida', default=ROOT / 'RESULTADOS_TESTES')
    ap.add_argument('--fator-noite', type=float, default=0.25, help='multiplicador de brilho da noite simulada')
    ap.add_argument('--intensidade-chuva', type=float, default=0.3, help='0,3 = 150 riscos, como o notebook')
    ap.add_argument('--varredura', action='store_true', help='testa vários fatores de noite e intensidades de chuva (só IoU da Água)')
    args = ap.parse_args()
    from ia.inference import Segmenter, resize_input
    imgs, msks = listar(args.imagens, ['.png', '.jpg']), listar(args.mascaras, ['.png'])
    assert len(imgs) == len(msks), 'quantidade de imagens e máscaras difere'
    assert all(Path(a).stem == Path(b).stem for a, b in zip(imgs, msks)), 'pareamento por nome falhou'
    val, treino = dividir(len(imgs))
    print(f'{len(imgs)} imagens: treino {len(treino)} | validação {len(val)}')
    seg = Segmenter()

    def carregar(caminho):
        with Image.open(caminho) as im:
            return resize_input(ImageOps.exif_transpose(im).convert('RGB'))

    def prever(tensor):
        seg.interpreter.set_tensor(seg.input['index'], tensor)
        seg.interpreter.invoke()
        return seg.interpreter.get_tensor(seg.output['index'])[0].argmax(-1)

    pares = [(imgs[i], msks[i]) for i in val]
    if args.varredura:
        print('Varredura (IoU da Água, média por imagem). Compare com o TCC: chuva 0,6322 | noite 0,3840 | noite+chuva 0,3621')
        for f in (0.8, 0.7, 0.6, 0.5, 0.4, 0.3, 0.2):
            r = avaliar(pares, prever, {'noite': montar_cenarios(f)['noite simulada']}, carregar)
            print(f'  noite, fator {f:.1f}: Água = {r["noite"][0][3]:.4f}')
        for i in (0.1, 0.2, 0.3, 0.5, 0.8):
            r = avaliar(pares, prever, {'chuva': montar_cenarios(1, i)['chuva simulada']}, carregar)
            print(f'  chuva, intensidade {i:.1f}: Água = {r["chuva"][0][3]:.4f}')
        return
    res = avaliar(pares, prever, montar_cenarios(args.fator_noite, args.intensidade_chuva), carregar)
    saida = Path(args.saida); saida.mkdir(parents=True, exist_ok=True)
    (saida / 'divisao_treino_validacao.csv').write_text('arquivo,conjunto\n' + '\n'.join(
        [f'{Path(imgs[i]).name},validacao' for i in val] + [f'{Path(imgs[i]).name},treino' for i in treino]), encoding='utf-8')
    with open(saida / 'validacao_reproduzida.csv', 'w', newline='', encoding='utf-8') as f:
        w = csv.writer(f); w.writerow(['condicao', 'metodo'] + CLASSES)
        for nome, (media, agregado) in res.items():
            w.writerow([nome, 'media por imagem (notebook)'] + [f'{v:.4f}' for v in media])
            w.writerow([nome, 'agregado nos pixels'] + [f'{v:.4f}' for v in agregado])
            print(f'{nome:16s} média/img:', ' '.join(f'{c}={v:.4f}' for c, v in zip(CLASSES, media)))
            print(f'{"":16s} agregado :', ' '.join(f'{c}={v:.4f}' for c, v in zip(CLASSES, agregado)))
    print('Referência do TCC (baseline): Fundo 0,5949 | Vegetação 0,0382 | Margem 0,3153 | Água 0,6987')


if __name__ == '__main__':
    main()
