"""Converte o modelo Keras original (U-Net, 4 classes) em variantes TFLite e compara com o entregue.

Nada é retreinado: os pesos são os do melhor checkpoint do Nathan. Variantes:
    fp32, fp16 (o mesmo comando que o Nathan usou), int8 dinâmico,
    int8 estático com float de reserva e int8 estático só inteiro (ambos calibrados com imagens de TREINO).
Também mede o IoU do próprio modelo Keras na validação, para separar o efeito da conversão para TFLite.

Uso, no ambiente .venv-otimizar:
    .venv-otimizar\\Scripts\\python.exe ia\\converter_keras.py --keras "C:\\Users\\fabia\\Downloads\\unet_iarah_model.keras"
O argumento pode ser o arquivo .keras ou a pasta com config.json, metadata.json e model.weights.h5.
Saídas: runtime/modelos_otimizados/keras_*.tflite e ia/RESULTADOS_TESTES/comparacao_keras_tflite.csv.
"""
import argparse
import csv
import statistics
import sys
import tempfile
import time
import traceback
import zipfile
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent))
from ia.otimizar_modelo import ORIGINAL, carregar, medir_variante  # noqa: E402
from ia.validar_modelo import CLASSES, avaliar, dividir, listar, montar_cenarios  # noqa: E402


def abrir_modelo(caminho):
    import keras
    caminho = Path(caminho)
    if caminho.is_dir():
        arquivo = Path(tempfile.mkdtemp()) / 'modelo.keras'
        with zipfile.ZipFile(arquivo, 'w', zipfile.ZIP_STORED) as z:
            for nome in ('config.json', 'metadata.json', 'model.weights.h5'):
                z.write(caminho / nome, nome)
        caminho = arquivo
    return keras.saving.load_model(str(caminho), compile=False)


def conversor(modelo):
    import tensorflow as tf
    try:
        return tf.lite.TFLiteConverter.from_keras_model(modelo)
    except Exception:  # noqa: BLE001 - alternativa pelo SavedModel
        pasta = tempfile.mkdtemp()
        modelo.export(pasta)
        return tf.lite.TFLiteConverter.from_saved_model(pasta)


def converter(modelo, destino, modo, calibracao):
    import tensorflow as tf
    conv = conversor(modelo)
    if modo != 'fp32':
        conv.optimizations = [tf.lite.Optimize.DEFAULT]
    if modo == 'fp16':
        conv.target_spec.supported_types = [tf.float16]
    if modo.startswith('int8 estático'):
        conv.representative_dataset = lambda: ([t] for t in calibracao)
    if modo == 'int8 estático (só inteiro)':
        conv.target_spec.supported_ops = [tf.lite.OpsSet.TFLITE_BUILTINS_INT8]
    destino.write_bytes(conv.convert())


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--keras', type=Path, required=True)
    ap.add_argument('--imagens', type=Path, default=ROOT / 'Imagens')
    ap.add_argument('--mascaras', type=Path, default=ROOT / 'Masks_Convert')
    ap.add_argument('--modelos', type=Path, default=ROOT.parent / 'runtime' / 'modelos_otimizados')
    ap.add_argument('--saida', type=Path, default=ROOT / 'RESULTADOS_TESTES' / 'comparacao_keras_tflite.csv')
    ap.add_argument('--calibracao', type=int, default=40)
    ap.add_argument('--sem-int8', action='store_true')
    args = ap.parse_args()

    imgs, msks = listar(args.imagens, ['.png', '.jpg']), listar(args.mascaras, ['.png'])
    assert len(imgs) == len(msks) and all(Path(a).stem == Path(b).stem for a, b in zip(imgs, msks))
    val, treino = dividir(len(imgs))
    pares = [(imgs[i], msks[i]) for i in val]
    tensores_ref = [carregar(imgs[i]) for i in val]
    passo = max(1, len(treino) // max(1, args.calibracao))
    calibracao = [carregar(imgs[i]) for i in treino[::passo][:args.calibracao]]
    args.modelos.mkdir(parents=True, exist_ok=True)

    print('Abrindo o modelo Keras...')
    modelo = abrir_modelo(args.keras)
    print(f'  {modelo.count_params():,} parâmetros; entrada {modelo.input_shape}; saída {modelo.output_shape}')

    def prever_keras(tensor):
        return np.asarray(modelo(tensor, training=False))[0].argmax(-1)

    tempos = []
    for i in range(7):
        t0 = time.perf_counter()
        prever_keras(tensores_ref[0])
        if i >= 2:
            tempos.append((time.perf_counter() - t0) * 1000)
    iou_keras = avaliar(pares, prever_keras, {'baseline': montar_cenarios()['baseline']}, carregar)['baseline'][0]
    rotulos_keras = [prever_keras(t) for t in tensores_ref]
    linhas = [('Keras original (fp32)', 'keras', 0.0, statistics.median(tempos), iou_keras, rotulos_keras)]

    variantes = [('TFLite entregue (fp16)', ORIGINAL)]
    modos = ['fp32', 'fp16'] + ([] if args.sem_int8 else ['int8 dinâmico', 'int8 estático (float de reserva)', 'int8 estático (só inteiro)'])
    falhas = []
    for modo in modos:
        arquivo = args.modelos / ('keras_' + modo.replace(' ', '_').replace('(', '').replace(')', '').replace('á', 'a').replace('â', 'a').replace('ê', 'e').replace('ã', 'a').replace('ç', 'c').replace('í', 'i').replace('ó', 'o').replace('ú', 'u') + '.tflite')
        try:
            print(f'Convertendo {modo}...')
            converter(modelo, arquivo, modo, calibracao)
            variantes.append((modo, arquivo))
        except Exception as exc:  # noqa: BLE001
            falhas.append((modo, f'{type(exc).__name__}: {str(exc)[:300]}'))
            print(f'  FALHOU: {falhas[-1][1]}')
            traceback.print_exc(limit=3)
    for nome, caminho in variantes:
        try:
            print(f'Avaliando {nome}...')
            ms, iou, rotulos = medir_variante(caminho, pares, tensores_ref)
            linhas.append((nome, Path(caminho).name, Path(caminho).stat().st_size / 1e6, ms, iou, rotulos))
        except Exception as exc:  # noqa: BLE001
            falhas.append((nome, f'avaliação: {type(exc).__name__}: {str(exc)[:300]}'))
            print(f'  FALHOU: {falhas[-1][1]}')

    args.saida.parent.mkdir(parents=True, exist_ok=True)
    cabecalho = ['variante', 'arquivo', 'tamanho_mb', 'mediana_ms_pc'] + [f'iou_{c}' for c in CLASSES] + ['delta_agua_vs_keras', 'concordancia_com_keras_pct']
    print('\nvariante                          MB   ms(PC)  Água    Margem  Veget.  Fundo   ΔÁgua   concord. com Keras')
    with open(args.saida, 'w', newline='', encoding='utf-8') as f:
        w = csv.writer(f); w.writerow(cabecalho)
        for nome, arquivo, mb, ms, iou, rotulos in linhas:
            concord = 100 * float(np.mean([np.mean(a == b) for a, b in zip(rotulos_keras, rotulos)]))
            delta = float(iou[3] - iou_keras[3])
            w.writerow([nome, arquivo, round(mb, 1), round(ms, 1)] + [round(float(v), 4) for v in iou] + [round(delta, 4), round(concord, 2)])
            print(f'{nome:32s} {mb:6.1f} {ms:7.1f} {iou[3]:.4f}  {iou[2]:.4f}  {iou[1]:.4f}  {iou[0]:.4f}  {delta:+.4f}  {concord:.2f}%')
    for nome, motivo in falhas:
        print(f'FALHA em {nome}: {motivo}')
    print(f'\nModelos em {args.modelos}\nResumo em {args.saida}')
    print('Referência do TCC (baseline): Água 0,6987 | Margem 0,3153 | Vegetação 0,0382 | Fundo 0,5949')


if __name__ == '__main__':
    main()
