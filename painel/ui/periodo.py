"""Período com data e hora de início e fim (Brasília), compartilhado por Galeria, Dashboard e Logs.

Os campos ficam num st.form: o Firebase só é consultado ao clicar em "Aplicar" ou num atalho
(Última hora, Hoje, Ontem), que preenche os campos e já aplica o período. As regras ficam em
funções puras (validar, atalho, ler_hora), testáveis sem Streamlit."""
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
import re
from zoneinfo import ZoneInfo
import streamlit as st

BRASILIA = ZoneInfo('America/Sao_Paulo')
MAX_PERIODO = timedelta(days=7)
ULTIMO_MS = 59_999  # a hora final inclui o minuto inteiro: HH:MM:59,999
ATALHOS = ('Última hora', 'Hoje', 'Ontem')
# Campo de hora: 'texto' (caixa HH:MM com validação). O st.time_input com passo de 1 min aceitou digitação
# no Chrome do Windows (05/11/2026), mas não foi possível conferir no celular; com 'time_input' ele volta.
MODO_HORA = 'texto'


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


def agora():
    return datetime.now(BRASILIA)


def _ms(momento):
    return int(momento.timestamp()*1000)


def ler_hora(texto):
    """'930', '0930', '09:30', '9:30' e '9h30' -> time(9, 30). ValueError com mensagem clara se inválida."""
    bruto = (texto or '').strip().lower().replace(' ', '')
    m = re.fullmatch(r'(\d{1,2})[:h](\d{2})', bruto) or re.fullmatch(r'(\d{1,2})(\d{2})', bruto)
    if not m:
        raise ValueError(f'Hora inválida: "{texto}". Use HH:MM, por exemplo 09:30.')
    hora, minuto = int(m.group(1)), int(m.group(2))
    if hora > 23:
        raise ValueError(f'Hora inválida: "{texto}". As horas vão de 00 a 23 (24:00 não existe; use 23:59).')
    if minuto > 59:
        raise ValueError(f'Hora inválida: "{texto}". Os minutos vão de 00 a 59.')
    return time(hora, minuto)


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
    if (minuto_atual if ate_agora else fim_minuto) - inicio > MAX_PERIODO:
        return None, 'O período passa de 7 dias. Escolha um intervalo de até 7 dias.', None
    return Intervalo(_ms(inicio), _ms(fim), ate_agora, _ms(momento)), None, aviso


def atalho(nome, momento=None):
    """Valores dos 4 campos (data inicial, hora inicial, data final, hora final) e se o fim é "agora"."""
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
    raise ValueError(nome)


def mover_fim(intervalo, momento=None):
    """"Atualizar" num intervalo "até agora": o fim passa para o horário atual. Intervalo fechado: igual."""
    if not intervalo.ate_agora:
        return intervalo, None
    momento = momento or agora()
    if momento.replace(second=0, microsecond=0) - datetime.fromtimestamp(intervalo.inicio_ms/1000, BRASILIA) > MAX_PERIODO:
        return intervalo, 'O período passaria de 7 dias. Ajuste o início e aplique de novo.'
    return Intervalo(intervalo.inicio_ms, _ms(momento), True, _ms(momento)), None


# ---- Streamlit ----

def _valor_hora(valor):
    return valor if MODO_HORA == 'time_input' else valor.strftime('%H:%M')


def _preencher(chave, nome, momento=None):
    """Preenche os 4 campos com um atalho (roda antes dos widgets)."""
    di, hi, df, hf, ate_agora = atalho(nome, momento)
    state = st.session_state
    state[chave+'_di'], state[chave+'_hi'] = di, _valor_hora(hi)
    state[chave+'_df'], state[chave+'_hf'] = df, _valor_hora(hf)
    state[chave+'_auto'] = (df, hf) if ate_agora else None


def _aplicar_atalho(chave, nome):
    """Callback dos atalhos: preenche os campos e já aplica o período (sem precisar de "Aplicar")."""
    momento = agora()
    _preencher(chave, nome, momento)
    di, hi, df, hf, ate_agora = atalho(nome, momento)
    intervalo, erro, _ = validar(di, hi, df, hf, momento, fim_em_agora=ate_agora)
    if erro:
        st.session_state[chave+'_msg'] = ('error', erro)
    else:
        st.session_state[chave] = intervalo


def _campo_hora(coluna, rotulo, chave):
    if MODO_HORA == 'time_input':
        return coluna.time_input(rotulo, key=chave, step=60, format='24h')
    return coluna.text_input(rotulo, key=chave, placeholder='HH:MM', max_chars=5)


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


def formulario(chave, padrao='Hoje'):
    """Desenha atalhos + form e devolve o Intervalo aplicado (o padrão é aplicado na primeira vez)."""
    state = st.session_state
    if chave not in state:
        for nome in (padrao, 'Última hora'):  # 'Hoje' às 00:00:00 ainda não tem duração
            _preencher(chave, nome)
            di, hi, df, hf = (state[chave+k] for k in ('_di', '_hi', '_df', '_hf'))
            state[chave], _, _ = validar(di, _hora(hi), df, _hora(hf), fim_em_agora=True)
            if state[chave]:
                break
    for coluna, nome in zip(st.columns(len(ATALHOS)), ATALHOS):
        coluna.button(nome, key=f'{chave}_atalho_{nome}', on_click=_aplicar_atalho, args=(chave, nome), width='stretch')
    hoje = agora().date()
    with st.form(chave+'_form'):
        a, b = st.columns(2)
        di = a.date_input('Data inicial', key=chave+'_di', format='DD/MM/YYYY', max_value=hoje)
        hi = _campo_hora(b, 'Hora inicial', chave+'_hi')
        c, d = st.columns(2)
        df = c.date_input('Data final', key=chave+'_df', format='DD/MM/YYYY', max_value=hoje)
        hf = _campo_hora(d, 'Hora final', chave+'_hf')
        enviado = st.form_submit_button('Aplicar')
    if enviado:
        try:
            hi_t, hf_t = _hora(hi), _hora(hf)
        except ValueError as exc:
            state[chave+'_msg'] = ('error', str(exc))
        else:
            auto = state.get(chave+'_auto')
            intervalo, erro, aviso = validar(di, hi_t, df, hf_t, fim_em_agora=auto == (df, hf_t))
            if erro:
                state[chave+'_msg'] = ('error', erro + ' Nada foi consultado.')
            else:
                state[chave] = intervalo
                state[chave+'_msg'] = ('warning', aviso) if aviso else None
    mensagem = state.pop(chave+'_msg', None)
    if mensagem:
        getattr(st, mensagem[0])(mensagem[1])
    st.caption(f'Intervalo aplicado: {state[chave].texto()} (Brasília).')
    return state[chave]


def _hora(valor):
    return valor if isinstance(valor, time) else ler_hora(valor)
