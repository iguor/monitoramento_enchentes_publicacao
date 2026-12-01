"""Logs: Alertas, Acessos ao painel e Eventos do sistema, no período da tela, com CSV por aba.

A aba de análises saiu (repetia o Dashboard). Cada aba consulta só o período, com no máximo uma
leitura por minuto por aba (a página se redesenha a cada 10 s); um intervalo fechado há mais de
10 min é lido uma vez por sessão. Uma aba que falha (ex.: índice ainda não publicado no RTDB)
mostra um aviso sem derrubar as outras."""
from datetime import datetime
import json
import time

import pandas as pd
import streamlit as st

from ui.components import csv_bytes, tabela_paginada
from ui.periodo import BRASILIA, longo

TTL_S = 60
NOTIFICACAO = {'enviada': 'enviada', 'pendente': 'reenvio pendente', 'parcial': 'parcial', 'falhou': 'falhou',
               'suprimida': 'suprimida (anti-spam)', 'sem_destinatarios': 'sem destinatários',
               'nao_configurada': 'não configurada'}
FECHADO_MS = 10*60*1000


def _horario(ms):
    return datetime.fromtimestamp(ms/1000, BRASILIA).strftime('%d/%m/%Y %H:%M:%S')


def _sufixo(start_ms, end_ms):
    f = lambda ms: datetime.fromtimestamp(ms/1000, BRASILIA).strftime('%Y%m%d-%H%M')
    return f'{f(start_ms)}_{f(end_ms)}'


def _cached(kind, signature, end_ms, fetch, start_ms=None):
    """Resultado guardado na sessão por (aba, período). Períodos que ainda recebem dados: refeito a cada TTL_S."""
    store = st.session_state.setdefault('logs_cache', {})
    key = (kind, signature)
    entry = store.get(key)
    now = time.time()
    # Período longo (> 7 dias): lido uma vez, só em "Aplicar", como um intervalo fechado.
    closed = end_ms < now*1000 - FECHADO_MS or (start_ms is not None and longo(start_ms, end_ms))
    if entry is None or (not closed and now - entry[0] >= TTL_S):
        entry = (now, fetch())
        store[key] = entry
    return entry[1]


def _limite(client, rows):
    maximo = getattr(client, 'LOG_MAX', None)
    if isinstance(maximo, int) and len(rows) >= maximo:
        st.warning(f'Mostrando os {maximo} registros mais recentes do período (limite por consulta). '
                   'Para ver os mais antigos, escolha um período menor.')


def _export(frame, name, start_ms, end_ms):
    st.download_button(f'Exportar {name} (CSV)', csv_bytes(frame), f'{name}_{_sufixo(start_ms, end_ms)}.csv',
                       'text/csv', key='logs_csv_'+name)


def _alertas(client, backend, token, start_ms, end_ms, signature):
    if hasattr(client, 'alerts'):
        rows = _cached('alertas', signature, end_ms, lambda: client.alerts(start_ms, end_ms), start_ms)
    else:  # API local da Pi: os alertas vêm marcados nas medições
        readings = client.readings(since_ms=start_ms).get('readings', [])
        rows = [dict(r, timestamp_ms=int(pd.Timestamp(r['timestamp']).timestamp()*1000), id_medicao=r['id'],
                     mensagem='Nível crítico atingido') for r in readings if r.get('alert_triggered')]
    rows = [r for r in rows if start_ms <= r.get('timestamp_ms', 0) <= end_ms]
    latencia = lambda r: round(r['notificacao_latencia_ms']/1000, 1) if isinstance(r.get('notificacao_latencia_ms'), (int, float)) else None
    frame = pd.DataFrame([[_horario(r['timestamp_ms']), 'Teste' if r.get('teste') else 'Nível',
                           r.get('id_medicao', r.get('id')), r.get('nivel_cm'), r.get('mensagem', ''),
                           NOTIFICACAO.get(r.get('notificacao_status', ''), r.get('notificacao_status', '')),
                           latencia(r), r.get('notificacao_erro', ''),
                           NOTIFICACAO.get(r.get('normalizacao_status', ''), r.get('normalizacao_status', ''))] for r in rows],
                         columns=['Horário (Brasília)', 'Tipo', 'Medição', 'Nível (cm)', 'Mensagem', 'Notificação',
                                  'Latência do e-mail (s)', 'Erro do envio', 'Aviso de normalização'])
    if frame.empty:
        st.info('Nenhum alerta neste período. Alertas de nível exigem calibração física confirmada.')
    else:
        _limite(client, rows)
        tabela_paginada(frame, 'logs_alertas')
        _export(frame, 'alertas', start_ms, end_ms)
    st.caption('Notificação por e-mail: enviada, reenvio pendente, parcial (parte dos destinatários falhou), falhou, '
               'suprimida (limite de 1 e-mail a cada 15 min), sem destinatários ou não configurada (sem e-mail na API). '
               'Latência: da captura (ou do pedido de teste) até o envio.')


def _acessos(client, backend, token, start_ms, end_ms, signature):
    frame = _cached('acessos', signature, end_ms, lambda: backend.logs(token, 'acessos', start_ms, end_ms), start_ms)
    if not frame.empty:
        moments = pd.to_datetime(frame.timestamp, utc=True, format='mixed')
        frame = frame[(moments >= pd.Timestamp(start_ms, unit='ms', tz='UTC')) & (moments <= pd.Timestamp(end_ms, unit='ms', tz='UTC'))]
    if frame.empty:
        st.info('Nenhum acesso neste período.')
    else:
        tabela_paginada(frame, 'logs_acessos')
        _export(frame, 'acessos', start_ms, end_ms)


def _eventos(client, backend, token, start_ms, end_ms, signature):
    if not hasattr(client, 'events'):
        st.info('Eventos do sistema são registrados pela API na nuvem e lidos do Firebase.')
        return
    rows = _cached('eventos', signature, end_ms, lambda: client.events(start_ms, end_ms), start_ms)
    rows = [r for r in rows if start_ms <= r.get('timestamp_ms', 0) <= end_ms]
    frame = pd.DataFrame([[_horario(r['timestamp_ms']), r.get('tipo', ''), r.get('severidade', ''), r.get('mensagem', ''),
                           r.get('origem', ''), json.dumps(r['detalhes'], ensure_ascii=False) if r.get('detalhes') else '']
                          for r in rows],
                         columns=['Horário (Brasília)', 'Tipo', 'Severidade', 'Mensagem', 'Origem', 'Detalhes'])
    if frame.empty:
        st.info('Nenhum evento neste período.')
    else:
        _limite(client, rows)
        tabela_paginada(frame, 'logs_eventos')
        _export(frame, 'eventos', start_ms, end_ms)
    st.caption('Falhas de câmera, envio à nuvem, configuração aplicada e divergências de alerta, registrados pela Pi e pela API.')


def render(client, backend, token, start_ms, end_ms, signature):
    """signature identifica o período escolhido (horas do relativo ou o Intervalo aplicado)."""
    st.caption(f'Período: {_horario(start_ms)} a {_horario(end_ms)} (Brasília).')
    tabs = st.tabs(['Alertas', 'Acessos ao painel', 'Eventos do sistema'])
    for tab, desenhar, nome in zip(tabs, (_alertas, _acessos, _eventos), ('os alertas', 'os acessos', 'os eventos')):
        with tab:
            try:
                desenhar(client, backend, token, start_ms, end_ms, signature)
            except (ConnectionError, TimeoutError, OSError):
                st.warning(f'Não foi possível consultar {nome} agora. Nova tentativa automática.')
