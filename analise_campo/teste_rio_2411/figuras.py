"""Figuras e números do teste de 24/11/2026 para os slides (1600 × 900, fonte grande, pouco texto).

Rodar com .venv-analise depois de leitura.py e reprocessar.py. Só lê runtime/campo_2411/ e
saidas/capturas_2411.csv; gera r1..r5 e numeros_2411.json em saidas/."""
from io import BytesIO
import json
import matplotlib
matplotlib.use('Agg')
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from PIL import Image
from comum import DADOS, JANELAS, POSICOES, SAIDAS, BRASILIA
from segmentation_media import COLORS, layers

CORES = {'P1': '#1f77b4', 'P2': '#ff7f0e', 'P3': '#2ca02c', 'P4a': '#d62728', 'P4b': '#9467bd', 'Pote': '#7f7f7f'}
plt.rcParams.update({'font.size': 18, 'axes.titlesize': 22, 'axes.labelsize': 20, 'xtick.labelsize': 17,
                     'ytick.labelsize': 17, 'legend.fontsize': 16, 'figure.dpi': 100})
REP = DADOS / 'reprocessado'


def carregar():
    d = pd.read_csv(SAIDAS / 'capturas_2411.csv')
    r = json.loads((REP / 'reprocessado.json').read_text(encoding='utf-8'))
    d['agua_pc'] = d.id.map(lambda i: r[i]['water_fraction'])
    d['camadas'] = d.id.map(lambda i: r[i]['camadas_pct'])
    d['sha_pc'] = d.id.map(lambda i: r[i]['model_sha256'])
    d['momento'] = pd.to_datetime(d.timestamp_ms, unit='ms', utc=True).dt.tz_convert(BRASILIA).dt.tz_localize(None)
    d['agua_pct'] = d.water_fraction * 100
    return d


def mediana(g):
    """Captura com a % de água mais perto da mediana da janela (a primeira, em empate)."""
    alvo = g.water_fraction.median()
    return g.iloc[(g.water_fraction - alvo).abs().argsort().iloc[0]]


def original(nome):
    imagem = Image.open(DADOS / 'originais' / f'{nome}.jpg').convert('RGB')
    imagem.thumbnail((480, 360))
    return imagem


def mascara(nome):
    return (REP / f'{nome}_mascara.png').read_bytes()


def mostrar(ax, imagem, titulo=None):
    # Máscaras no plano 256 × 256 mostradas em 4:3, como a foto (o plano é a foto inteira redimensionada).
    ax.imshow(imagem, aspect='auto', interpolation='nearest')
    ax.set_xticks([]); ax.set_yticks([])
    for lado in ax.spines.values():
        lado.set_visible(False)
    if titulo:
        ax.set_title(titulo, fontsize=17)


def linha_de_mascaras(eixos, c, rotulos=True):
    conteudo = mascara(c.id)
    mostrar(eixos[0], original(c.id), 'Original' if rotulos else None)
    mostrar(eixos[1], Image.open(BytesIO(conteudo)).convert('RGB'), 'Todas as classes' if rotulos else None)
    rgb = np.asarray(Image.open(BytesIO(conteudo)).convert('RGB'))
    for ax, (nome, _, pct), cor in zip(eixos[2:], layers(conteudo), COLORS):
        # Camada na cor da classe sobre fundo branco (o Fundo é preto e sumiria num fundo preto).
        vista = np.full_like(rgb, 255)
        vista[(rgb == cor).all(axis=-1)] = cor
        mostrar(ax, Image.fromarray(vista))
        for lado in ax.spines.values():
            lado.set_visible(True); lado.set_color('#bbbbbb')
        ax.set_title((f'{nome}\n' if rotulos else '') + f'{pct:.1f}%', fontsize=17)


def r1(d):
    fig, eixos = plt.subplots(len(POSICOES), 6, figsize=(16, 9), gridspec_kw=dict(wspace=.05, hspace=.35))
    for k, (linha, p) in enumerate(zip(eixos, POSICOES)):
        c = mediana(d[d.janela == p])
        linha_de_mascaras(linha, c, rotulos=(k == 0))
        linha[0].set_ylabel(f'{p}\n{c.momento:%H:%M}', fontsize=18, rotation=0, ha='right', va='center', labelpad=12)
    fig.subplots_adjust(left=.09, right=.99, top=.9, bottom=.02)
    fig.savefig(SAIDAS / 'r1_posicoes.png')
    plt.close(fig)


def r2(d):
    fig, ax = plt.subplots(figsize=(16, 9))
    for sigla, descricao, *_ in JANELAS:
        g = d[d.janela == sigla]
        ax.plot(g.momento, g.agua_pct, 'o-', ms=8, lw=1.5, color=CORES[sigla])
        ax.annotate(sigla, (g.momento.iloc[len(g) // 2], g.agua_pct.max()), xytext=(0, 12), textcoords='offset points',
                    ha='center', fontsize=20, color=CORES[sigla], weight='bold')
    ax.set_ylim(0, 105)
    ax.set_ylabel('água na imagem (%)')
    ax.set_xlabel('24/11/2026 (horário de Brasília)')
    ax.xaxis.set_major_formatter(mdates.DateFormatter('%H:%M'))
    ax.grid(alpha=.3)
    ax.text(.01, .02, 'área classificada como água, não é nível', transform=ax.transAxes, fontsize=15, color='dimgray')
    fig.tight_layout()
    fig.savefig(SAIDAS / 'r2_agua_no_tempo.png')
    plt.close(fig)


def r3(d):
    fig, ax = plt.subplots(figsize=(16, 9))
    for x, p in enumerate(POSICOES):
        g = d[d.janela == p].agua_pct
        ax.vlines(x, g.min(), g.max(), color=CORES[p], lw=6, alpha=.35)
        ax.scatter(np.full(len(g), x) + np.random.default_rng(x).uniform(-.12, .12, len(g)), g, s=40, color=CORES[p], alpha=.8)
        ax.plot(x, g.median(), 'D', ms=16, color='black')
        ax.annotate(f'{g.median():.1f}%', (x, g.median()), xytext=(22, -6), textcoords='offset points', fontsize=19, weight='bold')
    ax.set_xticks(range(len(POSICOES)), [f'{p}\n(n={int((d.janela == p).sum())})' for p in POSICOES])
    ax.set_xlim(-.6, len(POSICOES) - .4)
    ax.set_ylim(0, 100)
    ax.set_ylabel('água na imagem (%)')
    ax.grid(axis='y', alpha=.3)
    ax.text(.01, .97, '◆ mediana · barra: mín. a máx.', transform=ax.transAxes, fontsize=16, va='top')
    fig.tight_layout()
    fig.savefig(SAIDAS / 'r3_agua_por_posicao.png')
    plt.close(fig)


def r4(d):
    c = mediana(d[d.janela == 'Pote'])
    fig, eixos = plt.subplots(2, 3, figsize=(16, 9), gridspec_kw=dict(wspace=.06, hspace=.25))
    linha_de_mascaras(eixos.ravel(), c)
    fig.subplots_adjust(left=.02, right=.98, top=.93, bottom=.02)
    fig.savefig(SAIDAS / 'r4_pote.png')
    plt.close(fig)
    return c


def r5(d):
    ordem = POSICOES + ['Pote']
    motivos = [('desfocada ou sem textura', '#8c564b'), ('saturada', '#f2b134')]
    fig, (a, b) = plt.subplots(1, 2, figsize=(16, 9), gridspec_kw=dict(width_ratios=[1.3, 1]))
    base = np.zeros(len(ordem))
    for motivo, cor in motivos:
        pct = np.array([100 * ((d.janela == p) & (d.motivo == motivo)).sum() / (d.janela == p).sum() for p in ordem])
        a.bar(ordem, pct, bottom=base, color=cor, label=motivo)
        base += pct
    for x, v in enumerate(base):
        a.text(x, v + 2, f'{v:.0f}%', ha='center', fontsize=17)
    a.set_ylim(0, 112)
    a.set_ylabel('marcadas como inadequadas (%)')
    a.legend(loc='upper center', bbox_to_anchor=(.5, -.08), ncol=1, fontsize=15)
    a.grid(axis='y', alpha=.3)
    for x, p in enumerate(ordem):
        g = d[d.janela == p]
        b.scatter(g.laplaciano, g.saturacao_pct, s=60, color=CORES[p], label=p, alpha=.85)
    b.set_xscale('log')
    b.axhline(5, color='black', ls='--', lw=1.5)
    b.axvline(50, color='black', ls=':', lw=1.5)
    b.text(1.6, 5.5, 'limite de saturação (5%)', fontsize=14)
    b.text(55, 18, 'nitidez mínima (50)', fontsize=14)
    b.set_xlabel('nitidez (variância do laplaciano, log)')
    b.set_ylabel('pixels saturados (%)')
    b.legend(fontsize=14, loc='upper left')
    b.grid(alpha=.3)
    fig.tight_layout()
    fig.savefig(SAIDAS / 'r5_qualidade.png')
    plt.close(fig)


def numeros(d, pote):
    linhas = []
    for sigla, descricao, inicio, fim in JANELAS:
        g = d[d.janela == sigla]
        linhas.append(dict(janela=sigla, descricao=descricao, inicio=f'{inicio:%H:%M:%S}', fim=f'{fim:%H:%M:%S}', capturas=len(g),
                           intervalo_mediano_s=round(float(g.timestamp_ms.diff().median() / 1000), 1),
                           agua_min=round(float(g.agua_pct.min()), 1), agua_mediana=round(float(g.agua_pct.median()), 1),
                           agua_max=round(float(g.agua_pct.max()), 1), inadequadas=int(g.imagem_inadequada.sum()),
                           motivos=g[g.imagem_inadequada].motivo.value_counts().to_dict(),
                           inferencia_mediana_ms=round(float(g.inference_ms.median())), latencia_mediana_s=round(float(g.latencia_s.median()), 1),
                           brilho_mediano=round(float(g.brilho.median()), 1), saturacao_mediana_pct=round(float(g.saturacao_pct.median()), 2),
                           captura_mediana=dict(id=mediana(g).id, hora=f'{mediana(g).momento:%H:%M:%S}', camadas=mediana(g).camadas)))
    dif = (d.agua_pc - d.water_fraction).abs() * 100
    leitura = json.loads((DADOS / 'leitura_2411.json').read_text(encoding='utf-8'))
    n = dict(janelas=linhas, total_nas_janelas=len(d), fora_das_janelas=leitura['fora_das_janelas'],
             analises_no_dia=leitura['analises_no_dia'], primeira=leitura['primeira'], ultima=leitura['ultima'],
             diferenca_max_pp=float(dif.max()), mesmo_modelo=bool((d.sha_pc.str[:16] == '9f70282ac01183f0').all()),
             horario_confiavel=d.horario_confiavel.value_counts().to_dict(), calibrated=d.calibrated.value_counts().to_dict(),
             nivel_cm_presente=bool(d.nivel_cm.notna().any()), pote=dict(id=pote.id, hora=f'{pote.momento:%H:%M:%S}', camadas=pote.camadas),
             configuracao=json.loads((DADOS / 'configuracao_2411.json').read_text(encoding='utf-8')),
             eventos=json.loads((DADOS / 'eventos_2411.json').read_text(encoding='utf-8')))
    (SAIDAS / 'numeros_2411.json').write_text(json.dumps(n, ensure_ascii=False, indent=1, default=str), encoding='utf-8')
    return n


if __name__ == '__main__':
    d = carregar()
    r1(d)
    r2(d)
    r3(d)
    pote = r4(d)
    r5(d)
    n = numeros(d, pote)
    print(pd.DataFrame(n['janelas']).drop(columns=['captura_mediana', 'descricao']).to_string(index=False))
    print('dif max (pp):', n['diferenca_max_pp'], '· mesmo modelo:', n['mesmo_modelo'], '· nivel_cm:', n['nivel_cm_presente'])
    print('pote:', n['pote'])
    print('eventos:', json.dumps(n['eventos'], ensure_ascii=False)[:600])
