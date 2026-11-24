"""Etapa 1, saídas: folha do T0, enquadramento ao longo do período e folha das quedas de correlação.

Só lê o que já está em runtime/campo/ (nenhum acesso ao Firebase). Gera em analise_campo/saidas/:
etapa1_t0.png, etapa1_enquadramento.png, etapa1_quedas.png e etapa1_amostras.csv."""
from datetime import datetime
from pathlib import Path
import matplotlib
matplotlib.use('Agg')
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from PIL import Image
from leitor import DADOS
from tempos import BRASILIA
from enquadramento import REFERENCIA, cinza, deslocamento

SAIDAS = Path(__file__).resolve().parent / 'saidas'
MINI = DADOS / 'miniaturas'
T0 = '14/11/2026 11:52:27'
CHAVES_T0 = ['13/11/2026 20:09:54', '13/11/2026 20:10:12', '13/11/2026 20:10:24', '13/11/2026 20:10:54',   # casa
             '14/11/2026 09:57:58', '14/11/2026 09:59:58', '14/11/2026 10:00:28', '14/11/2026 10:19:18',   # instalação
             '14/11/2026 11:31:57', '14/11/2026 11:39:57', '14/11/2026 11:46:57', '14/11/2026 11:50:57',
             '14/11/2026 11:51:57', T0, '14/11/2026 11:52:57', '14/11/2026 11:53:27', '14/11/2026 12:00:27']
DIA_BRILHO = 60   # brilho médio da miniatura (0–255): acima disso, luz de dia (só para a leitura do enquadramento)


def carregar():
    a = pd.read_csv(DADOS / 'etapa1_amostras.csv').assign(grupo='amostra horária')
    d = pd.read_csv(DADOS / 'etapa1_detalhe.csv')
    tudo = pd.concat([d, a[~a.id.isin(d.id)]], ignore_index=True).sort_values('timestamp_ms')
    tudo['momento'] = pd.to_datetime(tudo.timestamp_ms, unit='ms', utc=True).dt.tz_convert(BRASILIA).dt.tz_localize(None)
    ref = (MINI / f'{REFERENCIA}.jpg').read_bytes()
    tudo['desvio_cinza'] = [float(cinza((MINI / f'{n}.jpg').read_bytes()).std()) for n in tudo.id]
    # Quadro cinza do início de cada boot: cinza quase uniforme (desvio baixo), sem cena.
    tudo['quadro_inicial'] = (tudo.desvio_cinza < 8) & tudo.brilho.between(90, 170)   # cinza médio, não escuro
    dia = (tudo.brilho >= DIA_BRILHO) & ~tudo.quadro_inicial
    desloc = [deslocamento((MINI / f'{n}.jpg').read_bytes(), ref) if ok else (np.nan, np.nan) for n, ok in zip(tudo.id, dia)]
    tudo['dx_px_miniatura'], tudo['dy_px_miniatura'] = zip(*desloc)
    tudo['dia_pela_miniatura'] = dia
    return tudo


def mosaico(linhas, arquivo, titulo, colunas=6, destaque=None):
    n = len(linhas)
    fileiras = (n + colunas - 1) // colunas
    fig, eixos = plt.subplots(fileiras, colunas, figsize=(16, 9), dpi=100)
    for ax in eixos.ravel():
        ax.axis('off')
    for ax, (nome, rotulo, cor) in zip(eixos.ravel(), linhas):
        ax.imshow(Image.open(MINI / f'{nome}.jpg'))
        ax.set_title(rotulo, fontsize=9, color=cor)
        if nome == destaque:
            for lado in ax.spines.values():
                lado.set_visible(True); lado.set_color('red'); lado.set_linewidth(4)
            ax.axis('on'); ax.set_xticks([]); ax.set_yticks([])
    fig.suptitle(titulo, fontsize=16)
    fig.tight_layout()
    fig.savefig(arquivo)
    plt.close(fig)


def folha_t0(tudo):
    porhora = tudo.set_index('hora')
    linhas = [(REFERENCIA, 'REFERÊNCIA 18/11 13:50\n636ba137b1114566b446475c999e4557', 'black')]
    for chave in CHAVES_T0:
        r = porhora.loc[chave]
        fase = 'CASA' if chave.startswith('13/11') else ('T0 PROPOSTO' if chave == T0 else
                                                          ('instalação' if chave < T0 else 'depois do T0'))
        cor = 'red' if chave == T0 else ('dimgray' if fase == 'CASA' else 'black')
        linhas.append((r.id, f'{fase} · {chave[:19]}\n{r.id}\ncinza {r.corr_cinza:.2f} · bordas {r.corr_bordas:.2f}', cor))
    t0 = porhora.loc[T0].id
    mosaico(linhas, SAIDAS / 'etapa1_t0.png', 'pi-campo-01 · últimas capturas em casa, instalação e T0 proposto (Brasília)',
            destaque=t0)


def folha_quedas(tudo):
    q = tudo[tudo.grupo.str.startswith('suspeita')]
    linhas = [(r.id, f'{r.hora[:19]}\ncinza {r.corr_cinza:.2f} · bordas {r.corr_bordas:.2f} · brilho {r.brilho:.0f}', 'black')
              for r in q.itertuples()]
    mosaico(linhas, SAIDAS / 'etapa1_quedas.png', 'Quedas de correlação no período: 2 capturas antes e 2 depois de cada uma',
            colunas=5)


def grafico_enquadramento(tudo):
    campo = tudo[tudo.timestamp_ms >= tudo.set_index('hora').loc[T0].timestamp_ms]
    dia = campo[campo.dia_pela_miniatura]
    fig, (a, b) = plt.subplots(2, 1, figsize=(16, 9), dpi=100, sharex=True)
    a.plot(dia.momento, dia.corr_bordas, 'o', ms=5, label='bordas (dia)')
    a.plot(dia.momento, dia.corr_cinza, 's', ms=4, alpha=.6, label='cinza (dia)')
    noite = campo[~campo.dia_pela_miniatura & ~campo.quadro_inicial]
    a.plot(noite.momento, noite.corr_cinza, 'x', ms=5, color='gray', label='cinza (noite)')
    a.set_ylabel('correlação com a referência', fontsize=14)
    a.set_ylim(-0.6, 1.05)
    a.legend(fontsize=12, loc='lower left')
    a.grid(alpha=.3)
    b.plot(dia.momento, dia.dx_px_miniatura * 4, 'o', ms=5, label='dx')
    b.plot(dia.momento, dia.dy_px_miniatura * 4, 's', ms=4, label='dy')
    b.set_ylabel('deslocamento estimado\n(px da foto 1280 × 960)', fontsize=14)
    b.legend(fontsize=12)
    b.grid(alpha=.3)
    b.xaxis.set_major_formatter(mdates.DateFormatter('%d/%m'))
    for ax in (a, b):
        ax.tick_params(labelsize=12)
    fig.suptitle('Enquadramento depois do T0, comparado com a captura de 18/11 13:50 (amostras horárias)', fontsize=16)
    fig.tight_layout()
    fig.savefig(SAIDAS / 'etapa1_enquadramento.png')
    plt.close(fig)
    return dia


if __name__ == '__main__':
    SAIDAS.mkdir(exist_ok=True)
    tudo = carregar()
    folha_t0(tudo)
    folha_quedas(tudo)
    dia = grafico_enquadramento(tudo)
    colunas = ['id', 'hora', 'grupo', 'brilho', 'corr_cinza', 'corr_bordas', 'quadro_inicial', 'dia_pela_miniatura',
               'dx_px_miniatura', 'dy_px_miniatura']
    tudo[colunas].to_csv(SAIDAS / 'etapa1_amostras.csv', index=False, encoding='utf-8-sig')
    d = dia.assign(dx=dia.dx_px_miniatura * 4, dy=dia.dy_px_miniatura * 4)
    d['data'] = d.momento.dt.strftime('%d/%m')
    print(d.groupby('data').agg(n=('id', 'size'), dx_med=('dx', 'median'), dy_med=('dy', 'median'),
                                dx_min=('dx', 'min'), dx_max=('dx', 'max'), dy_min=('dy', 'min'), dy_max=('dy', 'max'),
                                bordas=('corr_bordas', 'median')).round(2).to_string())
    iniciais = tudo[tudo.quadro_inicial]
    print('quadros iniciais cinza:', ', '.join(iniciais.hora))
