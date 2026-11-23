"""Configuração → Calibração sobre a foto original (ADM): marcação em pixels da original, conversão para o
plano 256 × 256, desenho para conferência e gravação pelo mesmo save_configuration."""
from io import BytesIO
import pandas as pd
from PIL import Image, UnidentifiedImageError
import streamlit as st
from services.calibracao_original import MarcacaoOriginal, converter, de_calibracao, desenhar

CHAVE_ID = 'calibracao_id'          # preenchido por "Usar na calibração" na Galeria
ESTADO = 'calibracao_original'
AVISO_ENQUADRAMENTO = ('Esta calibração só vale para o enquadramento da captura escolhida: se a câmera mudar de posição, '
                       'de zoom ou de ângulo, marque de novo sobre uma captura nova.')
AVISO_PI = ('A Raspberry só aplica a calibração salva quando estiver ligada e conectada: desligada, ela passa a usá-la '
            'quando for religada (lê a configuração ao iniciar e a cada 5 minutos).')


def usar_na_calibracao(item):
    """Botão da janela "Detalhes" (só ADM): guarda o id para a Configuração."""
    if st.button('Usar na calibração', key='galeria_calibrar_'+item['id']):
        st.session_state[CHAVE_ID] = item['id']
    if st.session_state.get(CHAVE_ID) == item['id']:
        st.caption('Captura escolhida para a calibração: abra Configuração → "Calibração da visão computacional" → '
                   '"Sobre a foto original".')


def _carregar(client, origem, digitado):
    """(id, bytes) do original escolhido; ValueError/OSError com mensagem."""
    if origem == 'Última captura':
        resumo = client.summary() or {}
        ultima = resumo.get('ultima') or {}
        if not ultima.get('id'):
            raise ValueError('Ainda não há captura publicada para este dispositivo.')
        if ultima.get('acquisition') not in (None, 'camera'):
            raise ValueError('A última análise não é uma captura da câmera; escolha uma captura pelo id na Galeria.')
        nome = ultima['id']
    else:
        nome = (digitado or '').strip()
        if not nome:
            raise ValueError('Informe o id da captura (botão "Usar na calibração" em Detalhes, na Galeria).')
    return nome, client.original(nome)


def _campos(m, chave):
    """Formulário com os valores em pixels da foto original; devolve a MarcacaoOriginal digitada."""
    num = lambda col, rotulo, valor, maximo, k: col.number_input(rotulo, min_value=0.0, max_value=float(maximo),
                                                                value=float(valor), step=1.0, format='%.3f', key=chave+k)
    st.markdown('**Referência física (duas marcas de uma régua ou fiadas medidas)**')
    a, b, c, d, e = st.columns(5)
    ax, ay = num(a, 'Marca A: X', m.marca_a[0], m.largura, 'ax'), num(b, 'Marca A: Y', m.marca_a[1], m.altura, 'ay')
    bx, by = num(c, 'Marca B: X', m.marca_b[0], m.largura, 'bx'), num(d, 'Marca B: Y', m.marca_b[1], m.altura, 'by')
    distancia = e.number_input('Distância real (cm)', min_value=0.1, max_value=100000.0, value=max(.1, float(m.distancia_cm)),
                               key=chave+'dist')
    st.markdown('**Linha de referência e nível conhecido nela**')
    a, b = st.columns(2)
    ref = num(a, 'Linha de referência: Y', m.referencia_y, m.altura, 'ref')
    nivel = b.number_input('Nível conhecido na linha (cm)', min_value=0.0, max_value=100000.0,
                           value=float(m.nivel_referencia_cm), key=chave+'nivel')
    st.markdown('**Região analisada (ROI), fim exclusivo**')
    cols = st.columns(4)
    roi = [num(col, rotulo, valor, maximo, k) for col, rotulo, valor, maximo, k in zip(
        cols, ('X inicial', 'Y inicial', 'X final', 'Y final'), m.roi, (m.largura, m.altura, m.largura, m.altura),
        ('x1', 'y1', 'x2', 'y2'))]
    confianca = st.number_input('Probabilidade mínima para classificar água', min_value=.25, max_value=1.,
                                value=float(m.min_confidence), key=chave+'conf')
    confirmado = st.checkbox('Confirmo que estes valores foram calibrados para esta imagem/câmera', value=m.enabled,
                             key=chave+'enabled')
    return MarcacaoOriginal(m.largura, m.altura, (ax, ay), (bx, by), distancia, ref, nivel, tuple(roi), confianca, confirmado)


def _tabela(m, r):
    c, p = r['calibracao'], r['plano']
    f = lambda v: f'{v:.2f}'.rstrip('0').rstrip('.')
    linhas = [
        ('Marca A (X, Y)', f'{f(m.marca_a[0])}, {f(m.marca_a[1])}', f"{f(p['marca_a'][0])}, {f(p['marca_a'][1])}"),
        ('Marca B (X, Y)', f'{f(m.marca_b[0])}, {f(m.marca_b[1])}', f"{f(p['marca_b'][0])}, {f(p['marca_b'][1])}"),
        ('Pixels por centímetro', f"{r['resolucao']['px_por_cm_original']:.3f}", f"{c['pixels_per_cm']:.4f}"),
        ('Linha de referência Y', f(m.referencia_y), f"{c['reference_y']:.3f}"),
        ('Nível conhecido na linha (cm)', f(m.nivel_referencia_cm), f(c['reference_level_cm'])),
        ('ROI (X1, Y1, X2, Y2)', ', '.join(f(v) for v in m.roi), ', '.join(str(v) for v in c['roi'])
         + '  (de ' + ', '.join(f(v) for v in p['roi']) + ')'),
    ]
    st.table(pd.DataFrame(linhas, columns=['Valor', f'Foto original ({m.largura} × {m.altura})', 'Plano 256 × 256 (gravado)'])
             .set_index('Valor'))


def secao(client, backend, token, chave_config):
    """Dentro do expander de calibração, no modo "Sobre a foto original"."""
    st.warning(AVISO_ENQUADRAMENTO)
    st.info(AVISO_PI)
    if getattr(client, 'originals_available', False) is not True:
        st.info('Originais não configurados neste painel (bucket do Storage nos Secrets). Use as coordenadas do plano 256 × 256.')
        return
    estado = st.session_state.setdefault(ESTADO, {})
    origem = st.radio('Captura', ['Última captura', 'Id da Galeria'], horizontal=True, key='calibracao_origem',
                      index=1 if st.session_state.get(CHAVE_ID) else 0)
    digitado = st.text_input('Id da captura', value=st.session_state.get(CHAVE_ID, ''), key='calibracao_id_digitado') \
        if origem == 'Id da Galeria' else None
    if st.button('Carregar original', key='calibracao_carregar'):
        from services.firebase_client import OriginalAusente
        try:
            nome, conteudo = _carregar(client, origem, digitado)
            imagem = Image.open(BytesIO(conteudo))
            imagem.load()
        except OriginalAusente:
            st.info('Esta captura não tem original no Storage; escolha outra na Galeria.')
            return
        except (ValueError, UnidentifiedImageError) as exc:
            st.error(str(exc) or 'Original inválido.')
            return
        except PermissionError:
            raise
        except OSError:
            st.warning('Não foi possível baixar o original agora (Storage indisponível). Tente de novo.')
            return
        estado.clear()
        estado.update(id=nome, conteudo=conteudo, tamanho=imagem.size)
    if 'conteudo' not in estado:
        st.caption('O original só é baixado ao clicar em "Carregar original".')
        return
    largura, altura = estado['tamanho']
    st.caption(f"Captura {estado['id']} · foto original de {largura} × {altura} px (lida da própria imagem).")
    atual = st.session_state[chave_config].get('calibration')
    inicial = de_calibracao(atual, largura, altura)
    chave = f"calori_{estado['id']}_"
    with st.form('calibracao_original_form'):
        marcacao = _campos(inicial, chave)
        conferir = st.form_submit_button('Converter e desenhar')
    if conferir:
        try:
            estado['resultado'] = (marcacao, converter(marcacao))
        except ValueError as exc:
            estado.pop('resultado', None)
            st.error(str(exc) + ' Nada foi salvo.')
    if 'resultado' not in estado:
        st.caption('Preencha os valores e clique em "Converter e desenhar" para conferir antes de salvar.')
        return
    m, r = estado['resultado']
    _tabela(m, r)
    res = r['resolucao']
    texto = (f"Teste de resolução: 10 cm de régua ocupam {res['px_em_10_cm']:.1f} px de altura na foto original "
             f"(mínimo {res['minimo_px']} px).")
    (st.success if res['aprovado'] else st.error)(texto + (' Aprovado.' if res['aprovado'] else ' Reprovado: aproxime a câmera ou use uma referência maior.'))
    for aviso in r['avisos']:
        st.warning(aviso)
    original, plano = desenhar(Image.open(BytesIO(estado['conteudo'])), m, r['calibracao'])
    a, b = st.columns([3, 1])
    a.image(original, caption='Foto original: referência (branco), marcas (vermelho) e ROI (amarelo)', width='stretch')
    b.image(plano, caption='Plano 256 × 256 com os valores convertidos', width='stretch')
    if not res['aprovado']:
        st.caption('Com a resolução reprovada a calibração ainda pode ser salva, mas o nível estimado terá pouca precisão.')
    if st.button('Salvar calibração no coletor', key='calibracao_original_salvar', type='primary'):
        backend._admin(token)
        current = st.session_state[chave_config]
        saved = client.save_configuration(current['revision'], current['interval_seconds'], current['critical_level_cm'],
                                          r['calibracao'])
        st.session_state[chave_config] = saved
        estado.pop('resultado', None)
        st.success('Calibração salva no formato do plano 256 × 256. ' + AVISO_PI)
