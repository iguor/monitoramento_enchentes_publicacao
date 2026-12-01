"""Galeria: miniaturas das capturas da câmera num período, lidas do Firebase (funciona com a Pi desligada)."""
import base64
from datetime import datetime
import math
import streamlit as st
from ui import periodo
from ui.periodo import BRASILIA

CHAVE = 'galeria_periodo'


def local_time(ms):
    return datetime.fromtimestamp(ms/1000, BRASILIA).strftime('%d/%m/%Y %H:%M:%S')


@st.dialog('Detalhes da captura')
def details(item, client=None, admin=False):
    st.image(base64.b64decode(item['thumbnail_base64']), width='stretch')
    st.write(f"**Data e hora:** {local_time(item['timestamp_ms'])} (Brasília)")
    water = item.get('water_fraction')
    st.write('**Água segmentada:** ' + ('não informada' if water is None else f'{water*100:.1f}%'))
    st.write(f"**Modelo:** {item.get('model_name') or 'não informado'} · {item.get('model_sha256') or '—'}")
    if item.get('imagem_inadequada'):
        st.warning('Diagnóstico de qualidade: imagem inadequada (' + (item.get('motivo') or 'motivo não informado') + ')')
    else:
        st.success('Diagnóstico de qualidade: sem alerta (limites provisórios)')
    st.caption(f"Fonte: {item.get('source_name') or 'câmera'}. Miniatura de 320 px; o original 1280 × 960 fica no Storage.")
    if client is not None:
        from ui import originais
        calculado = originais.caminho(client, item)
        originais.ver_e_baixar(client, item, calculado)
        from ui import mascaras
        mascaras.ver(client, item)
        if admin:
            from ui.calibracao import usar_na_calibracao
            usar_na_calibracao(item)


def render(client, admin=False):
    st.subheader('Galeria de capturas')
    st.caption('Miniaturas das capturas da câmera guardadas no Firebase. Imagens de teste não entram. Horários de Brasília.')
    # Só "Aplicar" (ou "Atualizar galeria") consulta o Firebase; editar os campos não consulta.
    interval = periodo.formulario(CHAVE, faixa=periodo.limites(client))
    start_ms, end_ms = interval.inicio_ms, interval.fim_ms
    # "Atualizar galeria": num intervalo "até agora" o fim passa para o horário atual; num intervalo
    # fechado o período fica igual. Nos dois casos a página baixada é descartada e consultada de novo.
    periodo.botao_atualizar(CHAVE, 'Atualizar galeria', lambda: st.session_state.pop('galeria', None))
    signature = (client.device, start_ms, end_ms)
    state = st.session_state.setdefault('galeria', {})
    if state.get('signature') != signature:
        state.clear()
        state.update(signature=signature, cursors=[None], total=None, pages={})
    try:
        if state['total'] is None:
            state['total'] = client.gallery_count(start_ms, end_ms)
        total = state['total']
        page_index = len(state['cursors']) - 1
        cursor = state['cursors'][-1]
        # Cada clique reexecuta a página no Streamlit; a página já baixada fica na sessão
        # para "Detalhes" não repetir o download das 24 miniaturas.
        if cursor not in state['pages']:
            state['pages'][cursor] = client.gallery_page(start_ms, end_ms, cursor)
        page = state['pages'][cursor]
    except PermissionError:
        raise
    except (ConnectionError, TimeoutError, OSError):
        st.error('Não foi possível consultar a Galeria no Firebase. Tente atualizar.')
        return
    pages = max(1, math.ceil(total / client.GALLERY_PAGE))
    m1, m2 = st.columns(2)
    m1.metric('Imagens no período', total)
    m2.metric('Página', f'{page_index+1} de {pages}')
    if not page['items']:
        st.info('Nenhuma captura neste período.')
        return
    for start in range(0, len(page['items']), 4):
        for column, item in zip(st.columns(4), page['items'][start:start+4]):
            with column:
                st.image(base64.b64decode(item['thumbnail_base64']), width='stretch')
                flag = ' · ⚠ qualidade' if item.get('imagem_inadequada') else ''
                st.caption(local_time(item['timestamp_ms'])[11:] + flag)
                if st.button('Detalhes', key='galeria_det_'+item['id']):
                    details(item, client, admin)
    previous, following = st.columns(2)
    if page_index > 0 and previous.button('◀ Mais recentes', key='galeria_anterior'):
        state['cursors'].pop()
        st.rerun()
    if page['next_before'] is not None and following.button('Mais antigas ▶', key='galeria_seguinte'):
        state['cursors'].append(page['next_before'])
        st.rerun()
    if admin:
        from ui import originais
        originais.lote(client, start_ms, end_ms, interval.sufixo())
