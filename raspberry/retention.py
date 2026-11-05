"""Retenção de cópias locais confirmadas; nunca remove medições ou alertas."""
import argparse
from datetime import datetime, timedelta, timezone
import json
import logging
from pathlib import Path
import shutil
import sqlite3
import time

RETENTION_DAYS = 10
_next_check = 0


def maintain(runtime, db, apply=False, now=None):
    runtime = Path(runtime).resolve()
    images = runtime / "images"
    cutoff = (now or datetime.now(timezone.utc)) - timedelta(days=RETENTION_DAYS)
    report = dict(retention_days=RETENTION_DAYS, candidates=0, candidate_bytes=0,
                  removed=0, removed_bytes=0, protected=0, missing=0, unsafe=0, errors=0)
    # Um caminho compartilhado só pode ser removido se TODAS as referências forem elegíveis.
    groups = {}
    for path, timestamp, status in db.execute("SELECT image_path,timestamp,sync_status FROM readings"):
        groups.setdefault(path, []).append((timestamp, status))
    for relative, references in groups.items():
        target = runtime / relative
        resolved = target.resolve()
        if (Path(relative).is_absolute() or images.is_symlink() or target.is_symlink()
                or resolved.parent != images or resolved.suffix.lower() != '.png'):
            report['unsafe'] += 1
            continue
        eligible = True
        for timestamp, status in references:
            try:
                captured = datetime.fromisoformat(timestamp)
                eligible &= status == 'sent' and captured.tzinfo is not None and captured < cutoff
            except (ValueError, TypeError):
                eligible = False
        if not eligible:
            report['protected'] += 1
            continue
        try:
            if not target.exists():
                report['missing'] += 1
                continue
            size = target.stat().st_size
            report['candidates'] += 1
            report['candidate_bytes'] += size
            if apply:
                target.unlink()
                report['removed'] += 1
                report['removed_bytes'] += size
        except OSError:
            report['errors'] += 1
    report['disk_free_bytes'] = shutil.disk_usage(runtime).free
    return report


def scheduled(config, store):
    global _next_check
    if time.monotonic() < _next_check:
        return
    began = time.monotonic()
    try:
        report = maintain(config['runtime_dir'], store.db, apply=True)
        # A retenção roda dentro da espera entre capturas: a duração mostra se ela atrasou uma captura.
        logging.info("Retenção local (%.1f s): %s", time.monotonic() - began, json.dumps(report))
        _next_check = time.monotonic() + 86400
    except (OSError, sqlite3.Error):
        logging.exception("Falha na retenção; nova tentativa em uma hora")
        _next_check = time.monotonic() + 3600


if __name__ == '__main__':
    from configuration import load_config
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', type=Path, default=Path(__file__).with_name('config.json'))
    parser.add_argument('--apply', action='store_true', help='Remove cópias elegíveis; pare o coletor antes de usar manualmente')
    args = parser.parse_args()
    config = load_config(args.config)
    database = config['runtime_dir'] / 'monitoramento.sqlite3'
    db = sqlite3.connect(database.resolve().as_uri() + '?mode=ro', uri=True)
    try:
        print(json.dumps(maintain(config['runtime_dir'], db, apply=args.apply), indent=2))
    finally:
        db.close()
