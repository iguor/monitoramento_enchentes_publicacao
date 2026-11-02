"""Coletor de protótipo, executado por SSH sem interface gráfica."""
import argparse
import base64
from datetime import datetime, timezone
import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path
import signal
import sqlite3
import threading
import uuid
import time

from configuration import load_config
from source import level_for, make_image
from storage import Storage
from sync import synchronize
from heartbeat import Heartbeat
from retention import scheduled as retention_check

SYNC_INTERVAL_SECONDS = 15


def wait_for_collection(config, store, path, interval_override, stop, heartbeat=None):
    """Durante a espera de coleta, tenta sincronizar sem criar novas medições."""
    finished = time.monotonic()
    next_sync = finished + SYNC_INTERVAL_SECONDS
    while not stop.is_set():
        retention_check(config, store)
        try:
            reload_controls(config, path, interval_override)
        except (OSError, ValueError):
            pass
        remaining = config["interval_seconds"] - (time.monotonic() - finished)
        if remaining <= 0:
            return
        if time.monotonic() >= next_sync:
            try:
                sent = synchronize(config, store, budget_seconds=min(5, remaining), stop=stop)
                if sent:
                    logging.info("Sincronização independente: %s registro(s) enviado(s)", sent)
            except (OSError, sqlite3.Error):
                logging.exception("Falha na sincronização independente; fila preservada")
            next_sync = time.monotonic() + SYNC_INTERVAL_SECONDS
        if heartbeat:
            heartbeat.update(config, store.summary()["envios_pendentes"])
        remaining = config["interval_seconds"] - (time.monotonic() - finished)
        if remaining > 0:
            stop.wait(min(2, remaining, max(0, next_sync-time.monotonic())))


def reload_controls(config, path, interval_override=None):
    """Recarrega só controles; identidade, armazenamento e endereço exigem reinício."""
    updated = load_config(path)
    config["critical_level_cm"] = updated["critical_level_cm"]
    config["hysteresis_cm"] = updated["hysteresis_cm"]
    config["calibration"] = updated["calibration"]
    if interval_override is None:
        config["interval_seconds"] = updated["interval_seconds"]


def collect(config, store):
    cycle, _ = store.state(config["device_id"])
    mode = config.get('source_mode', 'synthetic')
    extra = {}
    captured_at = datetime.now(timezone.utc).isoformat()
    if mode == 'synthetic':
        level = level_for(config['scenario'], cycle)
        content = make_image(level)
    else:
        from vision_source import analyze_capture
        identifier = uuid.uuid4().hex  # gerado antes: nomeia o original gravado na captura
        output = analyze_capture(config, cycle, identifier)
        captured_at=config.get('_capture_timestamp',captured_at)
        import analysis_store
        output.update(id=identifier,timestamp=captured_at)
        acquisition=config.get('_acquisition',mode)
        analysis_store.save(output, config.get('firebase_project_id','iarah-c569a'),config['device_id'],
                            config.get('_source_name','Imagem local'),
                            config.get('analysis_database',analysis_store.DATABASE),
                            processing_site='raspberry',acquisition=acquisition)
        config['_last_analysis'] = captured_at
        config['_last_water_fraction'] = output['analysis']['water_fraction']
        config['_analysis_pending'] = analysis_store.summary(config.get('firebase_project_id','iarah-c569a'),config['device_id'],
                                                          config.get('analysis_database',analysis_store.DATABASE))['analises_pendentes']
        if not output['analysis']['valid']:
            logging.info('Segmentação salva | origem %s | água %.1f%% | %s',acquisition,100*output['analysis']['water_fraction'],output['analysis']['reason'])
            return None, False
        level = output['analysis']['nivel_cm']
        content = base64.b64decode(output['image_base64'])
        extra = {key: output[key] for key in ('analysis', 'mask_base64')}
        extra['analysis']['acquisition'] = acquisition
        extra['analysis']['timestamp_kind'] = 'capture' if acquisition == 'camera' else 'processing'
        mode = acquisition
    identifier = uuid.uuid4().hex if mode == 'synthetic' else output['id']
    relative = Path("images") / f"{identifier}.png"
    target = config["runtime_dir"] / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix(".tmp")
    try:
        temporary.write_bytes(content)
        temporary.replace(target)
        reading = dict(id=identifier, device_id=config["device_id"],
                       timestamp=captured_at,
                       nivel_cm=level, image_path=relative.as_posix(),
                       source="synthetic" if mode == "synthetic" else "ia", scenario=config["scenario"] if mode == "synthetic" else mode, extra=extra,
                       critical_level_cm=config["critical_level_cm"])
        alert = store.save(reading, config["hysteresis_cm"])
        config["_last_success"] = captured_at
    except Exception:
        temporary.unlink(missing_ok=True)
        target.unlink(missing_ok=True)
        raise
    return reading, alert


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=Path(__file__).with_name("config.json"))
    parser.add_argument("--source", choices=["synthetic", "images", "camera", "auto"], help="Auto usa a câmera conectada ou as imagens de teste")
    parser.add_argument("--input-dir", type=Path, help="Pasta de imagens para reprodução periódica")
    parser.add_argument("--scenario", choices=["normal", "subida", "transbordamento"])
    parser.add_argument("--interval", type=float, help="Intervalo entre ciclos, em segundos")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--once", action="store_true", help="Executar uma coleta e sair")
    modes.add_argument("--status", action="store_true", help="Consultar totais locais sem coletar")
    modes.add_argument("--sync-only", action="store_true", help="Enviar até 50 pendências sem coletar")
    args = parser.parse_args()
    try:
        config = load_config(args.config)
        if args.source:
            config["source_mode"] = args.source
        if args.input_dir:
            config["input_dir"] = args.input_dir.resolve()
        if args.scenario:
            config["scenario"] = args.scenario
        if args.interval is not None:
            import math
            if not math.isfinite(args.interval) or args.interval <= 0:
                raise ValueError("Intervalo deve ser positivo e finito")
            config["interval_seconds"] = args.interval
        runtime = config["runtime_dir"]
        runtime.mkdir(parents=True, exist_ok=True)
        logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", handlers=[
            logging.StreamHandler(), RotatingFileHandler(runtime / "collector.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8")])
        store = Storage(runtime / "monitoramento.sqlite3")
    except (OSError, ValueError, sqlite3.Error) as exc:
        parser.exit(1, f"Não foi possível iniciar: {exc}\n")

    stop = threading.Event()
    heartbeat = None
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.set())
    try:
        if args.status:
            import analysis_store
            print(dict(**store.summary(),**analysis_store.summary(config['firebase_project_id'],config['device_id'],config['analysis_database'])))
            return 0
        if args.sync_only:
            print({"enviados": synchronize(config, store), **store.summary()})
            return 0
        logging.info("Dispositivo %s | origem %s | cenário %s | API %s", config["device_id"], config.get("source_mode", "synthetic"), config["scenario"], config.get("api_url") or "desativada")
        if not args.once:
            retention_check(config, store)
            heartbeat = Heartbeat(Path(__file__).resolve().parents[1] / "backend/runtime/control-token.txt")
            heartbeat.update(config, store.summary()["envios_pendentes"])
            heartbeat.start()
        while not stop.is_set():
            try:
                try:
                    reload_controls(config, args.config, args.interval)
                except (OSError, ValueError):
                    logging.warning("Configuração inválida ou indisponível; mantendo últimos valores válidos")
                if heartbeat:
                    heartbeat.update(config, store.summary()["envios_pendentes"])
                reading, alert = collect(config, store)
                config["_last_error"] = ""
                if reading is not None:
                    logging.info("Nível %.1f cm | imagem %s | novo alerta: %s", reading["nivel_cm"], reading["image_path"], alert)
                logging.info("Registros enviados: %s", synchronize(config, store, budget_seconds=5, stop=stop))
                if heartbeat:
                    heartbeat.update(config, store.summary()["envios_pendentes"])
            except (OSError, sqlite3.Error, ValueError, RuntimeError, ImportError) as exc:
                config["_last_error"] = str(exc)[:300]
                if heartbeat:
                    heartbeat.update(config, store.summary()["envios_pendentes"])
                logging.exception("Falha no ciclo; nenhuma medição criada; nova tentativa após o intervalo")
                if args.once:
                    return 1
            if args.once:
                break
            wait_for_collection(config, store, args.config, args.interval, stop, heartbeat)
    finally:
        if heartbeat:
            heartbeat.close()
        store.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
