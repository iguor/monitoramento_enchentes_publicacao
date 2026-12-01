"""Bancada de análise e calibração para administradores."""
import base64
from io import BytesIO
import json
from pathlib import Path
import re
import subprocess
import sqlite3
import zipfile
import streamlit as st
from services import vision
from ia.calibration import DEFAULT, validate
from segmentation_media import layers

ARQUIVOS_CAMADAS = ('fundo', 'vegetacao', 'margem', 'agua')


def mascaras_zip(result):
    """ZIP com a máscara de todas as classes e uma máscara por camada, no plano 256 × 256."""
    mask = base64.b64decode(result['mask_base64'])
    base = re.sub(r'[^0-9A-Za-z_-]+', '_', Path(result.get('source_name') or 'imagem').stem).strip('_') or 'imagem'
    stream = BytesIO()
    with zipfile.ZipFile(stream, 'w', zipfile.ZIP_DEFLATED) as pacote:
        pacote.writestr(f'{base}_mascara_todas_as_classes.png', mask)
        for arquivo, (_, camada, _) in zip(ARQUIVOS_CAMADAS, layers(mask)):
            imagem = BytesIO()
            camada.save(imagem, format='PNG')
            pacote.writestr(f'{base}_mascara_{arquivo}.png', imagem.getvalue())
    return f'{base}_mascaras.zip', stream.getvalue()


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


AVISO_TESTE = ('Estes valores valem só para esta imagem e não mudam a Raspberry. '
               'Para mudar a calibração do coletor, use Configuração → Calibração da visão computacional.')


def origem_calibracao(settings, device=None):
    """(calibração para os campos, tipo, texto da origem). Só decide o que aparece na tela; o cálculo não muda.

    tipo: 'confirmada' (salva no dispositivo e confirmada), 'nao_confirmada' (salva, diferente do padrão, sem
    confirmação) ou 'teste' (sem calibração do dispositivo ou igual ao padrão de ia/calibration.py)."""
    salva = settings.get('calibration') if device else None
    try:
        salva = validate(salva) if salva else None
    except ValueError:
        salva = None
    revisao = str(settings.get('revision') or '')[:8]
    sufixo = f' (revisão {revisao})' if revisao else ''
    sem_confirmacao = lambda c: {k: v for k, v in c.items() if k != 'enabled'}
    if salva and salva['enabled']:
        return salva, 'confirmada', f'Valores da calibração salva e confirmada do dispositivo {device}{sufixo}.'
    if salva and sem_confirmacao(salva) != sem_confirmacao(DEFAULT):
        return salva, 'nao_confirmada', (f'Valores da calibração salva do dispositivo {device}{sufixo}, ainda não '
                                         'confirmada: o nível em cm não é válido para o local até a confirmação.')
    origem = f'O dispositivo {device} não tem calibração do local' if device else 'Sem dispositivo conectado'
    return dict(DEFAULT), 'teste', (f'{origem}: os campos abaixo trazem os valores padrão de teste de ia/calibration.py, '
                                    'não uma calibração real. O nível em cm calculado com eles não representa o local.')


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
    inicial, tipo, origem = origem_calibracao(settings, client.device if client else None)
    with st.form('ia_analysis'):
        file = st.file_uploader('Imagem original (PNG ou JPEG, até 20 MB)', type=['png', 'jpg', 'jpeg'])
        (st.info if tipo == 'confirmada' else st.warning)(origem + ' ' + AVISO_TESTE)
        with st.expander('Calibração usada nesta análise (teste)', expanded=tipo != 'teste'):
            calibration = calibration_inputs(dict(calibration=inicial), 'ia_')
        process = st.form_submit_button('Processar imagem', type='primary')
    if process:
        st.session_state.pop('ia_result', None)
        try:
            backend._admin(token)
            validate(calibration)
            if file is None:
                raise ValueError('Selecione uma imagem.')
            if file.size > 20 * 1024 * 1024:   # 20 MB na convenção do Windows
                raise ValueError('Imagem maior que 20 MB.')
            content = file.getvalue()
            with st.spinner('Executando o modelo IARAH…'):
                st.session_state['ia_result'] = vision.analyze(content, calibration)
                st.session_state['ia_result']['source_name'] = file.name
        except (ValueError, OSError, subprocess.TimeoutExpired) as exc:
            st.error(str(exc))
    result = st.session_state.get('ia_result')
    if result:
        for column, name, label in zip(st.columns(3), ['image_base64', 'mask_base64', 'overlay_base64'], ['Imagem', 'Todas as classes', 'Sobreposição da IA']):
            with column:
                st.image(base64.b64decode(result[name]), caption=label, width='stretch')
        st.subheader('Máscara de cada camada detectada')
        try:
            for column, (name, layer, percentage) in zip(st.columns(4), layers(base64.b64decode(result['mask_base64']))):
                with column:
                    st.image(layer, caption=name, width='stretch')
                    st.metric(name, f'{percentage:.1f}%')
        except (OSError, ValueError):
            st.warning('Máscara inválida ou indisponível.')
        st.caption('Classes no plano de análise de 256 × 256 pixels. Azul: água · verde: vegetação · marrom: margem · preto: fundo. '
                   'Modelo: ' + str(result['analysis'].get('model_name') or 'não informado') + '. Imagens de arquivo recebem horário de processamento, não de captura.')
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
        try:
            nome_zip, pacote = mascaras_zip(result)
            st.download_button('Baixar máscaras (todas as classes e por camada)', pacote, nome_zip, 'application/zip')
        except (OSError, ValueError):
            st.warning('Máscara inválida; download indisponível.')
    if client and st.button('Enviar pendências da IA deste computador'):
        try:
            backend._admin(token)
            summary = vision.flush(client)
            st.info(f"Enviadas: {summary['enviados']} · Pendentes: {summary['envios_pendentes']}")
        except (OSError, ValueError, sqlite3.Error) as exc:
            st.error(str(exc))
