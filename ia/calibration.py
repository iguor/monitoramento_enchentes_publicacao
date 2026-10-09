"""Contrato de calibração no plano de análise 256 x 256, sem dependências externas."""
import math

DEFAULT = dict(enabled=False, pixels_per_cm=2.5, reference_y=220.0,
               reference_level_cm=0.0, roi=[64, 16, 192, 240], min_confidence=0.55)


def validate(value):
    if not isinstance(value, dict) or set(value) != set(DEFAULT):
        raise ValueError("Calibração incompleta")
    if type(value['enabled']) is not bool:
        raise ValueError("Confirmação de calibração inválida")
    for key, low, high in [('pixels_per_cm', 0.001, 10000), ('reference_y', 0, 255),
                           ('reference_level_cm', 0, 100000), ('min_confidence', 0.25, 1)]:
        number = value[key]
        if isinstance(number, bool) or not isinstance(number, (int, float)) or not math.isfinite(number) or not low <= number <= high:
            raise ValueError('Valor inválido: ' + key)
    roi = value['roi']
    if not isinstance(roi, list) or len(roi) != 4 or any(type(n) is not int for n in roi):
        raise ValueError('ROI deve conter quatro coordenadas inteiras')
    x1, y1, x2, y2 = roi
    if not (0 <= x1 < x2 <= 256 and 0 <= y1 < y2 <= 256 and x2-x1 >= 8 and y2-y1 >= 8):
        raise ValueError('ROI inválida no plano 256 x 256')
    return dict(value, roi=list(roi))
