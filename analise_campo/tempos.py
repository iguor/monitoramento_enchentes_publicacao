"""Índice de horários das capturas (galeria_tempos/pi-campo-01): lista ordenada, lacunas e contagens."""
from datetime import datetime
from zoneinfo import ZoneInfo

BRASILIA = ZoneInfo('America/Sao_Paulo')


def hora(ms):
    return datetime.fromtimestamp(ms / 1000, BRASILIA)


def texto(ms):
    return hora(ms).strftime('%d/%m/%Y %H:%M:%S')


def capturas(leitor):
    """[(timestamp_ms, id)] do mais antigo ao mais novo."""
    from leitor import DISPOSITIVO
    bruto = leitor.get(f'galeria_tempos/{DISPOSITIVO}') or {}
    return sorted((int(ts), nome) for nome, ts in bruto.items() if isinstance(ts, (int, float)) and not isinstance(ts, bool))


def lacunas(itens, minimo_s=300):
    """[(id antes, ms antes, id depois, ms depois, duração s)] com intervalo maior que minimo_s."""
    saida = []
    for (a, na), (b, nb) in zip(itens, itens[1:]):
        if (b - a) / 1000 > minimo_s:
            saida.append((na, a, nb, b, (b - a) / 1000))
    return saida


if __name__ == '__main__':
    import collections
    from leitor import Leitor
    leitor = Leitor()
    itens = capturas(leitor)
    print(f'capturas: {len(itens)} · primeira {texto(itens[0][0])} · última {texto(itens[-1][0])} · lidos {leitor.total_bytes} B')
    por_dia = collections.Counter(hora(ts).strftime('%d/%m') for ts, _ in itens)
    print('por dia:', dict(por_dia))
    print('lacunas > 5 min:')
    for na, a, nb, b, d in lacunas(itens):
        print(f'  {texto(a)} -> {texto(b)}  ({d/60:.1f} min)  {na} -> {nb}')
