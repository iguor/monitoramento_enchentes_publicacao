"""Corpo dos envios da Pi para a API na nuvem (modo sync_mode='cloud_run', fase B4).

A Pi já tem Pillow: prévia e miniatura são geradas aqui, com as mesmas funções do
sincronizador direto, e a API só valida e grava. Assim os nós do RTDB saem iguais nos dois modos."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

CAMPOS_MEDICAO = ('id', 'device_id', 'timestamp', 'nivel_cm', 'critical_level_cm', 'source', 'scenario',
                  'alert_triggered', 'analysis', 'cpu_temperature_c', 'lighting_condition')


def montar_analise(metadata, result, original_sha256=None):
    """metadata e result como analysis_store os guarda; original_sha256 do JPEG da captura, se houver."""
    from segmentation_media import gallery_thumbnail, previews
    carga = dict(metadados=dict(metadata), previa=previews(result))
    if metadata.get('acquisition') == 'camera':
        miniatura, qualidade = gallery_thumbnail(result['image_base64'])
        carga['galeria'] = dict(thumbnail_base64=miniatura, thumbnail_quality=qualidade)
    if original_sha256:
        carga['original_sha256'] = original_sha256
    return carga


def montar_medicao(metadata):
    """Medição da fila da API local (received.payload), sem máscara e sem PNG: o original vai ao bucket."""
    return {k: metadata[k] for k in CAMPOS_MEDICAO if metadata.get(k) is not None}
