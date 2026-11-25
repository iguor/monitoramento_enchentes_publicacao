"""Reprocessa no PC os originais das janelas de 24/11 com o modelo final (mesmo da Pi e da Análise IA do painel).

Rodar com o ambiente de IA (.venv-otimizar, que tem o runtime TFLite; o .venv-analise não tem):
  .venv-otimizar\\Scripts\\python.exe analise_campo\\teste_rio_2411\\reprocessar.py
O modelo vem de IARAH_MODEL, como em painel/services/vision.py; a calibração é a salva em
configuracoes/pi-campo-01 (a fração de água não depende dela: sai do argmax das 4 classes).
Resultado em runtime/campo_2411/reprocessado/: <id>_mascara.png, <id>_sobreposicao.png e reprocessado.json."""
import base64
import csv
import json
import os
from pathlib import Path
import sys

AQUI = Path(__file__).resolve().parent
RAIZ = AQUI.parents[1]
DADOS = RAIZ / 'runtime' / 'campo_2411'
os.environ.setdefault('IARAH_MODEL', str(RAIZ / 'ia' / 'unet_iarah_resnet_final.tflite'))
sys.path.insert(0, str(RAIZ))
from ia.inference import Segmenter          # noqa: E402  (lê IARAH_MODEL na importação)
from segmentation_media import layers       # noqa: E402

if __name__ == '__main__':
    saida = DADOS / 'reprocessado'
    saida.mkdir(parents=True, exist_ok=True)
    calibracao = json.loads((DADOS / 'configuracao_2411.json').read_text(encoding='utf-8'))['calibration']
    with open(AQUI / 'saidas' / 'capturas_2411.csv', encoding='utf-8-sig') as f:
        capturas = list(csv.DictReader(f))
    segmentador = Segmenter()
    print('modelo:', segmentador.model.name, segmentador.sha256[:16], flush=True)
    resultados = {}
    for k, c in enumerate(capturas, 1):
        original = DADOS / 'originais' / f"{c['id']}.jpg"
        if not original.exists():
            resultados[c['id']] = dict(erro='original ausente')
            continue
        r = segmentador.analyze(original.read_bytes(), calibracao)
        mascara = base64.b64decode(r['mask_base64'])
        (saida / f"{c['id']}_mascara.png").write_bytes(mascara)
        (saida / f"{c['id']}_sobreposicao.png").write_bytes(base64.b64decode(r['overlay_base64']))
        camadas = {nome: round(pct, 3) for nome, _, pct in layers(mascara)}
        a = r['analysis']
        resultados[c['id']] = dict(water_fraction=a['water_fraction'], camadas_pct=camadas, inference_ms=a['inference_ms'],
                                   model_name=a['model_name'], model_sha256=a['model_sha256'], valid=a['valid'],
                                   reason=a['reason'], resolution=a['resolution'], quality=a['quality'])
        if k % 20 == 0:
            print(f'{k}/{len(capturas)}', flush=True)
    (saida / 'reprocessado.json').write_text(json.dumps(resultados, ensure_ascii=False, indent=1), encoding='utf-8')
    print(f'pronto: {sum(1 for v in resultados.values() if "erro" not in v)} reprocessadas')
