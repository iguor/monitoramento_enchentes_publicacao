"""Bancada de análise e calibração para administradores."""
import base64
import json
import subprocess
import sqlite3
import streamlit as st
from services import vision
from ia.calibration import DEFAULT, validate


def calibration_inputs(settings, key):
    c = settings.get('calibration') or DEFAULT
    st.caption('Coordenadas no plano 256 × 256 usado pela IA. Linha branca: referência; vermelha: superfície; amarelo: região analisada.')
    scale = st.number_input('Pixels por centímetro (no plano 256 × 256)', min_value=.001, max_value=10000., value=float(c['pixels_per_cm']), key=key+'scale')
    reference = st.number_input('Linha de referência Y (pixel)', min_value=0., max_value=255., value=float(c['reference_y']), key=key+'reference')
    level = st.number_input('Nível conhecido na linha de referência (cm)', min_value=0., max_value=100000., value=float(c['reference_level_cm']), key=key+'level')
    cols = st.columns(4)
    roi = [col.number_input(label, min_value=0, max_value=256, value=int(value), key=key+label)
           for col, label, value in zip(cols, ['X inicial', 'Y inicial', 'X final', 'Y final'], c['roi'])]
    confidence = st.number_input('Probabilidade mínima para classificar água', min_value=.25, max_value=1., value=float(c['min_confidence']), key=key+'confidence')
    enabled = st.checkbox('Confirmo que estes valores foram calibrados para esta imagem/câmera', value=c['enabled'], key=key+'enabled')
    return dict(enabled=enabled, pixels_per_cm=scale, reference_y=reference, reference_level_cm=level, roi=roi, min_confidence=confidence)


def render(client, backend, token):
    backend._admin(token)
    st.subheader('Análise de imagens com IA')
    st.write('Envie uma imagem de rio ou reservatório. O modelo identifica quatro classes; uma medição só será registrada se houver calibração confirmada e superfície consistente.')
    if client is None:
        st.info('A análise funciona localmente. Configure a API para registrar o resultado no histórico conectado.')
    settings = {'calibration': st.session_state.get('local_ia_calibration', DEFAULT)}
    if client:
        try:
            settings = client.configuration()
            st.session_state['ia_settings'] = dict(settings, endpoint=client.endpoint)
        except (OSError, ValueError):
            cached = st.session_state.get('ia_settings', {})
            if cached.get('endpoint') == client.endpoint and cached.get('device_id') == client.device:
                settings = cached
            st.warning('Configuração do coletor indisponível. A segmentação continua disponível; o nível físico depende de calibração.')
    from services import test_results
    choices = ['Enviar nova imagem'] + [p.name for p in test_results.samples()]
    selected = st.selectbox('Imagem para processar', choices, index=1 if len(choices)>1 else 0)
    sample = next((p for p in test_results.samples() if p.name == selected), None)
    if sample:
        st.image(test_results.parts(sample)[0], caption='Entrada extraída da montagem de teste recebida', width=350)
        st.caption('A imagem disponível é a reprodução incluída no relatório de teste; o arquivo original do dataset não foi recebido.')
    with st.form('ia_analysis'):
        file = st.file_uploader('Imagem original (PNG ou JPEG, até 20 MB)', type=['png', 'jpg', 'jpeg']) if sample is None else None
        calibration = calibration_inputs(settings, 'ia_')
        process = st.form_submit_button('Processar imagem', type='primary')
    if process:
        st.session_state.pop('ia_result', None)
        try:
            backend._admin(token)
            validate(calibration)
            if sample:
                content = test_results.input_bytes(sample)
            else:
                if file is None:
                    raise ValueError('Selecione uma imagem.')
                if file.size > 20 * 1024 * 1024:   # 20 MB na convenção do Windows
                    raise ValueError('Imagem maior que 20 MB.')
                content = file.getvalue()
            with st.spinner('Executando o modelo IARAH…'):
                st.session_state['ia_result'] = vision.analyze(content, calibration)
                st.session_state['ia_result']['source_name'] = sample.name if sample else file.name
        except (ValueError, OSError, subprocess.TimeoutExpired) as exc:
            st.error(str(exc))
    result = st.session_state.get('ia_result')
    if result:
        for column, name, label in zip(st.columns(3), ['image_base64', 'mask_base64', 'overlay_base64'], ['Imagem', 'Segmentação', 'Análise — 256 × 256']):
            with column:
                st.image(base64.b64decode(result[name]), caption=label, width='stretch')
        st.caption('Azul: água · verde: vegetação · marrom: margem · escuro: fundo. Imagens de arquivo recebem horário de processamento, não de captura.')
        details = result['analysis']
        a, b = st.columns(2)
        a.metric('Inferência', f"{details['inference_ms']:.0f} ms")
        b.metric('Área classificada como água', f"{100*details['water_fraction']:.1f}%")
        if details['valid']:
            st.metric('Nível estimado', f"{details['nivel_cm']:.1f} cm")
            st.caption('Estimativa geométrica baseada na calibração informada; validar contra uma régua física.')
            if client and 'critical_level_cm' in settings and st.button('Registrar medição no histórico'):
                try:
                    backend._admin(token)
                    summary = vision.queue_result(result, client, settings)
                    if summary['envios_pendentes']:
                        st.warning('Medição salva localmente; envio pendente. Use Enviar pendências quando a API voltar.')
                    else:
                        st.success('Medição registrada. Consulte Home, Dashboard e Logs.')
                except (OSError, ValueError, sqlite3.Error) as exc:
                    st.error(str(exc))
        else:
            st.warning(details['reason'])
        if client and client.endpoint.startswith('firebase://') and st.button('Salvar análise de segmentação no Firebase'):
            try:
                backend._admin(token)
                summary=client.submit_analysis(result,result.get('source_name','imagem enviada pelo painel'))
                if summary['pendentes']:
                    st.warning('Análise salva localmente; envio ao Firebase pendente.')
                else:
                    st.success('Análise registrada no Firebase. Consulte Home, Dashboard e Logs.')
            except (OSError,ValueError,sqlite3.Error) as exc:
                st.error(str(exc))
        st.download_button('Baixar relatório da análise' , json.dumps(details, ensure_ascii=False, indent=2), 'analise_iarah.json', 'application/json')
        st.download_button('Baixar máscara', base64.b64decode(result['mask_base64']), 'mascara.png', 'image/png')
    if client and st.button('Enviar pendências da IA deste computador'):
        try:
            backend._admin(token)
            summary = vision.flush(client)
            st.info(f"Enviadas: {summary['enviados']} · Pendentes: {summary['envios_pendentes']}")
        except (OSError, ValueError, sqlite3.Error) as exc:
            st.error(str(exc))
