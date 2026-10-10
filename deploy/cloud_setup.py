"""Prepara secrets privados para copiar nas configurações do Streamlit Cloud."""
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from firebase_support import Settings


def main():
    settings=Settings.load()
    account=json.loads(Path(settings.service_account).read_text(encoding='utf-8-sig'))
    # Login somente por Firebase Authentication: nenhuma senha compartilhada na nuvem.
    values=dict(MONITORAMENTO_AUTH='firebase',MONITORAMENTO_FONTE='firebase',MONITORAMENTO_DEVICE_ID='pi-001',
                FIREBASE_PROJECT_ID=settings.project_id,FIREBASE_DATABASE_URL=settings.database_url,
                FIREBASE_WEB_API_KEY=settings.web_api_key,FIREBASE_STORAGE_BUCKET=settings.storage_bucket)
    content='\n'.join(name+' = '+json.dumps(value) for name,value in values.items())
    content+='\n\n[firebase_service_account]\n'
    content+='\n'.join(name+' = '+json.dumps(value) for name,value in account.items())+'\n'
    target=ROOT/'runtime/firebase/streamlit-secrets.toml'
    target.parent.mkdir(parents=True,exist_ok=True)
    target.write_text(content,encoding='utf-8')
    print('Arquivo privado pronto: runtime/firebase/streamlit-secrets.toml. Cole nos Secrets do Streamlit Cloud; não envie ao GitHub.')


if __name__=='__main__':
    main()
