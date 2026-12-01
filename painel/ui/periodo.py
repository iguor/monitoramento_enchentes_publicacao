"""Período com data e hora de início e fim (Brasília), compartilhado por Galeria, Dashboard e Logs.

Sem limite de duração: o calendário vai da primeira captura (galeria_tempos) até hoje.

Os campos ficam num st.form: o Firebase só é consultado ao clicar em "Aplicar" ou num atalho
(Última hora, Hoje, Ontem), que preenche os campos e já aplica o período. As regras ficam em
funções puras (validar, atalho, ler_hora, faixa_de_datas), testáveis sem Streamlit.

Hora: só a hora completa, HH:MM ou HHMM; ao aplicar, o campo passa a mostrar HH:MM.
Datas: o calendário vai da primeira à última captura do dispositivo (galeria_tempos); o
st.date_input não permite desabilitar dias soltos no meio desse intervalo."""
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
import re
from zoneinfo import ZoneInfo
import streamlit as st

BRASILIA = ZoneInfo('America/Sao_Paulo')
# Sem limite de duração (item 4, 01/12/2026): qualquer período desde a primeira captura. Acima de LONGO o
# período é "longo": lido uma vez em "Aplicar", sem recarga automática (ver painel/services/cache.DIAS).
LONGO = timedelta(days=7)
LONGO_MS = int(LONGO.total_seconds()*1000)
ANALISE_KB = 1.4          # tamanho médio de um registro de analises (medido em 05/11/2026)
CAPTURAS_DIA = 720        # 1 captura a cada 120 s
COTA_DIA_MB = 360         # cota sem custo de download do RTDB (~10 GB/mês)
ULTIMO_MS = 59_999  # a hora final inclui o minuto inteiro: HH:MM:59,999
ATALHOS = ('Última hora', 'Hoje', 'Ontem')
# Campo de hora: 'texto' (caixa HH:MM com validação). O st.time_input com passo de 1 min aceitou digitação
# no Chrome do Windows (05/11/2026), mas não foi possível conferir no celular; com 'time_input' ele volta.
MODO_HORA = 'texto'
ATIVO_MS = 24 * 3600 * 1000  # última captura há até 24 h: dispositivo em operação, o calendário vai até hoje


@dataclass(frozen=True)
class Intervalo:
    inicio_ms: int
    fim_ms: int
    ate_agora: bool = False   # termina em "agora": "Atualizar" pode mover o fim
    aplicado_em: int = 0      # ms; cada "Aplicar" gera um intervalo novo (nova consulta)

    def texto(self):
        inicio = datetime.fromtimestamp(self.inicio_ms/1000, BRASILIA).strftime('%d/%m/%Y %H:%M')
        fim = datetime.fromtimestamp(self.fim_ms/1000, BRASILIA).strftime('%d/%m/%Y %H:%M')
        return f'{inicio} – {fim}' + (', até agora' if self.ate_agora else '')

    def sufixo(self):
        """Trecho para nomes de arquivo exportado: 20261104-0800_20261104-1859."""
        f = lambda ms: datetime.fromtimestamp(ms/1000, BRASILIA).strftime('%Y%m%d-%H%M')
        return f'{f(self.inicio_ms)}_{f(self.fim_ms)}'


@dataclass(frozen=True)
class Faixa:
    """Datas que o calendário aceita (Brasília) e a última captura, para os avisos."""
    minima: date
    maxima: date
    ultima_ms: int
    ate_hoje: bool = False   # Logs: acessos e eventos não dependem de captura; o calendário vai sempre até hoje


def agora():
    return datetime.now(BRASILIA)


def _ms(momento):
    return int(momento.timestamp()*1000)


def ler_hora(texto):
    """'09:30' ou '0930' -> time(9, 30). Só a hora completa; ValueError com mensagem clara nos outros casos."""
    bruto = (texto or '').strip()
    m = re.fullmatch(r'(\d{2}):(\d{2})', bruto) or re.fullmatch(r'(\d{2})(\d{2})', bruto)
    if not m:
        raise ValueError(f'Hora inválida: "{texto}". Digite a hora completa, HH:MM ou HHMM (por exemplo, 09:30 ou 0930).')
    hora, minuto = int(m.group(1)), int(m.group(2))
    if hora > 23:
        raise ValueError(f'Hora inválida: "{texto}". As horas vão de 00 a 23 (24:00 não existe; use 23:59).')
    if minuto > 59:
        raise ValueError(f'Hora inválida: "{texto}". Os minutos vão de 00 a 59.')
    return time(hora, minuto)


def faixa_de_datas(limites, momento=None):
    """Faixa do calendário a partir de (primeira, última captura em ms). Dispositivo em operação (captura nas
    últimas 24 h): até hoje. Parado: até o dia da última captura. None sem limites válidos."""
    if (not isinstance(limites, tuple) or len(limites) != 2
            or not all(isinstance(v, int) and not isinstance(v, bool) for v in limites)):
        return None
    momento = momento or agora()
    primeira, ultima = (datetime.fromtimestamp(v/1000, BRASILIA).date() for v in limites)
    hoje = momento.date()
    maxima = hoje if _ms(momento) - limites[1] <= ATIVO_MS else min(ultima, hoje)
    return Faixa(min(primeira, maxima), maxima, limites[1])


def limites(client, ate_hoje=False):
    """Faixa do calendário para o dispositivo do cliente; None se o cliente não informar (ex.: API local).
    ate_hoje (Logs): mínimo na primeira captura e máximo sempre hoje, com os atalhos de hoje habilitados."""
    consulta = getattr(client, 'capture_bounds', None)
    if not callable(consulta):
        return None
    try:
        faixa = faixa_de_datas(consulta())
    except (ConnectionError, TimeoutError, OSError, ValueError):
        return None
    if faixa is None or not ate_hoje:
        return faixa
    hoje = agora().date()
    return Faixa(min(faixa.minima, hoje), hoje, faixa.ultima_ms, ate_hoje=True)


def validar(data_inicio, hora_inicio, data_fim, hora_fim, momento=None, fim_em_agora=False):
    """Devolve (Intervalo, erro, aviso). Com erro, Intervalo é None e nada deve ser consultado.

    fim_em_agora: o fim veio de um atalho ou do padrão ("até agora") e não foi editado."""
    momento = momento or agora()
    minuto_atual = momento.replace(second=0, microsecond=0)
    inicio = datetime.combine(data_inicio, hora_inicio.replace(second=0, microsecond=0), BRASILIA)
    fim_minuto = datetime.combine(data_fim, hora_fim.replace(second=0, microsecond=0), BRASILIA)
    if inicio > momento:
        return None, 'O início está no futuro.', None
    aviso = None
    if fim_em_agora or fim_minuto == minuto_atual:
        fim, ate_agora = momento, True
    elif fim_minuto > minuto_atual:
        fim, ate_agora = momento, True
        aviso = f"O fim estava no futuro e foi ajustado para agora ({momento.strftime('%d/%m/%Y %H:%M')})."
    else:
        fim, ate_agora = fim_minuto + timedelta(milliseconds=ULTIMO_MS), False
    # Valores digitados comparam minuto com minuto; um fim "até agora" compara com o momento atual.
    if (fim <= inicio) if fim_em_agora else (fim_minuto <= inicio):
        return None, 'O fim deve ser depois do início.', None
    return Intervalo(_ms(inicio), _ms(fim), ate_agora, _ms(momento)), None, aviso


def longo(inicio_ms, fim_ms):
    """Período acima de 7 dias: leitura só em "Aplicar", sem recarga automática."""
    return fim_ms - inicio_ms > LONGO_MS


def estimativa(inicio_ms, fim_ms, nos=1):
    """(MB, % da cota diária) estimados para ler `nos` nós do tamanho de analises no período, sem cache."""
    dias = max(0, fim_ms - inicio_ms) / 86_400_000
    mb = dias * CAPTURAS_DIA * ANALISE_KB * nos / 1024
    return mb, 100 * mb / COTA_DIA_MB


def atalho(nome, momento=None, faixa=None):
    """Valores dos 4 campos (data inicial, hora inicial, data final, hora final) e se o fim é "agora".
    'Último dia com capturas' (dispositivo parado) usa o dia da última captura, inteiro."""
    momento = (momento or agora()).replace(second=0, microsecond=0)
    hoje = momento.date()
    if nome == 'Última hora':
        inicio = momento - timedelta(hours=1)
        return inicio.date(), inicio.time(), hoje, momento.time(), True
    if nome == 'Hoje':
        return hoje, time(0, 0), hoje, momento.time(), True
    if nome == 'Ontem':
        ontem = hoje - timedelta(days=1)
        return ontem, time(0, 0), ontem, time(23, 59), False
    if nome == 'Último dia com capturas' and faixa is not None:
        return faixa.maxima, time(0, 0), faixa.maxima, time(23, 59), False
    raise ValueError(nome)


def atalho_permitido(nome, faixa, momento=None):
    """Um atalho só fica ativo se todas as datas dele estiverem na faixa do calendário."""
    if faixa is None:
        return True
    di, _, df, _, _ = atalho(nome, momento, faixa)
    return faixa.minima <= di and df <= faixa.maxima


def mover_fim(intervalo, momento=None):
    """"Atualizar" num intervalo "até agora": o fim passa para o horário atual. Intervalo fechado: igual."""
    if not intervalo.ate_agora:
        return intervalo, None
    momento = momento or agora()
    return Intervalo(intervalo.inicio_ms, _ms(momento), True, _ms(momento)), None


# ---- Streamlit ----

def _valor_hora(valor):
    return valor if MODO_HORA == 'time_input' else valor.strftime('%H:%M')


def _preencher(chave, nome, momento=None, faixa=None):
    """Preenche os 4 campos com um atalho (roda antes dos widgets)."""
    di, hi, df, hf, ate_agora = atalho(nome, momento, faixa)
    state = st.session_state
    state[chave+'_di'], state[chave+'_hi'] = di, _valor_hora(hi)
    state[chave+'_df'], state[chave+'_hf'] = df, _valor_hora(hf)
    state[chave+'_auto'] = (df, hf) if ate_agora else None


def _aplicar_atalho(chave, nome, faixa=None):
    """Callback dos atalhos: preenche os campos e já aplica o período (sem precisar de "Aplicar")."""
    momento = agora()
    _preencher(chave, nome, momento, faixa)
    di, hi, df, hf, ate_agora = atalho(nome, momento, faixa)
    intervalo, erro, _ = validar(di, hi, df, hf, momento, fim_em_agora=ate_agora)
    if erro:
        st.session_state[chave+'_msg'] = ('error', erro)
    else:
        st.session_state[chave] = intervalo


def _aplicar_formulario(chave):
    """Callback de "Aplicar" (roda antes da página): valida, aplica e reescreve as horas como HH:MM."""
    state = st.session_state
    di, hi, df, hf = (state.get(chave+k) for k in ('_di', '_hi', '_df', '_hf'))
    try:
        hi_t, hf_t = _hora(hi), _hora(hf)
    except ValueError as exc:
        state[chave+'_msg'] = ('error', str(exc) + ' Nada foi consultado.')
        return
    state[chave+'_hi'], state[chave+'_hf'] = _valor_hora(hi_t), _valor_hora(hf_t)   # 1000 -> 10:00
    auto = state.get(chave+'_auto')
    intervalo, erro, aviso = validar(di, hi_t, df, hf_t, fim_em_agora=auto == (df, hf_t))
    if erro:
        state[chave+'_msg'] = ('error', erro + ' Nada foi consultado.')
    else:
        state[chave] = intervalo
        state[chave+'_msg'] = ('warning', aviso) if aviso else None


def _campo_hora(coluna, rotulo, chave):
    if MODO_HORA == 'time_input':
        return coluna.time_input(rotulo, key=chave, step=60, format='24h')
    return coluna.text_input(rotulo, key=chave, placeholder='HH:MM', max_chars=5,
                             help='Hora completa: HH:MM ou HHMM (ex.: 0930). Ao aplicar, fica 09:30.')


def _atualizar(chave):
    """Callback de "Atualizar": move o fim para agora quando o intervalo aplicado é "até agora"."""
    state = st.session_state
    novo, erro = mover_fim(state[chave])
    if erro:
        state[chave+'_msg'] = ('error', erro)
        return
    state[chave] = novo
    if novo.ate_agora:  # os campos acompanham o fim novo
        fim = datetime.fromtimestamp(novo.fim_ms/1000, BRASILIA).replace(second=0, microsecond=0)
        state[chave+'_df'], state[chave+'_hf'] = fim.date(), _valor_hora(fim.time())
        state[chave+'_auto'] = (fim.date(), fim.time())


def botao_atualizar(chave, rotulo, ao_clicar=None):
    """Botão que move o fim de um intervalo "até agora"; ao_clicar roda depois (ex.: limpar a página baixada)."""
    def acao():
        _atualizar(chave)
        if ao_clicar:
            ao_clicar()
    return st.button(rotulo, key=chave+'_atualizar', on_click=acao)


def _encaixar_datas(chave, faixa):
    """Datas guardadas fora da faixa (ex.: atalho de hoje com o dispositivo parado) vão para o limite mais
    próximo antes de desenhar o calendário (o st.date_input recusa valor fora de min/max)."""
    state = st.session_state
    for sufixo in ('_di', '_df'):
        valor = state.get(chave+sufixo)
        if isinstance(valor, date):
            state[chave+sufixo] = min(max(valor, faixa.minima), faixa.maxima)


def formulario(chave, padrao='Hoje', faixa=None):
    """Desenha atalhos + form e devolve o Intervalo aplicado (o padrão é aplicado na primeira vez).

    faixa: datas aceitas pelo calendário (limites(client)); None mantém o calendário até hoje, sem mínimo."""
    state = st.session_state
    hoje = agora().date()
    if chave not in state:
        # 'Hoje' às 00:00:00 ainda não tem duração; com o dispositivo parado, o último dia com capturas.
        for nome in (padrao, 'Última hora', 'Último dia com capturas'):
            if nome == 'Último dia com capturas' and faixa is None:
                continue
            if not atalho_permitido(nome, faixa):
                continue
            _preencher(chave, nome, faixa=faixa)
            di, hi, df, hf = (state[chave+k] for k in ('_di', '_hi', '_df', '_hf'))
            state[chave], _, _ = validar(di, _hora(hi), df, _hora(hf), fim_em_agora=state[chave+'_auto'] is not None)
            if state[chave]:
                break
        if not state.get(chave):  # sem atalho possível (não deve ocorrer): hoje, como antes
            _preencher(chave, 'Última hora')
            di, hi, df, hf = (state[chave+k] for k in ('_di', '_hi', '_df', '_hf'))
            state[chave], _, _ = validar(di, _hora(hi), df, _hora(hf), fim_em_agora=True)
    # Dispositivo parado (sem captura nas últimas 24 h): os atalhos de hoje ficam desativados e entra o último dia.
    atalhos = ATALHOS if faixa is None or faixa.maxima >= hoje else ('Último dia com capturas', *ATALHOS)
    for coluna, nome in zip(st.columns(len(atalhos)), atalhos):
        coluna.button(nome, key=f'{chave}_atalho_{nome}', on_click=_aplicar_atalho, args=(chave, nome, faixa),
                      width='stretch', disabled=not atalho_permitido(nome, faixa))
    minima, maxima = (faixa.minima, faixa.maxima) if faixa else (None, hoje)
    if faixa:
        _encaixar_datas(chave, faixa)
    with st.form(chave+'_form'):
        a, b = st.columns(2)
        a.date_input('Data inicial', key=chave+'_di', format='DD/MM/YYYY', min_value=minima, max_value=maxima)
        _campo_hora(b, 'Hora inicial', chave+'_hi')
        c, d = st.columns(2)
        c.date_input('Data final', key=chave+'_df', format='DD/MM/YYYY', min_value=minima, max_value=maxima)
        _campo_hora(d, 'Hora final', chave+'_hf')
        st.form_submit_button('Aplicar', on_click=_aplicar_formulario, args=(chave,))
    mensagem = state.pop(chave+'_msg', None)
    if mensagem:
        getattr(st, mensagem[0])(mensagem[1])
    if faixa and faixa.ate_hoje:
        ultima = datetime.fromtimestamp(faixa.ultima_ms/1000, BRASILIA).strftime('%d/%m/%Y %H:%M')
        st.caption(f"Datas de {faixa.minima.strftime('%d/%m/%Y')} (primeira captura) até hoje: acessos e eventos não "
                   f'dependem de captura (última captura: {ultima}).')
    elif faixa:
        ultima = datetime.fromtimestamp(faixa.ultima_ms/1000, BRASILIA).strftime('%d/%m/%Y %H:%M')
        st.caption(f"Datas com capturas: {faixa.minima.strftime('%d/%m/%Y')} a {faixa.maxima.strftime('%d/%m/%Y')} "
                   f'(última captura: {ultima}).')
    st.caption(f'Intervalo aplicado: {state[chave].texto()} (Brasília).')
    return state[chave]


def _hora(valor):
    return valor if isinstance(valor, time) else ler_hora(valor)
