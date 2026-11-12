"""Queda de tensão: `vcgencmd get_throttled` (firmware da Raspberry Pi).

Bits usados (documentação do firmware): 0 = tensão baixa agora; 16 = houve tensão baixa desde o boot.
Outros bits (1/17 frequência limitada, 2/18 throttling, 3/19 limite de temperatura) ficam no valor
bruto `throttled`. No campo a Pi roda em powerbank, então uma queda é provável na troca ou no fim da carga."""
import re
import subprocess

TENSAO_AGORA, TENSAO_DESDE_BOOT = 1 << 0, 1 << 16


def ler(executar=subprocess.run):
    """Valor inteiro do get_throttled, ou None se o vcgencmd não existir ou falhar."""
    try:
        saida = executar(['vcgencmd', 'get_throttled'], capture_output=True, text=True, timeout=2, check=True).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    achado = re.search(r'throttled=(0x[0-9a-fA-F]+)', saida or '')
    return int(achado.group(1), 16) if achado else None


def campos(valor):
    """Campos do heartbeat (opcionais na API); {} quando não há leitura."""
    if valor is None:
        return {}
    return dict(throttled=valor, tensao_baixa_agora=bool(valor & TENSAO_AGORA),
                tensao_baixa_desde_boot=bool(valor & TENSAO_DESDE_BOOT))
