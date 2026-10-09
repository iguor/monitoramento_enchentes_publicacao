"""Páginas abastecidas pelos arquivos reais de testes recebidos."""
import streamlit as st
from services import test_results as data


def comparison(path):
    for col, image, label in zip(st.columns(3), data.parts(path),
                                  ['Imagem do teste', 'Segmentação prevista', 'Anotação de referência']):
        with col:
            st.image(image, caption=label, width='stretch')


def render(page, backend, token):
    backend.current_user(token)
    st.caption('Fonte: arquivos de testes recebidos da equipe IARAH.')
    if page == 'Recursos':
        from ui.views import resources
        resources(backend, token)
        return
    if page == 'Configuração':
        from ui.vision import calibration_inputs
        from ia.calibration import DEFAULT, validate
        backend._admin(token)
        st.subheader('Calibração para novas análises')
        with st.form('test_calibration'):
            calibration = calibration_inputs({'calibration': st.session_state.get('local_ia_calibration', DEFAULT)}, 'local_cal_')
            save = st.form_submit_button('Salvar calibração')
        if save:
            try:
                st.session_state['local_ia_calibration'] = validate(calibration)
                st.success('Calibração salva para a tela Análise IA.')
            except ValueError as exc:
                st.error(str(exc))
        return
    if page == 'Informações do Dispositivo':
        st.subheader('Modelo utilizado nos testes')
        st.write('U-Net · TensorFlow Lite · entrada RGB 256 × 256 · quatro classes')
        st.write('Classes: fundo, vegetação, margem e água.')
        st.info('Estes arquivos são testes de imagens. Não há telemetria da Raspberry vinculada a eles.')
        st.metric('Imagens de teste disponíveis', len(data.samples()))
        return
    samples = data.samples()
    if not samples:
        st.error('Nenhuma imagem encontrada em ia/RESULTADOS_TESTES.')
        return
    metrics = data.metrics()
    if page == 'Home':
        st.subheader('Resultado de segmentação')
        selected = st.selectbox('Teste exibido', samples, format_func=lambda p: 'Teste '+p.stem.split('_')[-1])
        comparison(selected)
        st.caption('Previsão e referência são as imagens fornecidas pela equipe. A escala de cores segue as montagens originais.')
        st.subheader('Outros testes')
        for col, path in zip(st.columns(3), [p for p in samples if p != selected][:3]):
            with col:
                st.image(data.parts(path)[0], caption='Teste '+path.stem.split('_')[-1], width='stretch')
        a,b = st.columns(2)
        a.metric('Testes recebidos', len(samples))
        b.metric('IoU da água informado', f"{metrics.loc[metrics.Classe == 'Água', 'IoU'].iloc[0]:.4f}")
        st.info('Os testes recebidos não contêm alturas em centímetros nem horários de captura. Esses valores serão exibidos quando houver medições calibradas.')
    elif page == 'Dashboard':
        st.subheader('Desempenho da segmentação')
        st.bar_chart(metrics.set_index('Classe'), y='IoU')
        st.dataframe(metrics, hide_index=True, width='stretch')
        st.caption('Métricas informadas no CSV entregue pela equipe; não recalculadas a partir das montagens.')
        st.subheader('Comparação dos experimentos')
        experiments = data.experiments()
        st.dataframe(experiments, hide_index=True, width='stretch')
        st.download_button('Baixar métricas (CSV)', metrics.to_csv(index=False).encode('utf-8-sig'), 'iou_por_classe.csv', 'text/csv')
    elif page == 'Logs':
        files, accesses = st.tabs(['Arquivos de testes', 'Acessos ao painel'])
        with files:
            st.dataframe(data.inventory(), hide_index=True, width='stretch')
            st.info('Os arquivos recebidos não incluem logs de execução ou alertas de nível.')
        with accesses:
            from ui.components import table
            table(backend.logs(token, 'acessos'))
