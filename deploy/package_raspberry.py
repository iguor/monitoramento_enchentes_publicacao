"""Gera pacote de código e modelo; nunca inclui ambientes, bancos ou credenciais."""
import fnmatch
from pathlib import Path
import tarfile
import uuid

ROOT=Path(__file__).resolve().parents[1]
EXCLUDED={'.venv','venv','runtime','__pycache__','.git','.pytest_cache'}
# Imagens e máscaras de treinamento (centenas de MB) ficam só no Windows e no Git.
DATASET_FOLDERS=('ia/Imagens','ia/Masks_Convert','ia/Masks_RGB','ia/Masks_RGB_TCC',
                 # Entregáveis do Nathan (Keras e notebook): só referência, não rodam na Pi.
                 'ia/modelo_final_keras','ia/nathan')


def include(path):
    relative=path.relative_to(ROOT)
    if any(part in EXCLUDED for part in relative.parts):
        return False
    if any(relative.as_posix().startswith(folder+'/') for folder in DATASET_FOLDERS):
        return False
    # Modelo final (82 MB): vai só com enviar_raspberry.ps1 -ComModelo, com SHA conferido na Pi.
    if relative.as_posix() in ('raspberry/config.json','.streamlit/secrets.toml','deploy/windows/config.local.json','ia/unet_iarah_resnet_final.tflite'):
        return False
    return not any(fnmatch.fnmatch(path.name,pattern) for pattern in ('*.pyc','*.log','*.sqlite*','*.db','*.env','*service-account*','*firebase-adminsdk*'))


def main():
    destination=ROOT/'runtime/raspberry-application.tar.gz'
    destination.parent.mkdir(exist_ok=True)
    temporary=destination.with_name('package-'+uuid.uuid4().hex+'.partial')
    folders=('backend','deploy','ia','painel','.streamlit','docs','raspberry')
    files=[ROOT/name for name in ('app.py','cloud_app.py','analysis_store.py','segmentation_media.py','firebase_support.py','requirements.txt','README.md')]
    for name in folders:
        files.extend(path for path in (ROOT/name).rglob('*') if path.is_file())
    try:
        with tarfile.open(temporary,'w:gz') as archive:
            for path in files:
                if path.is_file() and include(path):
                    archive.add(path,arcname=path.relative_to(ROOT).as_posix(),recursive=False)
        temporary.replace(destination)
    finally:
        temporary.unlink(missing_ok=True)
    print('Pacote pronto em runtime/raspberry-application.tar.gz (sem credenciais).')


if __name__=='__main__':
    main()
