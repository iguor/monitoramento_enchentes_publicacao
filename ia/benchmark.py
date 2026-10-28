"""Mede o tempo de inferência do modelo TFLite por número de threads. Rodar na Raspberry Pi.

    python3 ia/benchmark.py --threads 1 2 4 --execucoes 10
    python3 ia/benchmark.py --modelo outro_modelo.tflite --saida runtime/benchmark.json

Compara o tempo medido (sem pré e pós-processamento) com o requisito RNF01 de 200 ms.
Pare os serviços que usam a CPU (coletor, painel, sincronizador) para um resultado limpo.
"""
import argparse
import json
import platform
import statistics
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent))


def interprete():
    try:
        from ai_edge_litert.interpreter import Interpreter
    except ImportError:
        from tensorflow.lite.python.interpreter import Interpreter
    return Interpreter


def memoria_pico_mb():
    try:
        for linha in Path('/proc/self/status').read_text().splitlines():
            if linha.startswith('VmHWM:'):
                return round(int(linha.split()[1]) / 1024, 1)
    except OSError:
        pass
    return None


def medir(modelo, threads, execucoes, aquecimento):
    Interpreter = interprete()
    interp = Interpreter(model_path=str(modelo), num_threads=threads)
    interp.allocate_tensors()
    entrada, saida = interp.get_input_details()[0], interp.get_output_details()[0]
    tensor = np.random.default_rng(42).random(entrada['shape']).astype(entrada['dtype'])
    tempos = []
    for i in range(aquecimento + execucoes):
        inicio = time.perf_counter()
        interp.set_tensor(entrada['index'], tensor)
        interp.invoke()
        interp.get_tensor(saida['index'])
        if i >= aquecimento:
            tempos.append((time.perf_counter() - inicio) * 1000)
    tempos.sort()
    return dict(threads=threads, execucoes=execucoes, mediana_ms=round(statistics.median(tempos), 1),
                minimo_ms=round(tempos[0], 1), maximo_ms=round(tempos[-1], 1), memoria_pico_mb=memoria_pico_mb())


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--modelo', type=Path, default=ROOT / 'unet_iarah_model.tflite')
    ap.add_argument('--threads', type=int, nargs='+', default=[1, 2, 4])
    ap.add_argument('--execucoes', type=int, default=10)
    ap.add_argument('--aquecimento', type=int, default=2)
    ap.add_argument('--saida', type=Path)
    args = ap.parse_args()
    resultados = []
    for t in args.threads:
        r = medir(args.modelo, t, args.execucoes, args.aquecimento)
        resultados.append(r)
        print(f"{t} thread(s): mediana {r['mediana_ms']} ms | mín {r['minimo_ms']} | máx {r['maximo_ms']} | pico RAM {r['memoria_pico_mb']} MB")
    melhor = min(resultados, key=lambda r: r['mediana_ms'])
    print(f"Melhor: {melhor['threads']} thread(s), {melhor['mediana_ms']} ms (RNF01: 200 ms)")
    if args.saida:
        args.saida.parent.mkdir(parents=True, exist_ok=True)
        args.saida.write_text(json.dumps(dict(modelo=args.modelo.name, tamanho_bytes=args.modelo.stat().st_size,
                                              plataforma=platform.platform(), resultados=resultados), indent=2), encoding='utf-8')


if __name__ == '__main__':
    main()
