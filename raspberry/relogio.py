"""Hora no boot: a Raspberry Pi não tem relógio de hardware (RTC).

No boot sem internet, o systemd-timesyncd parte do último horário salvo (mtime de
/var/lib/systemd/timesync/clock), que pode estar minutos ou horas atrasado. Em 10/11/2026 23:20 o
journal do boot começou em 23:15:56 e o acerto veio 38 s depois do boot (ia/ALTERACOES_2026-10-16.md).

Regra do coletor (versão simples): só na primeira captura depois que o processo inicia, esperar até
ESPERA_BOOT_S pelo acerto; se não vier, capturar assim mesmo com horario_confiavel=False. A agenda de
120 s não muda fora dessa primeira espera."""
from pathlib import Path
import subprocess
import time

MARCA = Path('/run/systemd/timesync/synchronized')   # criada pelo timesyncd ao sincronizar (systemd >= 239)
ESPERA_BOOT_S = 90


def sincronizado(marca=MARCA, executar=subprocess.run):
    """True/False; None se não houver como saber (ex.: Windows, sem timedatectl)."""
    try:
        if marca.exists():
            return True
    except OSError:
        pass
    try:
        saida = executar(['timedatectl', 'show', '-p', 'NTPSynchronized', '--value'],
                         capture_output=True, text=True, timeout=2, check=True).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None
    return {'yes': True, 'no': False}.get(saida)


def aguardar(stop, limite_s=ESPERA_BOOT_S, consultar=sincronizado, monotonico=time.monotonic, passo_s=2):
    """Espera o acerto de hora por até limite_s. Devolve (sincronizado, segundos esperados).

    None (não dá para saber) não espera: em máquinas sem systemd o coletor segue como antes."""
    inicio = monotonico()
    estado = consultar()
    while estado is False and not stop.is_set():
        restante = limite_s - (monotonico() - inicio)
        if restante <= 0:
            break
        stop.wait(min(passo_s, restante))
        estado = consultar()
    return estado, round(monotonico() - inicio, 1)
