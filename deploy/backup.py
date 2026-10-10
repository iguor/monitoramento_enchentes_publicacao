"""Backup verificável; execute com API e coletor parados para um retrato consistente."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sqlite3
import tempfile
import uuid
import zipfile


def snapshot(source, destination):
    origin = sqlite3.connect(source.resolve().as_uri() + '?mode=ro', uri=True)
    target = sqlite3.connect(destination)
    try:
        origin.backup(target)
        if target.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
            raise ValueError('Banco inválido: ' + str(source))
    finally:
        target.close()
        origin.close()


def create_backup(root, output):
    root, output = Path(root).resolve(), Path(output).resolve()
    config_path = root/'raspberry/config.json'
    config = json.loads(config_path.read_text(encoding='utf-8'))
    runtime = (config_path.parent/config['runtime_dir']).resolve()
    output.mkdir(parents=True, exist_ok=True)
    name = 'enchentes-' + datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ') + '-' + uuid.uuid4().hex[:8] + '.zip'
    final = output/name
    temporary_zip = output/(name+'.partial')
    try:
        with tempfile.TemporaryDirectory(dir=output) as tmp:
            stage = Path(tmp)
            snapshot(runtime/'monitoramento.sqlite3', stage/'collector.sqlite3')
            snapshot(root/'backend/runtime/received.sqlite3', stage/'api.sqlite3')
            files = {'collector.sqlite3':stage/'collector.sqlite3', 'api.sqlite3':stage/'api.sqlite3', 'config.json':config_path}
            analyses=root/'runtime/analyses.sqlite3'
            if analyses.exists():
                snapshot(analyses,stage/'analyses.sqlite3')
                files['analyses.sqlite3']=stage/'analyses.sqlite3'
            db = sqlite3.connect(stage/'collector.sqlite3')
            try:
                pending = db.execute("SELECT DISTINCT image_path FROM readings WHERE sync_status='pending'").fetchall()
            finally:
                db.close()
            for (relative,) in pending:
                image = (runtime/relative).resolve()
                if Path(relative).is_absolute() or image.parent != runtime/'images' or image.suffix.lower() != '.png':
                    raise ValueError('Caminho de imagem pendente inválido')
                if not image.is_file():
                    raise ValueError('Imagem pendente ausente: ' + relative)
                files['collector/'+relative] = image
            manifest = {'version':1, 'created_at':datetime.now(timezone.utc).isoformat(), 'pending_images':len(pending), 'sha256':{}}
            with zipfile.ZipFile(temporary_zip,'w',zipfile.ZIP_DEFLATED) as archive:
                for label,path in files.items():
                    digest=hashlib.sha256()
                    with path.open('rb') as source, archive.open(label,'w',force_zip64=True) as dest:
                        for chunk in iter(lambda:source.read(1024*1024),b''):
                            digest.update(chunk); dest.write(chunk)
                    manifest['sha256'][label]=digest.hexdigest()
                archive.writestr('manifest.json',json.dumps(manifest,indent=2))
            verify_backup(temporary_zip)
            temporary_zip.replace(final)
        return final
    finally:
        temporary_zip.unlink(missing_ok=True)


def verify_backup(path):
    with zipfile.ZipFile(path) as archive:
        manifest=json.loads(archive.read('manifest.json'))
        if set(archive.namelist()) != set(manifest['sha256']) | {'manifest.json'}:
            raise ValueError('Conteúdo diferente do manifesto')
        for label,expected in manifest['sha256'].items():
            digest=hashlib.sha256()
            with archive.open(label) as source:
                for chunk in iter(lambda:source.read(1024*1024),b''): digest.update(chunk)
            if digest.hexdigest()!=expected: raise ValueError('Arquivo alterado: '+label)
    return manifest


if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root',type=Path,default=Path(__file__).resolve().parents[1])
    parser.add_argument('--output',type=Path)
    parser.add_argument('--verify',type=Path,help='Verificar um ZIP existente, sem criar backup')
    args=parser.parse_args()
    try:
        if args.verify:
            result=verify_backup(args.verify)
            print('Backup verificado; imagens pendentes:',result['pending_images'])
        else:
            print('Backup criado e verificado:',create_backup(args.root,args.output or args.root/'runtime/backups'))
    except (OSError,ValueError,sqlite3.Error,zipfile.BadZipFile,KeyError) as exc:
        parser.exit(1, f'Backup não concluído: {exc}\n')
