"""Gera e compara variantes do MESMO modelo U-Net TFLite (mesma arquitetura e mesmos pesos).

Nada é retreinado e a arquitetura do TC1 não muda. O que muda é a representação numérica:
    original  : modelo entregue (pesos fp16)
    fp32      : pesos fp16 convertidos para fp32 (sem perda; o arquivo dobra de tamanho)
    int8 dinâmico : pesos em int8, ativações em float
    int8 estático : pesos e ativações em int8, calibrado com imagens de TREINO

Para cada variante mede tamanho, tempo neste computador, IoU na validação (a mesma divisão
treino/validação do notebook) e a concordância de pixels com o modelo original.
Os modelos ficam em runtime/modelos_otimizados/ e o resumo em ia/RESULTADOS_TESTES/comparacao_formatos.csv.

Uso, em ambiente separado para não alterar o .venv do projeto (ver ia/requirements-otimizacao.txt):
    python -m venv .venv-otimizar
    .venv-otimizar\\Scripts\\python.exe -m pip install -r ia\\requirements-otimizacao.txt
    .venv-otimizar\\Scripts\\python.exe ia\\otimizar_modelo.py [--calibracao 40] [--sem-estatica]

Depois, meça na Raspberry (o tempo no PC não vale para a Pi):
    python3 ia/benchmark.py --modelo runtime/<arquivo>.tflite --threads 2 4 1
"""
import argparse
import csv
import statistics
import sys
import time
import traceback
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent))
from ia.validar_modelo import CLASSES, avaliar, dividir, listar, montar_cenarios  # noqa: E402

ORIGINAL = ROOT / 'unet_iarah_model.tflite'


def fp16_para_fp32(origem, destino):
    """Troca cada par (peso fp16 constante -> DEQUANTIZE) por um peso fp32 constante."""
    from tensorflow.lite.python import schema_py_generated as fb
    from tensorflow.lite.tools import flatbuffer_utils
    modelo = flatbuffer_utils.read_model(str(origem))
    convertidos = {}
    total = 0
    for sub in modelo.subgraphs:
        remover = []
        for op in sub.operators:
            codigo = modelo.operatorCodes[op.opcodeIndex]
            if (codigo.builtinCode or codigo.deprecatedBuiltinCode) != fb.BuiltinOperator.DEQUANTIZE:
                continue
            indice = int(op.inputs[0])
            entrada, saida = sub.tensors[indice], sub.tensors[int(op.outputs[0])]
            if indice not in convertidos:
                dados = modelo.buffers[entrada.buffer].data
                if entrada.type != fb.TensorType.FLOAT16 or dados is None or len(dados) == 0:
                    continue
                valores = np.frombuffer(np.asarray(dados, dtype=np.uint8).tobytes(), dtype=np.float16).astype(np.float32)
                convertidos[indice] = valores.tobytes()
                modelo.buffers[entrada.buffer].data = None
                entrada.buffer = 0  # o peso fp16 deixa de existir; o tensor fica sem uso e sem dados
            # Cada peso fp32 tem o seu próprio buffer: o quantizador troca os dados do buffer ao quantizar.
            novo = fb.BufferT()
            novo.data = np.frombuffer(convertidos[indice], dtype=np.uint8)
            modelo.buffers.append(novo)
            saida.buffer = len(modelo.buffers) - 1
            remover.append(op)
            total += 1
        sub.operators = [op for op in sub.operators if not any(op is r for r in remover)]
    if not total:
        raise RuntimeError('Nenhum peso fp16 com DEQUANTIZE encontrado; o modelo já pode estar em fp32.')
    flatbuffer_utils.write_model(modelo, str(destino))
    return total


def assinatura(caminho):
    try:
        from ai_edge_litert.interpreter import Interpreter
    except ImportError:
        from tensorflow.lite.python.interpreter import Interpreter
    interp = Interpreter(model_path=str(caminho))
    sigs = interp.get_signature_list()
    if sigs:
        chave = 'serving_default' if 'serving_default' in sigs else next(iter(sigs))
        return chave, sigs[chave]['inputs'][0]
    return 'serving_default', interp.get_input_details()[0]['name']


def receita(nome):
    from ai_edge_quantizer import recipe
    funcao = getattr(recipe, nome, None)
    if funcao is None:
        disponiveis = [n for n in dir(recipe) if n.startswith(('static', 'dynamic', 'weight'))]
        raise RuntimeError(f'Receita {nome} não existe nesta versão do ai-edge-quantizer. Disponíveis: {disponiveis}')
    return funcao()


def corrigir_tensores_grandes():
    """Contorna um erro do ai-edge-quantizer em pesos fp32 acima de 32 MiB (aqui, a convolução 1024x3x3x1024).

    A biblioteca remodela o peso para 2D mas não as escalas, e o broadcast falha. Em vez disso,
    quantizamos esses pesos em fatias do eixo 0, cada uma abaixo do limite; o resultado é o mesmo.
    """
    import dataclasses
    from ai_edge_quantizer.algorithms.uniform_quantize import uniform_quantize_tensor as uqt
    if uqt.uniform_quantize.__name__ == 'em_fatias':
        return
    original = uqt.uniform_quantize
    limite = 30 * 1024 * 1024

    def em_fatias(tensor_data, quantization_params, is_blockwise_quant=False):
        if is_blockwise_quant or tensor_data.ndim < 2 or tensor_data.nbytes <= limite:
            return original(tensor_data, quantization_params, is_blockwise_quant)
        params = uqt.fix_quantization_params_rank(tensor_data, quantization_params)
        linhas = max(1, limite // tensor_data[0].nbytes)
        partes = []
        for inicio in range(0, tensor_data.shape[0], linhas):
            fim = inicio + linhas
            escala = params.scale if params.scale.shape[0] == 1 else params.scale[inicio:fim]
            ponto_zero = params.zero_point if params.zero_point.shape[0] == 1 else params.zero_point[inicio:fim]
            fatia = dataclasses.replace(params, scale=escala, zero_point=ponto_zero)
            partes.append(original(tensor_data[inicio:fim], fatia, False))
        return np.concatenate(partes, axis=0)

    uqt.uniform_quantize = em_fatias


def quantizar(fp32, destino, estatica, calibracao=None):
    from ai_edge_quantizer import quantizer
    corrigir_tensores_grandes()
    qt = quantizer.Quantizer(str(fp32))
    qt.load_quantization_recipe(receita('static_wi8_ai8' if estatica else 'dynamic_wi8_afp32'))
    if estatica:
        chave, nome = assinatura(fp32)
        resultado = qt.quantize(qt.calibrate({chave: [{nome: t} for t in calibracao]}))
    else:
        resultado = qt.quantize()
    resultado.export_model(str(destino), overwrite=True)


def carregar(caminho):
    from ia.inference import resize_input
    with Image.open(caminho) as im:
        return resize_input(ImageOps.exif_transpose(im).convert('RGB'))


def medir_variante(caminho, pares, tensores_ref):
    from ia.inference import Segmenter
    import hashlib
    # Variantes geradas aqui não têm .json: declaram o contrato do modelo antigo (256, 0 a 1).
    contrato = dict(sha256=hashlib.sha256(Path(caminho).read_bytes()).hexdigest(), input_size=256,
                    input_scale='0-1', preprocess_embutido=False)
    seg = Segmenter(model=caminho, num_threads=2, contract=contrato)

    def prever(tensor):
        seg.interpreter.set_tensor(seg.input['index'], tensor)
        seg.interpreter.invoke()
        return seg.interpreter.get_tensor(seg.output['index'])[0].argmax(-1)

    exemplo = tensores_ref[0]
    tempos = []
    for i in range(9):
        t0 = time.perf_counter()
        prever(exemplo)
        if i >= 2:
            tempos.append((time.perf_counter() - t0) * 1000)
    media = avaliar(pares, prever, {'baseline': montar_cenarios()['baseline']}, carregar)['baseline'][0]
    rotulos = [prever(t) for t in tensores_ref]
    return statistics.median(tempos), media, rotulos


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--imagens', type=Path, default=ROOT / 'Imagens')
    ap.add_argument('--mascaras', type=Path, default=ROOT / 'Masks_Convert')
    ap.add_argument('--modelos', type=Path, default=ROOT.parent / 'runtime' / 'modelos_otimizados')
    ap.add_argument('--saida', type=Path, default=ROOT / 'RESULTADOS_TESTES' / 'comparacao_formatos.csv')
    ap.add_argument('--calibracao', type=int, default=40, help='imagens de treino usadas na calibração int8')
    ap.add_argument('--sem-estatica', action='store_true')
    args = ap.parse_args()

    imgs, msks = listar(args.imagens, ['.png', '.jpg']), listar(args.mascaras, ['.png'])
    assert len(imgs) == len(msks) and all(Path(a).stem == Path(b).stem for a, b in zip(imgs, msks))
    val, treino = dividir(len(imgs))
    pares = [(imgs[i], msks[i]) for i in val]
    tensores_ref = [carregar(imgs[i]) for i in val]
    passo = max(1, len(treino) // max(1, args.calibracao))
    calibracao = [carregar(imgs[i]) for i in treino[::passo][:args.calibracao]]
    args.modelos.mkdir(parents=True, exist_ok=True)

    variantes = [('original (fp16)', ORIGINAL)]
    pendentes = [('fp32', 'unet_fp32.tflite', lambda d: fp16_para_fp32(ORIGINAL, d)),
                 ('int8 dinâmico', 'unet_int8_dinamico.tflite', lambda d: quantizar(args.modelos / 'unet_fp32.tflite', d, False))]
    if not args.sem_estatica:
        pendentes.append(('int8 estático', 'unet_int8_estatico.tflite',
                          lambda d: quantizar(args.modelos / 'unet_fp32.tflite', d, True, calibracao)))
    linhas, falhas = [], []
    for nome, arquivo, gerar in pendentes:
        destino = args.modelos / arquivo
        try:
            print(f'Gerando {nome}...')
            gerar(destino)
            variantes.append((nome, destino))
        except Exception as exc:  # noqa: BLE001 - relatar e seguir com as demais variantes
            falhas.append((nome, f'{type(exc).__name__}: {str(exc)[:200]}'))
            print(f'  FALHOU: {falhas[-1][1]}')
            traceback.print_exc(limit=3)

    base_rotulos, base_iou = None, None
    for nome, caminho in variantes:
        try:
            print(f'Avaliando {nome}...')
            ms, iou, rotulos = medir_variante(caminho, pares, tensores_ref)
        except Exception as exc:  # noqa: BLE001
            falhas.append((nome, f'avaliação: {type(exc).__name__}: {str(exc)[:200]}'))
            print(f'  FALHOU: {falhas[-1][1]}')
            continue
        if base_rotulos is None:
            base_rotulos, base_iou = rotulos, iou
        concord = 100 * float(np.mean([np.mean(a == b) for a, b in zip(base_rotulos, rotulos)]))
        linhas.append(dict(variante=nome, arquivo=Path(caminho).name,
                           tamanho_mb=round(Path(caminho).stat().st_size / 1e6, 1), mediana_ms_pc=round(ms, 1),
                           **{f'iou_{c}': round(float(v), 4) for c, v in zip(CLASSES, iou)},
                           delta_agua=round(float(iou[3] - base_iou[3]), 4), concordancia_pct=round(concord, 2)))
    if not linhas:
        raise SystemExit('Nenhuma variante avaliada.')
    args.saida.parent.mkdir(parents=True, exist_ok=True)
    with open(args.saida, 'w', newline='', encoding='utf-8') as f:
        w = csv.DictWriter(f, fieldnames=list(linhas[0]))
        w.writeheader(); w.writerows(linhas)
    print('\nvariante            MB   ms(PC)  Água    Margem  Veget.  Fundo   ΔÁgua   concord.')
    for r in linhas:
        print(f"{r['variante']:18s} {r['tamanho_mb']:6.1f} {r['mediana_ms_pc']:7.1f} {r['iou_Água']:.4f}  {r['iou_Margem']:.4f}  "
              f"{r['iou_Vegetação']:.4f}  {r['iou_Fundo']:.4f}  {r['delta_agua']:+.4f}  {r['concordancia_pct']:.2f}%")
    for nome, motivo in falhas:
        print(f'FALHA em {nome}: {motivo}')
    print(f'\nModelos em {args.modelos}\nResumo em {args.saida}')
    print('Critério sugerido: ΔÁgua >= -0,02 e Margem sem queda maior que 0,02; confirme o tempo na Raspberry com ia/benchmark.py.')


if __name__ == '__main__':
    main()
