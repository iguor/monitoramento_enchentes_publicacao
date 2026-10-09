"""Aquisição sem interface gráfica: arquivos locais ou Picamera2 opcional."""
from io import BytesIO
from ia.inference import Segmenter


def analyze_capture(config, cycle):
    if '_segmenter' not in config:
        config['_segmenter'] = Segmenter()
    if config['source_mode'] == 'images':
        paths = sorted(p for p in config['input_dir'].iterdir() if p.suffix.lower() in ('.png', '.jpg', '.jpeg'))
        if not paths:
            raise ValueError('Pasta de entrada sem imagens PNG/JPEG')
        index = config.get('_file_index', cycle)
        config['_file_index'] = index+1
        content = paths[index % len(paths)].read_bytes()
        config['_camera_status'] = 'não utilizada (arquivos)'
    else:
        camera = None
        try:
            from picamera2 import Picamera2
            if not Picamera2.global_camera_info():
                raise RuntimeError('Nenhuma câmera CSI detectada')
            camera = Picamera2()
            camera.configure(camera.create_still_configuration(main={'size': (1280, 720), 'format': 'RGB888'}))
            camera.start()
            import time
            time.sleep(2)
            buffer = BytesIO()
            camera.capture_file(buffer, format='png')
            content = buffer.getvalue()
            config['_camera_status'] = 'online na última captura'
        except (ImportError, RuntimeError, OSError) as exc:
            config['_camera_status'] = 'offline'
            raise RuntimeError('Captura CSI indisponível: ' + str(exc)) from exc
        finally:
            if camera is not None:
                camera.close()
    return config['_segmenter'].analyze(content, config['calibration'])
