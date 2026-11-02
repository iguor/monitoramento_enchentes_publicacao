"""Ensaio da webcam (Fase 3). Não grava no banco nem envia ao Firebase.

Rodar na Pi COM OS QUATRO SERVIÇOS PARADOS (a câmera só aceita um processo):
    .venv/bin/python raspberry/ensaio_camera.py --capturas 50 --cores

Partes:
  1. N capturas iguais às do coletor (abre a câmera, espera 2 s, captura, fecha):
     tempo do ciclo, tempo da captura, bytes do original e qualidade.
  2. Aquecimento: uma sessão aberta, quadros em 0; 0,25; 0,5; 1; 2; 3 e 5 s (brilho).
  3. 5 capturas em 1280x960 para comparar o campo de visão com 1280x720.
  4. (--cores) contagem regressiva de 15 s para o objeto vermelho e depois o azul; média RGB do centro.
Tudo vai para runtime/ensaio_camera/<data-hora>/ (imagens + resumo.json).
"""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import statistics
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT/'raspberry'))
import numpy as np
from PIL import Image
from configuration import load_config
from ia.inference import quality
import vision_source


def center_rgb(path):
    with Image.open(path) as image:
        array = np.asarray(image.convert('RGB'), dtype=np.float32)
    h, w = array.shape[:2]
    patch = array[h*3//8:h*5//8, w*3//8:w*5//8]
    return [round(float(v), 1) for v in patch.reshape(-1, 3).mean(axis=0)]


def capture_series(config, folder, count, size, prefix):
    config = dict(config, capture_size=list(size), originals_dir=folder)
    rows = []
    for number in range(count):
        start = time.perf_counter()
        content, meta = vision_source.capture_camera(config, f'{prefix}{number:03d}')
        cycle_ms = (time.perf_counter()-start)*1000
        path = folder/meta['original_path'].split('/', 1)[1]
        with Image.open(path) as image:
            meta['quality'] = quality(image)
        meta['cycle_ms'] = round(cycle_ms, 1)
        rows.append(meta)
        print(f"{prefix}{number:03d} | ciclo {cycle_ms:7.0f} ms | captura {meta['capture_ms']:6.0f} ms | "
              f"{meta['original_bytes']/1024:6.0f} KB | brilho {meta['quality']['brightness_mean']:6.1f} | "
              f"descartados {meta.get('frames_discarded')} | {meta['quality']['motivo'] or 'ok'}", flush=True)
    return rows


def warmup(config, folder):
    from picamera2 import Picamera2
    index, info = vision_source.find_camera(config['camera_model'])
    if info is None:
        raise RuntimeError('câmera não encontrada')
    camera = Picamera2(index)
    rows = []
    try:
        camera.configure(camera.create_still_configuration(main={'size': tuple(config['capture_size']), 'format': 'RGB888'}))
        camera.start()
        opened = time.perf_counter()
        for moment in (0, .25, .5, 1, 2, 3, 5):
            time.sleep(max(0, opened+moment-time.perf_counter()))
            image = camera.capture_image('main')
            image.save(folder/f'aquecimento_{moment:04.2f}s.jpg', quality=95, subsampling=0)
            rows.append(dict(segundos=moment, brilho=quality(image)['brightness_mean']))
            print(f'aquecimento {moment:4.2f} s | brilho {rows[-1]["brilho"]:.1f}', flush=True)
    finally:
        camera.close()
    return rows


def summary(rows):
    def stats(values):
        return dict(media=round(statistics.mean(values), 1), mediana=round(statistics.median(values), 1),
                    minimo=round(min(values), 1), maximo=round(max(values), 1))
    brightness = [r['quality']['brightness_mean'] for r in rows]
    return dict(capturas=len(rows), ciclo_ms=stats([r['cycle_ms'] for r in rows]),
                captura_ms=stats([r['capture_ms'] for r in rows]), gravacao_ms=stats([r['save_ms'] for r in rows]),
                original_kb=stats([r['original_bytes']/1024 for r in rows]), brilho=stats(brightness),
                brilho_primeira=brightness[0], brilho_seguintes=stats(brightness[1:]) if len(rows) > 1 else None,
                inadequadas=sum(r['quality']['imagem_inadequada'] for r in rows),
                estabilizadas=sum(bool(r.get('stabilized')) for r in rows),
                quadros_descartados=stats([r.get('frames_discarded', 0) for r in rows]),
                projecao_7_dias_gb=round(statistics.mean([r['original_bytes'] for r in rows])*720*7/1e9, 2),
                ntp=[r['ntp_synchronized'] for r in rows[:1]], resolucao=rows[0]['resolution'],
                camera=dict(model=rows[0]['camera_model'], id=rows[0]['camera_id']))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--config', type=Path, default=ROOT/'raspberry/config.json')
    parser.add_argument('--capturas', type=int, default=50)
    parser.add_argument('--cores', action='store_true', help='Contagem regressiva para o objeto vermelho e o azul')
    parser.add_argument('--pausa-cores', type=int, default=15, help='Segundos para posicionar cada objeto')
    args = parser.parse_args()
    config = load_config(args.config)
    folder = ROOT/'runtime/ensaio_camera'/datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    folder.mkdir(parents=True)
    report = dict(inicio_utc=datetime.now(timezone.utc).isoformat(), pasta=str(folder.relative_to(ROOT)))
    print('Parte 1: capturas iguais às do coletor', flush=True)
    rows = capture_series(config, folder/'serie_1280x720', args.capturas, (1280, 720), 'c')
    report['serie_1280x720'] = summary(rows)
    print('Parte 2: aquecimento da exposição', flush=True)
    (folder/'aquecimento').mkdir()
    report['aquecimento'] = warmup(dict(config, capture_size=[1280, 720]), folder/'aquecimento')
    print('Parte 3: 5 capturas em 1280x960', flush=True)
    rows960 = capture_series(config, folder/'serie_1280x960', 5, (1280, 960), 'q')
    report['serie_1280x960'] = summary(rows960)
    if args.cores:
        for color in ('vermelho', 'azul'):
            print(f'>>> COR: posicione o objeto {color.upper()} no CENTRO da imagem; captura em {args.pausa_cores} s', flush=True)
            for remaining in range(args.pausa_cores, 0, -1):
                if remaining <= 5 or remaining % 5 == 0:
                    print(f'    {color}: {remaining} s', flush=True)
                time.sleep(1)
            rows = capture_series(config, folder/f'cor_{color}', 1, (1280, 720), color[:3])
            path = folder/f'cor_{color}'/rows[0]['original_path'].split('/', 1)[1]
            report[f'cor_{color}'] = dict(rgb_centro=center_rgb(path), arquivo=str(path.relative_to(ROOT)))
            print(f'{color}: RGB médio do centro = {report[f"cor_{color}"]["rgb_centro"]}', flush=True)
    (folder/'resumo.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
