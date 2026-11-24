"""Etapas 2 e 3: estatísticas do campo (pi-campo-01) e saídas para a apresentação.

Só usa o que já está em runtime/campo/ (analises.json, eventos.json e o índice galeria_tempos em cache);
nenhum acesso ao Firebase. Gera em analise_campo/saidas/: capturas.csv, lacunas.csv, os gráficos
g1..g5 (1600 × 900) e numeros.json (lido pelo resumo).

Critérios (descritos também no resumo):
- Campo: do T0 (14/11/2026 11:52:27) à última captura (21/11/2026 17:36:19). A instalação (14/11 09:57:58 a
  11:51:57) aparece só como contexto.
- Intervalo vigente: o da configuração aplicada pela Pi (eventos config_aplicada): 30 s até 12:16:47 de 14/11 e
  120 s depois. Esperadas por trecho = duração ÷ intervalo + 1.
- Dia e noite: brilho médio da imagem inteira calculado pela Pi (quality.brightness_mean, 0–255); noite < 60. A
  distribuição tem dois grupos (noite iluminada por luz artificial, ~20–40; dia, ~120–160) e o vale entre 40 e
  120 tem poucas capturas (amanhecer e anoitecer).
- Envio pela fila: latência (recebido_em_ms − timestamp_ms) maior que 300 s; os demais são envios normais."""
from datetime import datetime
import json
from pathlib import Path
import matplotlib
matplotlib.use('Agg')
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from leitor import DADOS, Leitor
from tempos import BRASILIA, capturas, lacunas

SAIDAS = Path(__file__).resolve().parent / 'saidas'
T0_ID = '3fdeee14a1514f69929a52b1a4cddcc5'
INSTALACAO = (datetime(2026, 11, 14, 9, 57, 58, tzinfo=BRASILIA), datetime(2026, 11, 14, 11, 51, 57, tzinfo=BRASILIA))
NOITE_BRILHO = 60
FILA_S = 300
LACUNA_S = 300
plt.rcParams.update({'font.size': 16, 'axes.titlesize': 22, 'axes.labelsize': 18, 'xtick.labelsize': 15,
                     'ytick.labelsize': 15, 'legend.fontsize': 15, 'figure.dpi': 100})


def ms(momento):
    return int(momento.timestamp() * 1000)


def local(serie_ms):
    return pd.to_datetime(serie_ms, unit='ms', utc=True).dt.tz_convert(BRASILIA).dt.tz_localize(None)


def carregar():
    bruto = json.loads((DADOS / 'analises.json').read_text(encoding='utf-8'))
    linhas = []
    for nome, v in bruto.items():
        q, c = v.get('quality') or {}, v.get('capture') or {}
        linhas.append(dict(id=nome, timestamp_ms=int(v['timestamp_ms']), recebido_em_ms=v.get('recebido_em_ms'),
                           water_fraction=v.get('water_fraction'), inference_ms=v.get('inference_ms'),
                           brilho=q.get('brightness_mean'), laplaciano=q.get('laplacian_var'),
                           saturacao_pct=q.get('saturated_pct'), imagem_inadequada=q.get('imagem_inadequada'),
                           motivo=q.get('motivo') or '', horario_confiavel=v.get('horario_confiavel'),
                           original_bytes=c.get('original_bytes'), quadros_brilho=c.get('frame_brightness'),
                           aquisicao=v.get('acquisition')))
    d = pd.DataFrame(linhas).sort_values('timestamp_ms').reset_index(drop=True)
    d['momento'] = local(d.timestamp_ms)
    d['latencia_s'] = (d.recebido_em_ms - d.timestamp_ms) / 1000
    d['periodo'] = np.where(d.brilho < NOITE_BRILHO, 'noite', 'dia')
    eventos = json.loads((DADOS / 'eventos.json').read_text(encoding='utf-8'))
    ev = pd.DataFrame([dict(v, id=v.get('id', k)) for k, v in eventos.items()]).sort_values('timestamp_ms').reset_index(drop=True)
    ev['momento'] = local(ev.timestamp_ms)
    return d, ev


def trechos_de_intervalo(ev, t0_ms, fim_ms):
    """[(início, fim, intervalo_s)] pelo último config_aplicada antes de cada trecho."""
    cfg = ev[ev.tipo == 'config_aplicada']
    mudancas = [(int(r.timestamp_ms), float(r.detalhes['interval_seconds'])) for r in cfg.itertuples()]
    vigente = [s for t, s in mudancas if t <= t0_ms][-1]
    trechos, inicio = [], t0_ms
    for t, s in mudancas:
        if t0_ms < t < fim_ms and s != vigente:
            trechos.append((inicio, t, vigente))
            inicio, vigente = t, s
    trechos.append((inicio, fim_ms, vigente))
    return trechos


def faixas_de_noite(c):
    """Intervalos contínuos (pela ordem das capturas) classificados como noite, para sombrear os gráficos."""
    faixas, inicio, anterior = [], None, None
    for momento, periodo in zip(c.momento, c.periodo):
        if periodo == 'noite' and inicio is None:
            inicio = momento
        if periodo == 'dia' and inicio is not None:
            faixas.append((inicio, anterior))
            inicio = None
        anterior = momento
    if inicio is not None:
        faixas.append((inicio, anterior))
    return [(a, b) for a, b in faixas if (b - a).total_seconds() > 1800]   # ignora oscilações curtas


def sombrear(ax, faixas, rotulo=True):
    for k, (a, b) in enumerate(faixas):
        ax.axvspan(a, b, color='#1f2a44', alpha=.12, lw=0, label='noite (brilho < 60)' if rotulo and k == 0 else None)


def eixo_datas(ax):
    ax.xaxis.set_major_locator(mdates.DayLocator())
    ax.xaxis.set_major_formatter(mdates.DateFormatter('%d/%m'))
    ax.xaxis.set_minor_locator(mdates.HourLocator(byhour=[6, 12, 18]))
    ax.grid(alpha=.3)


def salvar(fig, nome):
    fig.tight_layout()
    fig.savefig(SAIDAS / nome)
    plt.close(fig)


def main():
    SAIDAS.mkdir(exist_ok=True)
    d, ev = carregar()
    from leitor import DISPOSITIVO
    import hashlib
    arquivo = DADOS / 'cache' / (hashlib.sha256(f'galeria_tempos/{DISPOSITIVO}|get'.encode()).hexdigest()[:20] + '.json')
    tempos = sorted((int(ts), n) for n, ts in json.loads(arquivo.read_text(encoding='utf-8'))['valor'].items())
    t0 = int(d.loc[d.id == T0_ID, 'timestamp_ms'].iloc[0])
    fim = int(d.timestamp_ms.max())
    c = d[d.timestamp_ms >= t0].reset_index(drop=True)
    inst = d[(d.timestamp_ms >= ms(INSTALACAO[0])) & (d.timestamp_ms < t0)]
    n = {}
    n['t0'], n['fim'] = c.momento.iloc[0].strftime('%d/%m/%Y %H:%M:%S'), c.momento.iloc[-1].strftime('%d/%m/%Y %H:%M:%S')
    n['duracao_h'] = round((fim - t0) / 3_600_000, 2)
    n['capturas'] = len(c)
    tempos_campo = [x for x in tempos if t0 <= x[0] <= fim]
    n['capturas_galeria'] = len(tempos_campo)
    n['so_na_galeria'] = sorted(set(nm for _, nm in tempos_campo) - set(c.id))
    n['so_em_analises'] = sorted(set(c.id) - set(nm for _, nm in tempos_campo))
    n['instalacao'] = dict(capturas=len(inst), inicio=inst.momento.iloc[0].strftime('%d/%m %H:%M:%S'),
                           fim=inst.momento.iloc[-1].strftime('%d/%m %H:%M:%S'))

    # ---- disponibilidade por trecho de intervalo
    trechos = []
    for a, b, s in trechos_de_intervalo(ev, t0, fim):
        feitas = int(((c.timestamp_ms >= a) & (c.timestamp_ms < b if b < fim else c.timestamp_ms <= b)).sum())
        esperadas = int((b - a) / 1000 // s) + (1 if b == fim else 0)
        trechos.append(dict(inicio=local(pd.Series([a])).iloc[0].strftime('%d/%m %H:%M:%S'),
                            fim=local(pd.Series([b])).iloc[0].strftime('%d/%m %H:%M:%S'), intervalo_s=s,
                            esperadas=esperadas, feitas=feitas))
    n['trechos'] = trechos
    esperadas, feitas = sum(t['esperadas'] for t in trechos), sum(t['feitas'] for t in trechos)
    n['disponibilidade_pct'] = round(100 * feitas / esperadas, 2)
    dt = c.timestamp_ms.diff() / 1000
    n['intervalos_120s'] = dict(dt[c.timestamp_ms > ms(datetime(2026, 11, 14, 12, 20, tzinfo=BRASILIA))].round()
                                .value_counts().sort_index().astype(int).items())
    perdidas = [(c.momento[i - 1], c.momento[i], v) for i, v in dt.items() if 200 < v <= LACUNA_S]
    n['capturas_perdidas_isoladas'] = [(a.strftime('%d/%m %H:%M:%S'), b.strftime('%d/%m %H:%M:%S'), round(v)) for a, b, v in perdidas]

    # ---- lacunas > 5 min (pelas análises e pelo índice da galeria)
    lac = []
    for na, a, nb, b, dur in lacunas(tempos_campo, LACUNA_S):
        lac.append(dict(inicio=datetime.fromtimestamp(a / 1000, BRASILIA).strftime('%d/%m/%Y %H:%M:%S'),
                        fim=datetime.fromtimestamp(b / 1000, BRASILIA).strftime('%d/%m/%Y %H:%M:%S'),
                        duracao_min=round(dur / 60, 1), id_antes=na, id_depois=nb, tipo='sem captura'))
    # ---- fila de 15/11 (capturas feitas sem rede e enviadas depois)
    c['na_fila'] = c.latencia_s > FILA_S
    fila = c[c.na_fila]
    blocos_fila = (fila.timestamp_ms.diff() > 3 * 120_000).cumsum()
    n['fila'] = []
    for _, g in fila.groupby(blocos_fila):
        chegada = local(pd.Series([g.recebido_em_ms.min()])).iloc[0]
        ultima_chegada = local(pd.Series([g.recebido_em_ms.max()])).iloc[0]
        normal_antes = c[(c.timestamp_ms < g.timestamp_ms.min()) & ~c.na_fila].tail(1)
        normal_depois = c[(c.timestamp_ms > g.timestamp_ms.max()) & ~c.na_fila].head(1)
        n['fila'].append(dict(
            capturas=len(g), primeira=g.momento.iloc[0].strftime('%d/%m %H:%M:%S'), ultima=g.momento.iloc[-1].strftime('%d/%m %H:%M:%S'),
            ultima_normal_antes=normal_antes.momento.iloc[0].strftime('%d/%m %H:%M:%S') if len(normal_antes) else None,
            primeira_normal_depois=normal_depois.momento.iloc[0].strftime('%d/%m %H:%M:%S') if len(normal_depois) else None,
            primeira_chegada=chegada.strftime('%d/%m %H:%M:%S'), ultima_chegada=ultima_chegada.strftime('%d/%m %H:%M:%S'),
            latencia_max_h=round(g.latencia_s.max() / 3600, 2), latencia_mediana_h=round(g.latencia_s.median() / 3600, 2)))
        lac.append(dict(inicio=g.momento.iloc[0].strftime('%d/%m/%Y %H:%M:%S'), fim=g.momento.iloc[-1].strftime('%d/%m/%Y %H:%M:%S'),
                        duracao_min=round((g.timestamp_ms.max() - g.timestamp_ms.min()) / 60000, 1),
                        id_antes=g.id.iloc[0], id_depois=g.id.iloc[-1],
                        tipo=f'sem envio: {len(g)} capturas na fila, enviadas a partir de {chegada:%d/%m %H:%M:%S}'))
    pd.DataFrame(lac).to_csv(SAIDAS / 'lacunas.csv', index=False, encoding='utf-8-sig')
    n['lacunas'] = lac

    # ---- latência
    q = lambda s: dict(mediana=round(float(s.median()), 1), p95=round(float(s.quantile(.95)), 1), max=round(float(s.max()), 1), n=int(s.size))
    n['latencia_normal_s'] = q(c.latencia_s[~c.na_fila])
    n['latencia_fila_s'] = q(c.latencia_s[c.na_fila]) if c.na_fila.any() else None
    n['latencia_120_300'] = int(((c.latencia_s > 120) & ~c.na_fila).sum())

    # ---- dia e noite, qualidade
    n['brilho_hist'] = dict(zip(['0-5', '5-20', '20-40', '40-60', '60-120', '120-160', '160-255'],
                                np.histogram(c.brilho, bins=[0, 5, 20, 40, 60, 120, 160, 256])[0].tolist()))
    n['dia_noite'] = c.periodo.value_counts().to_dict()
    c['data'] = c.momento.dt.strftime('%d/%m')
    qual = c.groupby(['data', 'periodo']).agg(capturas=('id', 'size'), inadequadas=('imagem_inadequada', 'sum')).reset_index()
    qual['pct'] = (100 * qual.inadequadas / qual.capturas).round(1)
    n['qualidade_por_dia'] = qual.to_dict('records')
    n['inadequadas'] = int(c.imagem_inadequada.sum())
    n['motivos'] = c[c.imagem_inadequada].groupby(['periodo', 'motivo']).size().reset_index(name='n').to_dict('records')
    n['motivos_total'] = c.motivo.replace('', '(sem alerta)').value_counts().to_dict()
    # Quadros cinza do primeiro ciclo depois de um boot (vistos nas miniaturas da Etapa 1).
    cinzas = pd.read_csv(SAIDAS / 'etapa1_amostras.csv')
    cinzas = cinzas[cinzas.quadro_inicial.astype(str) == 'True']
    marcados = d[d.id.isin(cinzas.id)][['id', 'momento', 'brilho', 'laplaciano', 'imagem_inadequada', 'motivo', 'original_bytes']]
    n['quadros_cinza'] = [dict(id=r.id, hora=r.momento.strftime('%d/%m %H:%M:%S'), brilho=r.brilho, laplaciano=round(r.laplaciano),
                               imagem_inadequada=bool(r.imagem_inadequada), motivo=r.motivo, original_bytes=int(r.original_bytes))
                          for r in marcados.itertuples()]
    n['quadros_cinza_sem_analise_lida'] = sorted(set(cinzas.hora) - set(marcados.momento.dt.strftime('%d/%m/%Y %H:%M:%S')))
    pretos = c[c.brilho < 5]
    runs = (pretos.timestamp_ms.diff() > 3 * 120_000).cumsum()
    n['quadros_pretos'] = [dict(inicio=g.momento.iloc[0].strftime('%d/%m %H:%M:%S'), fim=g.momento.iloc[-1].strftime('%d/%m %H:%M:%S'),
                                capturas=len(g), inadequadas=int(g.imagem_inadequada.sum()))
                           for _, g in pretos.groupby(runs)]

    # ---- fração de água (sem os quadros cinza do boot: cinza uniforme não é cena; ex.: 86% de "água" em 19/11 21:42)
    c['quadro_cinza'] = c.id.isin([q['id'] for q in n['quadros_cinza']])
    agua = c[~c.quadro_cinza]
    wf = agua.groupby(['data', 'periodo']).water_fraction.agg(['min', 'median', 'max', 'size']).round(4).reset_index()
    n['agua_por_dia'] = wf.to_dict('records')
    n['agua_geral'] = {p: dict(min=round(float(g.min()), 4), mediana=round(float(g.median()), 4), max=round(float(g.max()), 4))
                       for p, g in agua.groupby('periodo').water_fraction}
    n['agua_zero'] = {p: int((g == 0).sum()) for p, g in agua.groupby('periodo').water_fraction}
    n['agua_excluidas_quadro_cinza'] = int(c.quadro_cinza.sum())

    # ---- inferência, eventos, horário, originais
    n['inferencia_ms'] = dict(mediana=round(float(c.inference_ms.median())), p95=round(float(c.inference_ms.quantile(.95))),
                              max=round(float(c.inference_ms.max())), min=round(float(c.inference_ms.min())))
    n['horario_nao_confiavel'] = int((c.horario_confiavel == False).sum())   # noqa: E712
    n['horario_sem_campo'] = int(c.horario_confiavel.isna().sum())
    n['originais_bytes'] = dict(mediana=int(c.original_bytes.median()), max=int(c.original_bytes.max()),
                                acima_1MB=int((c.original_bytes > 1_000_000).sum()))
    n['originais_por_periodo'] = {p: int(g.median()) for p, g in c.groupby('periodo').original_bytes}
    n['eventos'] = [dict(hora=r.momento.strftime('%d/%m/%Y %H:%M:%S'), tipo=r.tipo, severidade=r.severidade,
                         mensagem=r.mensagem, detalhes=r.detalhes if isinstance(r.detalhes, dict) else None,
                         fase='campo' if r.timestamp_ms >= t0 else 'instalação') for r in ev.itertuples()]

    # ---- CSV por captura
    saida = c.assign(hora_brasilia=c.momento.dt.strftime('%d/%m/%Y %H:%M:%S'),
                     recebido_brasilia=local(c.recebido_em_ms).dt.strftime('%d/%m/%Y %H:%M:%S'))
    saida[['id', 'hora_brasilia', 'periodo', 'brilho', 'water_fraction', 'imagem_inadequada', 'motivo', 'inference_ms',
           'latencia_s', 'na_fila', 'recebido_brasilia', 'horario_confiavel', 'original_bytes']].to_csv(
        SAIDAS / 'capturas.csv', index=False, encoding='utf-8-sig')
    (SAIDAS / 'numeros.json').write_text(json.dumps(n, ensure_ascii=False, indent=1, default=str), encoding='utf-8')
    graficos(c, ev, n, t0)
    return n


def graficos(c, ev, n, t0):
    noites = faixas_de_noite(c)
    # 1. fração de água
    fig, ax = plt.subplots(figsize=(16, 9))
    sombrear(ax, noites)
    for p, cor, m in (('dia', '#1f77b4', 'o'), ('noite', '#7f7f7f', '.')):
        g = c[(c.periodo == p) & ~c.quadro_cinza]
        ax.plot(g.momento, 100 * g.water_fraction, m, ms=3 if p == 'dia' else 2, color=cor, label=f'{p} ({len(g)} capturas)')
    cinza = c[c.quadro_cinza]
    if len(cinza):
        ax.plot(cinza.momento, 100 * cinza.water_fraction, 'x', ms=6, mew=2.5, color='red',
                label='quadro cinza após reboot (fora das estatísticas)')
    ax.set_ylabel('fração de água segmentada (%)')
    ax.set_xlabel('data (horário de Brasília)')
    ax.set_title('Fração de água segmentada pela IA na Raspberry · pi-campo-01')
    eixo_datas(ax)
    ax.legend(loc='upper left', bbox_to_anchor=(0.005, 0.92), markerscale=3)
    ax.text(0.01, 0.97, 'Área da imagem classificada como água, não é nível em cm.', transform=ax.transAxes, va='top', fontsize=14)
    salvar(fig, 'g1_fracao_de_agua.png')

    # 2. capturas por hora, com lacunas e a fila de 15/11
    hora = c.set_index('momento').resample('1h')
    feitas = hora.id.size()
    fila = c[c.na_fila].set_index('momento').resample('1h').id.size().reindex(feitas.index, fill_value=0)
    fig, ax = plt.subplots(figsize=(16, 9))
    ax.bar(feitas.index, feitas - fila, width=1 / 24, align='edge', color='#2ca02c', label='enviadas na hora')
    ax.bar(feitas.index, fila, bottom=feitas - fila, width=1 / 24, align='edge', color='#ff7f0e',
           label='feitas sem rede, enviadas depois (fila de 15/11)')
    ax.axhline(30, color='black', ls='--', lw=1.5, label='esperado a 120 s (30 por hora)')
    for k, l in enumerate(x for x in n['lacunas'] if x['tipo'] == 'sem captura'):
        a = datetime.strptime(l['inicio'], '%d/%m/%Y %H:%M:%S')
        b = datetime.strptime(l['fim'], '%d/%m/%Y %H:%M:%S')
        ax.axvspan(a, b, color='red', alpha=.5, label='sem captura (> 5 min)' if k == 0 else None)
        ax.annotate(f"{l['duracao_min']:.1f} min sem captura\n{a:%d/%m %H:%M}", (a, 31.5), fontsize=13, color='red', ha='center')
    ax.set_ylim(0, 55)
    primeira = feitas.index[0]
    ax.annotate(f'{int(feitas.max())} capturas/h\nintervalo de 30 s\naté 14/11 12:16', (primeira, feitas.max()), xytext=(primeira + pd.Timedelta(hours=10), 46),
                fontsize=13, arrowprops=dict(arrowstyle='->'))
    ax.set_ylabel('capturas por hora')
    ax.set_xlabel('data (horário de Brasília)')
    ax.set_title('Capturas por hora · pi-campo-01')
    eixo_datas(ax)
    ax.legend(loc='lower right')
    salvar(fig, 'g2_capturas_por_hora.png')

    # 3. latência
    fig, ax = plt.subplots(figsize=(16, 9))
    normal, fila_df = c[~c.na_fila], c[c.na_fila]
    ax.plot(normal.momento, normal.latencia_s, '.', ms=3, color='#1f77b4', label=f'envio normal ({len(normal)})')
    ax.plot(fila_df.momento, fila_df.latencia_s, '.', ms=4, color='#ff7f0e', label=f'enviadas depois pela fila ({len(fila_df)})')
    ax.set_yscale('log')
    ax.set_yticks([10, 30, 60, 300, 1800, 3600, 4 * 3600, 8 * 3600])
    ax.set_yticklabels(['10 s', '30 s', '1 min', '5 min', '30 min', '1 h', '4 h', '8 h'])
    ln = n['latencia_normal_s']
    ax.axhline(ln['mediana'], color='#1f77b4', ls='--', lw=1.5, label=f"mediana normal: {ln['mediana']:.0f} s")
    ax.set_ylabel('captura → chegada à API na nuvem')
    ax.set_xlabel('data da captura (horário de Brasília)')
    ax.set_title('Latência entre a captura e a chegada à nuvem · pi-campo-01')
    eixo_datas(ax)
    ax.legend(loc='upper right', markerscale=4)
    salvar(fig, 'g3_latencia.png')

    # 4. inadequadas por dia, dia e noite
    q = pd.DataFrame(n['qualidade_por_dia'])
    datas = list(dict.fromkeys(q.data))
    x = np.arange(len(datas))
    fig, ax = plt.subplots(figsize=(16, 9))
    for k, (p, cor) in enumerate((('dia', '#f2b134'), ('noite', '#3b4a6b'))):
        g = q[q.periodo == p].set_index('data').reindex(datas)
        barras = ax.bar(x + (k - .5) * .4, g.pct, .4, color=cor, label=p)
        for b, pct, tot in zip(barras, g.pct, g.capturas):
            if pd.notna(pct):
                ax.text(b.get_x() + b.get_width() / 2, pct + 1, f'{pct:.0f}%\n(n={int(tot)})', ha='center', fontsize=11)
    ax.set_xticks(x, datas)
    ax.set_ylim(0, 118)
    ax.set_ylabel('imagens marcadas como inadequadas (%)')
    ax.set_xlabel('data (horário de Brasília)')
    ax.set_title('Diagnóstico de qualidade da Pi por dia (limites provisórios)')
    ax.legend(loc='upper left', ncol=2)
    ax.grid(axis='y', alpha=.3)
    salvar(fig, 'g4_inadequadas_por_dia.png')

    # 5. inferência
    fig, (a, b) = plt.subplots(1, 2, figsize=(16, 9), gridspec_kw=dict(width_ratios=[2.2, 1]))
    a.plot(c.momento, c.inference_ms / 1000, '.', ms=2, color='#9467bd')
    inf = n['inferencia_ms']
    a.axhline(inf['mediana'] / 1000, color='black', ls='--', lw=1.5, label=f"mediana {inf['mediana']/1000:.2f} s")
    a.axhline(inf['p95'] / 1000, color='red', ls=':', lw=2, label=f"p95 {inf['p95']/1000:.2f} s")
    a.set_ylabel('tempo de inferência (s)')
    a.text(0.01, 0.02, 'escala ampliada: de 4,9 a 5,8 s', transform=a.transAxes, fontsize=13)
    a.set_xlabel('data (horário de Brasília)')
    eixo_datas(a)
    a.legend(loc='upper right')
    b.hist(c.inference_ms / 1000, bins=40, color='#9467bd', orientation='horizontal')
    b.set_xlabel('capturas')
    b.set_ylim(a.get_ylim())
    b.grid(alpha=.3)
    fig.suptitle('Tempo de inferência na Raspberry Pi 4 · U-Net ResNet50 (TFLite, 384 × 384)', fontsize=22)
    salvar(fig, 'g5_inferencia.png')


if __name__ == '__main__':
    numeros = main()
    print(json.dumps({k: numeros[k] for k in ('t0', 'fim', 'capturas', 'capturas_galeria', 'disponibilidade_pct', 'trechos',
                                               'fila', 'latencia_normal_s', 'latencia_fila_s', 'dia_noite', 'inadequadas',
                                               'motivos_total', 'quadros_cinza', 'quadros_pretos', 'agua_geral',
                                               'inferencia_ms', 'horario_nao_confiavel', 'originais_bytes',
                                               'capturas_perdidas_isoladas', 'so_na_galeria', 'so_em_analises')},
                     ensure_ascii=False, indent=1, default=str))
