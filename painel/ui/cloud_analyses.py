"""Resultados da IA lidos da nuvem, sem converter segmentação em alturas fictícias."""
import pandas as pd
import streamlit as st
from ui.components import table, csv_bytes, tabela_paginada
from ui.components import timestamp
from segmentation_media import layers


def latest_image(client,latest):
    st.subheader('Última imagem captada pela Raspberry' if latest.get('acquisition') == 'camera' else 'Última imagem analisada')
    origin={'camera':'Câmera da Raspberry','images':'Imagem de teste reproduzida pela Raspberry','upload':'Imagem enviada pelo painel'}.get(latest.get('acquisition'),'Imagem de teste')
    st.caption(f"{timestamp(latest['timestamp'])} · {origin} · {latest['source_name']}")
    if latest.get('acquisition') != 'camera':
        st.info('Ainda sem captura de câmera neste registro. As máscaras abaixo são resultados da IA sobre uma imagem de teste.')
    image,mask,overlay=None,None,None
    for kind in ('image_base64','mask_base64','overlay_base64'):
        try:
            content=client.analysis_image(latest['id'],kind)
            if kind=='image_base64': image=content
            elif kind=='mask_base64': mask=content
            else: overlay=content
        except OSError:
            pass
    for col,content,label in zip(st.columns(3),(image,mask,overlay),('Imagem captada / entrada','Todas as classes','Sobreposição da IA')):
        with col:
            if content:
                st.image(content,caption=label,width='stretch')
            else:
                st.warning('Imagem indisponível.')
    if mask:
        st.subheader('Máscara de cada camada detectada')
        try:
            for col,(name,layer,percentage) in zip(st.columns(4),layers(mask)):
                with col:
                    st.image(layer,caption=name,width='stretch')
                    st.metric(name,f'{percentage:.1f}%')
        except (OSError,ValueError):
            st.warning('Máscara inválida ou indisponível.')
    st.caption('Classes no plano de análise de 256 × 256 pixels. Área segmentada não representa altura da água.')


def original_button(client, name):
    """Original do bucket só sob demanda: botão por id; depois de aberto, vem do cache (ORIGINAIS)."""
    if getattr(client, 'originals_available', False) is not True or not name:
        return
    opened = st.session_state.setdefault('originais_abertos', set())
    if name not in opened and st.button('Ver imagem original', key='original_'+str(name)):
        opened.add(name)
    if name in opened:
        from services.firebase_client import OriginalAusente
        try:
            st.image(client.original(name), caption='Imagem original (JPEG da Raspberry)', width='stretch')
        except OriginalAusente:
            from ui.originais import SEM_ORIGINAL
            st.info(SEM_ORIGINAL)
        except PermissionError:
            raise
        except OSError:
            st.warning('Imagem original indisponível.')


def render(page,client,records,backend,token,export_name='analises_ia.csv',periodo_ms=None):
    frame=pd.DataFrame(records)
    frame['timestamp']=pd.to_datetime(frame.timestamp,utc=True)
    frame=frame.sort_values('timestamp',ascending=False)
    frame['Água (%)']=frame.water_fraction*100
    if page=='Home':
        home(client,frame)
        return
    st.subheader('Análises de segmentação')
    a,b,c=st.columns(3)
    a.metric('Análises registradas',len(frame))
    b.metric('Inferência da última análise',f"{frame.iloc[0].inference_ms:.0f} ms")
    c.metric('Nível da água','Aguardando calibração')
    st.caption('A porcentagem de água é uma saída da segmentação. Nível em centímetros e alertas exigem calibração física válida.')
    if page=='Home':
        latest=frame.iloc[0].to_dict()
        latest_image(client,latest)
        st.subheader('Imagens anteriores')
        for col,(_,row) in zip(st.columns(3),frame.iloc[1:4].iterrows()):
            with col:
                try:
                    st.image(client.analysis_image(row.id),caption=timestamp(row.timestamp)+' · '+row.source_name,width='stretch')
                except OSError:
                    st.caption(row.source_name+' · imagem local indisponível')
    elif page=='Dashboard':
        from services.agregacao import ROTULOS, agregar, regra
        chart=frame[['timestamp','Água (%)']].copy()
        chart.timestamp=chart.timestamp.dt.tz_convert('America/Sao_Paulo').dt.tz_localize(None)
        modo=regra(*periodo_ms) if periodo_ms else None
        st.line_chart(agregar(chart.set_index('timestamp').sort_index(),modo))
        st.caption(f'Gráfico: {ROTULOS[modo]} (horários de Brasília). Tabela e CSV com todas as análises do período.')
        display=frame[['timestamp','source_name','Água (%)','inference_ms','calibrated','model_sha256']]
        tabela_paginada(display,'dashboard_analises')
        st.download_button('Exportar análises (CSV)',csv_bytes(export_frame(frame)),export_name,'text/csv')


def export_frame(frame):
    """CSV do Dashboard: id, diagnóstico de qualidade e chegada ao Firebase (latência captura -> RTDB)."""
    from ui.connected import with_latency
    out=frame.copy()
    quality=out['quality'] if 'quality' in out else pd.Series([None]*len(out),index=out.index)
    out['imagem_inadequada']=[q.get('imagem_inadequada') if isinstance(q,dict) else None for q in quality]
    out['motivo_qualidade']=[q.get('motivo','') if isinstance(q,dict) else '' for q in quality]
    out=with_latency(out)
    columns=['id','timestamp','acquisition','source_name','Água (%)','inference_ms','calibrated','reason',
             'imagem_inadequada','motivo_qualidade','model_name','model_sha256','recebido_em','latencia_s']
    return out[[c for c in columns if c in out]]


def summary_home(client, summary):
    """Home a partir do resumo leve (resumo/{device}); imagens só baixam quando chega análise nova (cache por id)."""
    latest = summary['ultima']
    previews = sorted((summary.get('previews') or {}).items(), key=lambda item: (item[1], item[0]), reverse=True)
    previous = [(name, ms) for name, ms in previews if name != latest.get('id')][:3]
    try:
        report = client.heartbeat()
    except (ConnectionError, OSError, ValueError):
        report = {}
    beat = report.get('heartbeat') or {}
    when = pd.Timestamp(latest['timestamp_ms'], unit='ms', tz='UTC') if latest.get('timestamp_ms') else latest.get('timestamp')
    gallery, status = st.columns([3, 2], gap='large')
    with gallery:
        with st.container(border=True):
            st.subheader('Última imagem')
            source = 'Captura da câmera' if latest.get('acquisition') == 'camera' else 'Imagem de teste · análise da IA'
            st.caption(timestamp(when)+' · '+source)
            try:
                st.image(client.analysis_image(latest['id'], 'overlay_base64'),
                         caption='Imagem com a segmentação da IA', width='stretch')
            except OSError:
                st.warning('Sobreposição indisponível.')
            original_button(client, latest.get('id'))
            if previous:
                st.caption('Imagens anteriores')
                for col, (name, ms) in zip(st.columns(3), previous):
                    with col:
                        moment = timestamp(pd.Timestamp(ms, unit='ms', tz='UTC'))
                        try:
                            st.image(client.analysis_image(name), width='stretch')
                            st.caption(moment)
                        except OSError:
                            st.caption('Imagem indisponível · '+moment)
        if st.toggle('Ver imagem original e máscaras por classe', key='home_layers'):
            latest_image(client, dict(latest, timestamp=when, source_name=latest.get('source_name', '')))
    with status:
        with st.container(border=True):
            st.subheader('Processamento das imagens')
            a, b = st.columns(2)
            water = latest.get('water_fraction')
            a.metric('Água segmentada', 'Não informado' if water is None else f'{water*100:.1f}%')
            inference = latest.get('inference_ms')
            b.metric('Última inferência', 'Não informado' if inference is None else f'{inference / 1000:.2f} s')
            model_name = latest.get('model_name')
            st.caption('Modelo: ' + (f'{model_name} · ' if model_name else '') + str(latest.get('model_sha256') or '')[:16])
            if latest.get('imagem_inadequada'):
                st.warning('Qualidade da imagem: ' + (latest.get('motivo') or 'inadequada'))
            pending = beat.get('analysis_pending')
            st.metric('Pendentes de envio', 'Não informado' if pending is None else pending)
            st.caption('Resumo da última análise publicada. Histórico em Dashboard e Logs.')
        with st.container(border=True):
            st.subheader('Status do dispositivo')
            if report.get('active'):
                st.success('Coletor conectado')
            else:
                st.warning('Sem contato recente do coletor')
            st.caption('Dados recebidos do Firebase')
            limit = beat.get('critical_level_cm')
            st.metric('Limite de alerta configurado', 'Não informado' if limit is None else f'{limit:g} cm')
            st.metric('Calibração', 'Configurada' if latest.get('calibrated') else 'Aguardando calibração')
            st.caption('Hardware e armazenamento em Informações do Dispositivo.')


def home(client, frame):
    """Galeria à esquerda e dois resumos à direita, como no wireframe."""
    latest = frame.iloc[0]
    try:
        report = client.heartbeat()
    except (ConnectionError, OSError, ValueError):
        report = {}
    beat = report.get('heartbeat') or {}
    gallery, status = st.columns([3, 2], gap='large')
    with gallery:
        with st.container(border=True):
            st.subheader('Última imagem')
            source = 'Captura da câmera' if latest.get('acquisition') == 'camera' else 'Imagem de teste · análise da IA'
            st.caption(timestamp(latest.timestamp)+' · '+source)
            try:
                st.image(client.analysis_image(latest.id, 'overlay_base64'),
                         caption='Imagem com a segmentação da IA', width='stretch')
            except OSError:
                st.warning('Sobreposição indisponível.')
            original_button(client, latest.id)
            if len(frame) > 1:
                st.caption('Imagens anteriores')
                for col, (_, row) in zip(st.columns(3), frame.iloc[1:4].iterrows()):
                    with col:
                        try:
                            st.image(client.analysis_image(row.id), width='stretch')
                            st.caption(timestamp(row.timestamp))
                        except OSError:
                            st.caption('Imagem indisponível · '+timestamp(row.timestamp))
        if st.toggle('Ver imagem original e máscaras por classe', key='home_layers'):
            latest_image(client, latest.to_dict())
    with status:
        with st.container(border=True):
            st.subheader('Processamento das imagens')
            a, b = st.columns(2)
            a.metric('Análises carregadas', len(frame))
            b.metric('Última inferência', f'{latest.inference_ms / 1000:.2f} s')
            model_name = latest.get('model_name')
            st.caption('Modelo: ' + (f'{model_name} · ' if isinstance(model_name, str) and model_name else '')
                       + str(latest.get('model_sha256') or '')[:16])
            pending = beat.get('analysis_pending')
            st.metric('Pendentes de envio', 'Não informado' if pending is None else pending)
            st.caption('Resumo do histórico consultado. Detalhes em Logs.')
        with st.container(border=True):
            st.subheader('Status do dispositivo')
            if report.get('active'):
                st.success('Coletor conectado')
            else:
                st.warning('Sem contato recente do coletor')
            st.caption('Dados recebidos do Firebase' if client.endpoint.startswith('firebase://') else 'Dados recebidos da API local')
            limit = beat.get('critical_level_cm')
            st.metric('Limite de alerta configurado', 'Não informado' if limit is None else f'{limit:g} cm')
            st.metric('Calibração', 'Configurada' if latest.get('calibrated') else 'Aguardando calibração')
            st.caption('Hardware e armazenamento em Informações do Dispositivo.')
