"""Avalia o modelo final do Nathan (U-Net com codificador ResNet50, 384 x 384) sem alterar o pipeline.

O modelo final é diferente do anterior: entrada 384 x 384 e uma camada preprocess_input da ResNet50
(inverte RGB para BGR e subtrai a média do ImageNet) embutida no próprio modelo. Essa camada espera
pixels de 0 a 255, mas o treino antigo dividia a imagem por 255 antes de entrar no modelo. Como o
notebook do modelo final não veio junto, o script testa as duas escalas: a escala certa é a que
der IoU muito maior.

Uso (no ambiente .venv-otimizar, na raiz do projeto):
    .venv-otimizar\\Scripts\\python.exe ia\\avaliar_modelo_final.py ^
        --tflite "C:\\Users\\fabia\\Downloads\\final-keras\\unet_iarah_resnet_final.tflite" ^
        --keras "C:\\Users\\fabia\\Downloads\\final-keras\\unet_iarah_resnet_final.keras"
--keras é opcional (exige TensorFlow). --exp7 repete chuva e noite simuladas com o código do Nathan.
Saída: ia/RESULTADOS_TESTES/avaliacao_modelo_final.csv
"""
import argparse
import csv
import statistics
import sys
import tempfile
import time
import zipfile
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent))
from ia.validar_modelo import CLASSES, EXP7_REFERENCIA, cenarios_exp7, dividir, iou_imagem, listar  # noqa: E402

ESCALAS = {'0 a 1 (imagem / 255)': 1.0, '0 a 255 (pixels brutos)': 255.0}


def redimensionar(imagem, n):
    """Bilinear com centro de pixel (tf.image.resize), devolvendo valores de 0 a 1."""
    array = np.asarray(imagem, dtype=np.float32)
    h, w = array.shape[:2]
    ys = np.clip((np.arange(n, dtype=np.float32) + .5) * h / n - .5, 0, h - 1)
    xs = np.clip((np.arange(n, dtype=np.float32) + .5) * w / n - .5, 0, w - 1)
    y0, x0 = ys.astype(int), xs.astype(int)
    y1, x1 = np.minimum(y0 + 1, h - 1), np.minimum(x0 + 1, w - 1)
    wy, wx = (ys - y0)[:, None, None], (xs - x0)[None, :, None]
    saida = (array[y0[:, None], x0] * (1 - wx) + array[y0[:, None], x1] * wx) * (1 - wy)
    saida += (array[y1[:, None], x0] * (1 - wx) + array[y1[:, None], x1] * wx) * wy
    return np.asarray(saida[None] / 255, dtype=np.float32)


def mascara(caminho, n):
    """Vizinho mais próximo com centro de pixel, como tf.image.resize(method='nearest')."""
    m = np.array(Image.open(caminho))
    h, w = m.shape[:2]
    ys = np.clip(np.floor((np.arange(n) + .5) * h / n).astype(int), 0, h - 1)
    xs = np.clip(np.floor((np.arange(n) + .5) * w / n).astype(int), 0, w - 1)
    return m[ys][:, xs].astype(np.int64)


def carregar(caminho, n):
    with Image.open(caminho) as im:
        return redimensionar(ImageOps.exif_transpose(im).convert('RGB'), n)


def avaliar(pares, prever, n, cenarios, semente=42):
    """IoU por imagem com média ignorando NaN (como o notebook) e a fração de pixels de cada classe prevista."""
    resultado = {}
    for nome, transforma in cenarios.items():
        rng = np.random.default_rng(semente)
        por_imagem, contagem = [], np.zeros(4)
        for img, msk in pares:
            previsto = prever(transforma(carregar(img, n), rng))
            por_imagem.append(iou_imagem(mascara(msk, n), previsto))
            contagem += np.bincount(previsto.ravel(), minlength=4)[:4]
        resultado[nome] = (np.nanmean(por_imagem, axis=0), contagem / contagem.sum())
    return resultado


def abrir_tflite(caminho, threads):
    try:
        from ai_edge_litert.interpreter import Interpreter
    except ImportError:
        from tensorflow.lite.python.interpreter import Interpreter
    interp = Interpreter(model_path=str(caminho), num_threads=threads)
    interp.allocate_tensors()
    return interp, interp.get_input_details()[0], interp.get_output_details()[0]


def abrir_keras(caminho):
    import keras
    from keras.applications.resnet50 import preprocess_input
    caminho = Path(caminho)
    if caminho.is_dir():
        arquivo = Path(tempfile.mkdtemp()) / 'modelo.keras'
        with zipfile.ZipFile(arquivo, 'w', zipfile.ZIP_STORED) as z:
            for nome in ('config.json', 'metadata.json', 'model.weights.h5'):
                z.write(caminho / nome, nome)
        caminho = arquivo
    keras.config.enable_unsafe_deserialization()  # a camada Lambda guarda uma função Python
    return keras.saving.load_model(str(caminho), compile=False, safe_mode=False,
                                   custom_objects={'preprocess_input': preprocess_input})


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--tflite', type=Path, required=True)
    ap.add_argument('--keras', type=Path)
    ap.add_argument('--imagens', type=Path, default=ROOT / 'Imagens')
    ap.add_argument('--mascaras', type=Path, default=ROOT / 'Masks_Convert')
    ap.add_argument('--saida', type=Path, default=ROOT / 'RESULTADOS_TESTES' / 'avaliacao_modelo_final.csv')
    ap.add_argument('--threads', type=int, default=2)
    ap.add_argument('--exp7', action='store_true')
    ap.add_argument('--sementes', type=int, default=5)
    args = ap.parse_args()

    interp, entrada, saida = abrir_tflite(args.tflite, args.threads)
    n = int(entrada['shape'][1])
    print(f'TFLite: entrada {list(entrada["shape"])} {entrada["dtype"].__name__}, saída {list(saida["shape"])}, '
          f'{args.tflite.stat().st_size / 1e6:.1f} MB')
    if entrada['dtype'] != np.float32 or tuple(saida['shape'][1:]) != (n, n, 4):
        raise SystemExit('Formato inesperado: o script supõe entrada float32 e saída com 4 classes.')

    imgs, msks = listar(args.imagens, ['.png', '.jpg']), listar(args.mascaras, ['.png'])
    assert len(imgs) == len(msks) and all(Path(a).stem == Path(b).stem for a, b in zip(imgs, msks))
    val, treino = dividir(len(imgs))
    pares = [(imgs[i], msks[i]) for i in val]
    print(f'{len(imgs)} imagens; validação reconstruída de {len(val)} imagens (divisão antiga, semente 42).')
    print('Atenção: se o modelo final foi treinado com outra divisão ou com as 320 imagens, '
          'parte destas 17 pode ter sido usada no treino e o IoU fica otimista.\n')

    def prever_tflite(escala):
        def prever(tensor):
            interp.set_tensor(entrada['index'], tensor * escala)
            interp.invoke()
            return interp.get_tensor(saida['index'])[0].argmax(-1)
        return prever

    base = {'baseline': lambda t, rng: t}
    linhas, melhor = [], None
    print('Escala da entrada         Água    Margem  Veget.  Fundo   | pixels previstos: Fundo Veget. Margem Água')
    for rotulo, escala in ESCALAS.items():
        iou, fracao = avaliar(pares, prever_tflite(escala), n, base)['baseline']
        linhas.append(('TFLite', rotulo, 'baseline', iou, fracao))
        print(f'{rotulo:24s} {iou[3]:.4f}  {iou[2]:.4f}  {iou[1]:.4f}  {iou[0]:.4f}  | '
              + '  '.join(f'{v:5.1%}' for v in fracao))
        if melhor is None or np.nan_to_num(iou[3]) > np.nan_to_num(melhor[2][3]):
            melhor = (rotulo, escala, iou)
    print(f'\nEscala mais provável do treino: {melhor[0]}')

    tensor0 = carregar(imgs[val[0]], n) * melhor[1]
    tempos = []
    for i in range(7):
        t0 = time.perf_counter()
        interp.set_tensor(entrada['index'], tensor0)
        interp.invoke()
        if i >= 2:
            tempos.append((time.perf_counter() - t0) * 1000)
    print(f'Tempo no PC ({args.threads} threads): mediana {statistics.median(tempos):.1f} ms')

    if args.keras:
        print('\nAbrindo o Keras...')
        modelo = abrir_keras(args.keras)
        print(f'  {modelo.count_params():,} parâmetros; entrada {modelo.input_shape}; saída {modelo.output_shape}')
        concordancia = []
        for img, _ in pares:
            t = carregar(img, n) * melhor[1]
            k = np.asarray(modelo(t, training=False))[0].argmax(-1)
            concordancia.append(np.mean(k == prever_tflite(melhor[1])(carregar(img, n))))
        iou_k, fracao_k = avaliar(pares, lambda t: np.asarray(modelo(t * melhor[1], training=False))[0].argmax(-1), n, base)['baseline']
        linhas.append(('Keras', melhor[0], 'baseline', iou_k, fracao_k))
        print(f'  Keras: Água {iou_k[3]:.4f}  Margem {iou_k[2]:.4f}  Veget. {iou_k[1]:.4f}  Fundo {iou_k[0]:.4f}')
        print(f'  Concordância pixel a pixel TFLite x Keras: {100 * np.mean(concordancia):.2f}%')

    if args.exp7:
        print(f'\nExperimento 7 (código do Nathan), escala {melhor[0]}, {args.sementes} sementes. Ordem: Água, Margem, Vegetação, Fundo')
        medias = {nome: [] for nome in EXP7_REFERENCIA}
        for semente in range(42, 42 + args.sementes):
            res = avaliar(pares, prever_tflite(melhor[1]), n, cenarios_exp7(), semente)
            for nome in medias:
                medias[nome].append(res[nome][0])
        ordem = [3, 2, 1, 0]
        for nome, valores in medias.items():
            m, d = np.mean(valores, axis=0), np.std(valores, axis=0)
            linhas.append(('TFLite', melhor[0], nome, m, None))
            print(f'{nome:14s} modelo final:', ' '.join(f'{m[i]:.4f}±{d[i]:.4f}' for i in ordem))
            print(f'{"":14s} TCC (antigo):', ' '.join(f'{v:.4f}' for v in EXP7_REFERENCIA[nome]))

    args.saida.parent.mkdir(parents=True, exist_ok=True)
    with open(args.saida, 'w', newline='', encoding='utf-8') as f:
        w = csv.writer(f)
        w.writerow(['modelo', 'escala_entrada', 'condicao'] + [f'iou_{c}' for c in CLASSES] + [f'pixels_{c}' for c in CLASSES])
        for modelo, escala, condicao, iou, fracao in linhas:
            w.writerow([modelo, escala, condicao] + [round(float(v), 4) for v in iou]
                       + ([round(float(v), 4) for v in fracao] if fracao is not None else [''] * 4))
    print(f'\nResumo em {args.saida}')
    print('Modelo antigo (TCC, Keras 256 x 256): Água 0,6987 | Margem 0,3153 | Vegetação 0,0382 | Fundo 0,5949')


if __name__ == '__main__':
    main()
