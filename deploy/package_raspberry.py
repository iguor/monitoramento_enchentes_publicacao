"""Pacote da Raspberry montado a partir de um commit do Git, nunca da pasta de trabalho.

- Conteúdo: os arquivos versionados do commit, byte a byte como estão no Git (fim de linha LF;
  o core.autocrlf do Windows não se aplica). Nada fora do Git entra.
- Fora: raspberry/config.json (a configuração da Pi nunca é sobrescrita), credenciais, bancos,
  dataset, entregáveis do Nathan, os dois .tflite (vão com enviar_raspberry.ps1 -ComModelo) e api/
  (roda no Cloud Run).
- Dentro, na raiz: PACOTE.json (commit, data do commit, arquivos e SHA-256) e PACOTE.sha256, para
  conferir na Pi com `sha256sum -c PACOTE.sha256`.

Uso: python deploy/package_raspberry.py [--commit <rev>] (padrão: HEAD)."""
import argparse
from datetime import datetime, timezone
import fnmatch
import hashlib
from io import BytesIO
import json
from pathlib import Path, PurePosixPath
import subprocess
import tarfile
import uuid

ROOT = Path(__file__).resolve().parents[1]
EXCLUDED = {'.venv', 'venv', 'runtime', '__pycache__', '.git', '.pytest_cache'}
# Imagens e máscaras de treinamento (centenas de MB) ficam só no Windows e no Git.
DATASET_FOLDERS = ('ia/Imagens', 'ia/Masks_Convert', 'ia/Masks_RGB', 'ia/Masks_RGB_TCC',
                   # Entregáveis do Nathan (Keras e notebook): só referência, não rodam na Pi.
                   'ia/modelo_final_keras', 'ia/nathan')
FOLDERS = ('backend', 'deploy', 'ia', 'painel', '.streamlit', 'docs', 'raspberry')
ROOT_FILES = ('app.py', 'cloud_app.py', 'analysis_store.py', 'segmentation_media.py', 'firebase_support.py',
              'regras_alerta.py', 'contrato_medicao.py', 'requirements.txt', 'README.md')
NEVER = ('raspberry/config.json', '.streamlit/secrets.toml', 'deploy/windows/config.local.json',
         # Modelos (final 82 MB, antigo 62 MB): vão só com enviar_raspberry.ps1 -ComModelo, com SHA
         # conferido na Pi; o envio comum só confere o SHA dos instalados (pela 4G, cada MB conta).
         'ia/unet_iarah_resnet_final.tflite', 'ia/unet_iarah_model.tflite')
SECRET_PATTERNS = ('*.pyc', '*.log', '*.sqlite*', '*.db', '*.env', '*service-account*', '*firebase-adminsdk*')


def include(path):
    """Regras de exclusão (caminho absoluto dentro de ROOT ou relativo, com /)."""
    path = Path(path)
    relative = PurePosixPath((path.relative_to(ROOT) if path.is_absolute() else path).as_posix())
    if any(part in EXCLUDED for part in relative.parts):
        return False
    if any(str(relative).startswith(folder+'/') for folder in DATASET_FOLDERS):
        return False
    if str(relative) in NEVER:
        return False
    return not any(fnmatch.fnmatch(relative.name, pattern) for pattern in SECRET_PATTERNS)


def selected(relative):
    """Arquivo versionado que vai para a Pi: pastas da aplicação ou arquivos da raiz, e include()."""
    in_scope = relative in ROOT_FILES or ('/' in relative and relative.split('/', 1)[0] in FOLDERS)
    return in_scope and include(relative)


def git(*args, data=None):
    return subprocess.run(['git', '-C', str(ROOT), *args], input=data, capture_output=True, check=True).stdout


def build(revision='HEAD', destination=None):
    commit = git('rev-parse', '--verify', revision + '^{commit}').decode().strip()
    when = int(git('show', '-s', '--format=%ct', commit).decode().strip())
    entries = []
    for line in git('ls-tree', '-r', '-z', '--full-tree', commit).split(b'\0'):
        if not line:
            continue
        meta, path = line.split(b'\t', 1)
        mode, kind, blob = meta.decode().split()
        path = path.decode('utf-8')
        if kind == 'blob' and mode in ('100644', '100755') and selected(path):
            entries.append((path, mode, blob))
    # Conteúdo dos blobs numa chamada só (git cat-file --batch).
    output = git('cat-file', '--batch', data=''.join(blob+'\n' for _, _, blob in entries).encode())
    contents, offset = {}, 0
    for _, _, blob in entries:
        header_end = output.index(b'\n', offset)
        size = int(output[offset:header_end].split()[2])
        contents[blob] = output[header_end+1:header_end+1+size]
        offset = header_end + 1 + size + 1
    manifest = dict(commit=commit, commit_data=datetime.fromtimestamp(when, timezone.utc).isoformat(),
                    gerado_em=datetime.now(timezone.utc).isoformat(timespec='seconds'),
                    arquivos={path: hashlib.sha256(contents[blob]).hexdigest() for path, _, blob in entries})
    extras = {'PACOTE.json': json.dumps(manifest, indent=2, ensure_ascii=False).encode() + b'\n',
              'PACOTE.sha256': ''.join(f'{digest}  {path}\n' for path, digest in manifest['arquivos'].items()).encode()}
    destination = Path(destination or ROOT/'runtime/raspberry-application.tar.gz')
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name('package-'+uuid.uuid4().hex+'.partial')
    try:
        with tarfile.open(temporary, 'w:gz') as archive:
            for name, data, mode in [(p, contents[b], 0o755 if m == '100755' else 0o644) for p, m, b in entries] + \
                                    [(n, d, 0o644) for n, d in extras.items()]:
                info = tarfile.TarInfo(name)
                info.size, info.mode, info.mtime = len(data), mode, when
                archive.addfile(info, BytesIO(data))
        temporary.replace(destination)
    finally:
        temporary.unlink(missing_ok=True)
    return manifest, destination


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--commit', default='HEAD', help='Commit, branch ou tag (padrão: HEAD)')
    args = parser.parse_args()
    manifest, destination = build(args.commit)
    print(f"Pacote do commit {manifest['commit'][:12]} ({len(manifest['arquivos'])} arquivos) em {destination.relative_to(ROOT).as_posix()}.")
    # Mudanças e arquivos novos ainda fora do Git, nas pastas do pacote: não entram.
    dirty = [line for line in git('status', '--porcelain', '--', *FOLDERS, *ROOT_FILES).decode().splitlines()
             if selected(line[3:].strip('"'))]
    if dirty:
        print('Atenção: estas mudanças não estão em commit e NÃO entram no pacote:\n' + '\n'.join(dirty))


if __name__ == '__main__':
    main()
