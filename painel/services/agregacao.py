"""Gráficos de períodos longos: cada captura até 3 dias, média por hora até 31 dias e média por dia acima disso.

Sem Streamlit, para testar sem a interface. A tabela e o CSV continuam com todas as capturas; só o gráfico agrega."""
import math

DIA_MS = 24 * 3600 * 1000
ROTULOS = {None: 'cada captura', 'h': 'média por hora', 'D': 'média por dia'}


def regra(inicio_ms, fim_ms):
    """None (cada captura), 'h' (por hora) ou 'D' (por dia), pela duração do período."""
    dias = (fim_ms - inicio_ms) / DIA_MS
    if dias <= 3:
        return None
    return 'h' if dias <= 31 else 'D'


def agregar(frame, regra_):
    """frame indexado pelo horário (Brasília, sem fuso) e só com colunas numéricas. Médias por intervalo;
    intervalos sem captura saem (o gráfico liga os pontos vizinhos)."""
    if regra_ is None or frame.empty:
        return frame
    return frame.resample(regra_).mean().dropna(how='all')


def pagina(total, tamanho, escolhida):
    """(número de páginas, página válida, início, fim) para fatiar uma tabela; páginas a partir de 1."""
    paginas = max(1, math.ceil(total / tamanho))
    atual = min(max(1, int(escolhida or 1)), paginas)
    return paginas, atual, (atual - 1) * tamanho, min(total, atual * tamanho)
