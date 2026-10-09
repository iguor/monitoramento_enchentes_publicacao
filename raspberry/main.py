"""Coletor de protótipo, executado por SSH sem interface gráfica."""
import argparse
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
    if interval_override is None:
        config["interval_seconds"] = updated["interval_seconds"]


def collect(config, store):
    cycle, _ = store.state(config["device_id"])
    level = level_for(config["scenario"], cycle)
    identifier = uuid.uuid4().hex
    relative = Path("images") / f"{identifier}.png"
    target = config["runtime_dir"] / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix(".tmp")
    try:
        temporary.write_bytes(make_image(level))
        temporary.replace(target)
        reading = dict(id=identifier, device_id=config["device_id"],
                       timestamp=datetime.now(timezone.utc).isoformat(),
                       nivel_cm=level, image_path=relative.as_posix(),
                       source="synthetic", scenario=config["scenario"],
                       critical_level_cm=config["critical_level_cm"])
        alert = store.save(reading, config["hysteresis_cm"])
    except Exception:
        temporary.unlink(missing_ok=True)
        target.unlink(missing_ok=True)
        raise
    return reading, alert


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=Path(__file__).with_name("config.json"))
    parser.add_argument("--scenario", choices=["normal", "subida", "transbordamento"])
    parser.add_argument("--interval", type=float, help="Intervalo entre ciclos, em segundos")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--once", action="store_true", help="Executar uma coleta e sair")
    modes.add_argument("--status", action="store_true", help="Consultar totais locais sem coletar")
    modes.add_argument("--sync-only", action="store_true", help="Enviar até 50 pendências sem coletar")
    args = parser.parse_args()
    try:
        config = load_config(args.config)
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
            print(store.summary())
            return 0
        if args.sync_only:
            print({"enviados": synchronize(config, store), **store.summary()})
            return 0
        logging.info("Dispositivo %s | origem synthetic | cenário %s | API %s", config["device_id"], config["scenario"], config.get("api_url") or "desativada")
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
                logging.info("Nível %.1f cm | imagem %s | novo alerta: %s", reading["nivel_cm"], reading["image_path"], alert)
                logging.info("Registros enviados: %s", synchronize(config, store, budget_seconds=5, stop=stop))
                if heartbeat:
                    heartbeat.update(config, store.summary()["envios_pendentes"])
            except (OSError, sqlite3.Error):
                logging.exception("Falha no ciclo; nova tentativa após o intervalo")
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
