"""Conferência de uma medição da IA contra a calibração, sem dependências externas.

Usada pela API local da Pi (backend/server.py) e pela API na nuvem (api/), para as duas
recusarem exatamente os mesmos registros."""
import math
import re

from ia.calibration import validate as validate_calibration


def conferir_analise(nivel_cm, details):
    """Levanta ValueError (ou KeyError/TypeError em campos ausentes) se o nível não vier da calibração."""
    if not isinstance(details, dict) or details.get('valid') is not True:
        raise ValueError('Análise inválida')
    calibration = validate_calibration(details['calibration'])
    if not calibration['enabled'] or details['nivel_cm'] != nivel_cm:
        raise ValueError('Calibração ou nível incompatível')
    for key in ('inference_ms', 'waterline_px', 'water_fraction', 'surface_coverage'):
        value = details[key]
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
            raise ValueError('Metadado inválido')
    if not 0 <= details['waterline_px'] <= 255 or not 0 <= details['water_fraction'] <= 1 or not .6 <= details['surface_coverage'] <= 1:
        raise ValueError('Superfície inválida')
    expected = calibration['reference_level_cm'] + (calibration['reference_y']-details['waterline_px'])/calibration['pixels_per_cm']
    if abs(expected - nivel_cm) > .002:
        raise ValueError('Nível diverge da calibração')
    if not re.fullmatch(r'[a-f0-9]{64}', details.get('model_sha256', '')):
        raise ValueError('Versão do modelo inválida')
    return calibration
