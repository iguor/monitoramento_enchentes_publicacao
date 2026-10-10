"""Processa os testes recebidos e envia análises ao Firebase sem inventar alturas."""
import argparse
from datetime import datetime, timezone
import hashlib
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
sys.path.insert(0,str(ROOT/'painel'))
sys.path.insert(0,str(ROOT/'backend'))
from firebase_support import Settings, identifier
from firebase_sync import Publisher
from services.test_results import samples,input_bytes
from ia.calibration import DEFAULT
from ia.inference import Segmenter
import analysis_store


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--device',default='pi-001')
    args=parser.parse_args()
    identifier(args.device)
    settings=Settings.load()
    model=Segmenter()
    for path in samples():
        content=input_bytes(path)
        name=hashlib.sha256(content+model.sha256.encode()).hexdigest()[:32]
        try:
            output=analysis_store.result(settings.project_id,args.device,name)
        except OSError:
            output=model.analyze(content,DEFAULT)
            output.update(id=name,timestamp=datetime.now(timezone.utc).isoformat())
            analysis_store.save(output,settings.project_id,args.device,path.name)
            print(f'{path.name}: segmentação processada; sem nível físico calibrado.',flush=True)
    summary=analysis_store.synchronize(settings.project_id,args.device,Publisher(settings))
    print(summary,flush=True)
    if summary['pendentes']:
        raise SystemExit(1)
