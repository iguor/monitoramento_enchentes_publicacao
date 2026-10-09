"""Executa uma análise isolada para o painel, sem retreinar o modelo."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ia.inference import Segmenter


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--image', type=Path, required=True)
    parser.add_argument('--calibration', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    try:
        calibration = json.loads(args.calibration.read_text(encoding='utf-8-sig'))
        result = Segmenter().analyze(args.image.read_bytes(), calibration)
        args.output.write_text(json.dumps(result, allow_nan=False), encoding='utf-8')
    except (OSError, ValueError, RuntimeError) as exc:
        parser.exit(1, f'Análise não concluída: {exc}\n')
