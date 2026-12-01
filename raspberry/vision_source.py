"""Aquisição sem interface gráfica: arquivos locais ou webcam USB via Picamera2."""
from io import BytesIO
from datetime import datetime,timezone
import hashlib
import json
import logging
import os
from pathlib import Path
import subprocess
import time
from ia.inference import Segmenter

# Nomes legíveis das câmeras conhecidas; outras usam o 'Model' informado pelo Picamera2.
KNOWN_CAMERAS = {'046d:0825': 'Webcam USB Logitech C270'}
JPEG_QUALITY = 95


def camera_name(model):
    for key, name in KNOWN_CAMERAS.items():
        if key in model:
            return name
    return model


def find_camera(model):
    """Devolve (índice, info) da primeira câmera cujo 'Model' contém o texto pedido."""
    from picamera2 import Picamera2
    for position, info in enumerate(Picamera2.global_camera_info()):
        if model in str(info.get('Model', '')):
            return info.get('Num', position), info
    return None, None


def camera_available(config=None):
    try:
        return find_camera((config or {}).get('camera_model', '046d:0825'))[1] is not None
    except (ImportError, RuntimeError, OSError):
        return False


def ntp_synchronized():
    """True/False conforme o timedatectl; None se não for possível consultar."""
    try:
        output = subprocess.run(['timedatectl', 'show', '-p', 'NTPSynchronized', '--value'],
                                capture_output=True, text=True, timeout=2, check=True).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None
    return {'yes': True, 'no': False}.get(output)


def fsync_dir(path):
    """fsync de uma pasta (a entrada de um arquivo novo ou renomeado só é durável assim). No Windows não há
    como abrir uma pasta para fsync; lá a função não faz nada."""
    if os.name != 'posix':
        return
    descriptor = os.open(path, os.O_RDONLY | getattr(os, 'O_DIRECTORY', 0))
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def save_original(content, folder, identifier, moment):
    """Grava o original de forma atômica e durável; devolve o caminho relativo a partir de 'originais'.

    Ordem: dados no temporário + fsync do arquivo; fsync da pasta (entrada do temporário); rename; fsync da
    pasta (entrada final). Sem isso, um corte de energia logo depois da captura deixava o JPEG com 0 bytes
    (11/11/2026 06:38:09 e 08/11/2026 00:23:11): o rename chegava ao cartão antes dos dados.
    Pasta do dia nova: fsync também da pasta 'originais', que ganhou a entrada dela."""
    day = moment.strftime('%Y-%m-%d')
    target = Path(folder) / day / f'{identifier}.jpg'
    new_day = not target.parent.exists()
    target.parent.mkdir(parents=True, exist_ok=True)
    if new_day:
        fsync_dir(target.parent.parent)
    temporary = target.with_suffix('.jpg.tmp')
    try:
        with open(temporary, 'wb') as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        fsync_dir(target.parent)
        temporary.replace(target)
        fsync_dir(target.parent)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise
    return f'originais/{day}/{identifier}.jpg'


def frame_brightness(frame):
    from PIL import ImageStat
    return float(ImageStat.Stat(frame.reduce(8).convert('L')).mean[0])


def stable_frame(camera, minimum=3, maximum=10, tolerance=0.03):
    """Lê quadros seguidos e devolve o primeiro estável.

    O 1º quadro da C270 após o start sai antes do ajuste de exposição e balanço de branco
    (mais escuro e esverdeado) e pode ficar retido no buffer; por isso descarta pelo menos
    minimum-1 quadros e aceita quando o brilho varia até 'tolerance' em relação ao anterior."""
    levels = []
    frame = None
    for _ in range(maximum):
        frame = camera.capture_image('main')
        levels.append(frame_brightness(frame))
        if len(levels) >= minimum and abs(levels[-1]-levels[-2]) <= tolerance*max(levels[-2], 1):
            return frame, dict(frames_discarded=len(levels)-1, stabilized=True,
                               frame_brightness=[round(v, 1) for v in levels])
    return frame, dict(frames_discarded=len(levels)-1, stabilized=False,
                       frame_brightness=[round(v, 1) for v in levels])


def capture_camera(config, identifier):
    """Captura um quadro, grava o original e devolve (bytes JPEG, metadados da captura)."""
    camera = None
    try:
        from picamera2 import Picamera2
        index, info = find_camera(config['camera_model'])
        if info is None:
            raise RuntimeError(f"câmera não encontrada (camera_model={config['camera_model']})")
        camera = Picamera2(index)
        size = tuple(config['capture_size'])
        camera.configure(camera.create_still_configuration(main={'size': size, 'format': 'RGB888'}))
        camera.start()
        time.sleep(2)  # estabilização da exposição automática
        start = time.perf_counter()
        frame, stabilization = stable_frame(camera)
        moment = datetime.now(timezone.utc)
        capture_ms = (time.perf_counter()-start)*1000
    except (ImportError, RuntimeError, OSError) as exc:
        raise RuntimeError('Captura da câmera indisponível: ' + str(exc)) from exc
    finally:
        if camera is not None:
            camera.close()
    start = time.perf_counter()
    buffer = BytesIO()
    # 4:4:4 evita perder resolução de cor (vermelho/azul) na compressão.
    frame.convert('RGB').save(buffer, format='JPEG', quality=JPEG_QUALITY, subsampling=0)
    content = buffer.getvalue()
    relative = save_original(content, config['originals_dir'], identifier, moment)
    save_ms = (time.perf_counter()-start)*1000
    model = str(info.get('Model', ''))
    metadata = dict(camera_model=model, camera_id=str(info.get('Id', '')), camera_name=camera_name(model),
                    captured_at_utc=moment.isoformat(), ntp_synchronized=ntp_synchronized(),
                    resolution=list(frame.size), original_path=relative,
                    original_sha256=hashlib.sha256(content).hexdigest(), original_bytes=len(content),
                    original_format='JPEG', jpeg_quality=JPEG_QUALITY,
                    capture_ms=round(capture_ms, 2), save_ms=round(save_ms, 2), **stabilization)
    if not stabilization['stabilized']:
        logging.warning('Quadro não estabilizou em %s leituras; brilhos %s', len(stabilization['frame_brightness']),
                        stabilization['frame_brightness'])
    return content, metadata


class ModelUnavailable(RuntimeError):
    """O modelo configurado não carregou (SHA, contrato ou tensores). Nunca há troca automática de modelo."""


def load_segmenter(config):
    """Carrega o modelo de config['model'] uma vez; se falhar, registra model_error e tenta de novo no próximo ciclo."""
    if '_segmenter' in config:
        return config['_segmenter']
    from ia import inference
    model = config.get('model') or inference.MODEL
    try:
        config['_segmenter'] = Segmenter(model)
    except (ValueError, RuntimeError, OSError) as exc:
        config['_model_error'] = f'{Path(model).name}: {exc}'[:300]
        raise ModelUnavailable('Modelo indisponível; captura guardada sem análise: ' + config['_model_error']) from exc
    config['_model_error'] = ''
    return config['_segmenter']


def save_unanalyzed(config, capture, identifier, kind, reason):
    """Marca a captura sem análise com <id>.sem_analise.json ao lado do original (gravação atômica)."""
    target = Path(config['originals_dir']) / capture['original_path'].split('/', 1)[1]
    target = target.with_name(f'{identifier}.sem_analise.json')
    temporary = target.with_name(target.name + '.tmp')
    temporary.write_text(json.dumps(dict(id=identifier, tipo=kind, motivo=str(reason)[:500],
                                         registrado_utc=datetime.now(timezone.utc).isoformat(),
                                         model=str(config.get('model') or ''), capture=capture),
                                    ensure_ascii=False, indent=2), encoding='utf-8')
    temporary.replace(target)


def analyze_capture(config, cycle, identifier=None):
    mode = config['source_mode']
    if mode == 'auto':
        mode = 'camera' if camera_available(config) else 'images'
    config['_acquisition'] = mode
    config.pop('_capture_timestamp',None)
    capture = None
    if mode == 'images':
        paths = sorted(p for p in config['input_dir'].iterdir() if p.suffix.lower() in ('.png', '.jpg', '.jpeg'))
        if not paths:
            raise ValueError('Pasta de entrada sem imagens PNG/JPEG')
        index = config.get('_file_index', cycle)
        config['_file_index'] = index+1
        content = paths[index % len(paths)].read_bytes()
        config['_source_name'] = 'Imagem de teste: ' + paths[index % len(paths)].name
        config['_camera_status'] = 'não detectada; reprodução de testes' if config['source_mode'] == 'auto' else 'não utilizada (arquivos)'
    else:
        # Modo câmera: nunca recorre às imagens de teste.
        try:
            content, capture = capture_camera(config, identifier)
        except RuntimeError as exc:
            config['_camera_failures'] = config.get('_camera_failures', 0) + 1
            # Item 5: contador acumulado desde o início do coletor e a última falha, que NÃO voltam a zero no
            # sucesso. O sincronizador compara o total e gera camera_falha mesmo se a câmera voltar antes do
            # próximo heartbeat (a falha de 10/11 12:14 não chegou à nuvem).
            config['_camera_failures_total'] = config.get('_camera_failures_total', 0) + 1
            config['_camera_last_failure_at'] = datetime.now(timezone.utc).isoformat()
            config['_camera_last_failure_error'] = str(exc)[:300]
            config['_camera_status'] = 'offline'
            config['_camera_last_error'] = str(exc)[:300]
            logging.error('Falha da câmera (%s seguida(s)); nenhuma análise criada: %s', config['_camera_failures'], exc)
            raise
        config['_camera_failures'] = 0
        config['_camera_last_error'] = ''
        config['_camera_status'] = 'online na última captura'
        config['_capture_timestamp'] = capture['captured_at_utc']
        config['_source_name'] = capture['camera_name']
    # A captura vem antes do modelo: com o modelo indisponível o original continua sendo guardado.
    try:
        segmenter = load_segmenter(config)
    except ModelUnavailable as exc:
        if capture:
            save_unanalyzed(config, capture, identifier, 'modelo_indisponivel', config['_model_error'])
            logging.error('Captura %s guardada sem análise (%s): %s', identifier, capture['original_path'], config['_model_error'])
        raise
    try:
        output = segmenter.analyze(content, config['calibration'])
    except Exception as exc:
        if capture:
            save_unanalyzed(config, capture, identifier, 'falha_analise', exc)
            logging.error('Análise %s falhou; original mantido em %s: %s', identifier, capture['original_path'], exc)
        raise
    if capture:
        capture['inference_ms'] = output['analysis'].get('inference_ms')
        output['capture'] = capture
    return output
