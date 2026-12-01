"""Máscaras da captura na Galeria (item 19): baixadas do Storage só no clique, com as 4 camadas e a % de cada uma."""
import base64
import streamlit as st
from services.originais_lote import horario

SEM_MASCARA = ('Esta captura ainda não tem máscara no Storage. As máscaras são guardadas desde a atualização da API do '
               'item 19; as anteriores são completadas pelo reprocessamento dos originais (mascaras_historico.py).')
FALHA = 'Não foi possível baixar a máscara agora (Storage indisponível). Tente de novo.'


def ver(client, item):
    """"Ver máscaras": 1 download de ~1,2 KB (cache MASCARAS); depois, as camadas e "Baixar máscaras (ZIP)"
    com o mesmo conteúdo do ZIP da Análise IA (todas as classes e uma por camada)."""
    from services.firebase_client import MascaraAusente
    from segmentation_media import layers
    if getattr(client, 'originals_available', False) is not True or not hasattr(client, 'mascara'):
        return
    name = item['id']
    abertas = st.session_state.setdefault('mascaras_abertas', set())
    if name not in abertas:
        vaga = st.empty()
        if not vaga.button('Ver máscaras', key='galeria_mascaras_'+name):
            return
        vaga.empty()
        abertas.add(name)
    try:
        png = client.mascara(name, item['timestamp_ms'])
        camadas = layers(png)
    except MascaraAusente:
        st.info(SEM_MASCARA)
        return
    except PermissionError:
        raise
    except (OSError, ValueError):
        abertas.discard(name)
        st.warning(FALHA)
        return
    st.image(png, caption='Todas as classes (plano 256 × 256)', width='stretch')
    for coluna, (nome, camada, pct) in zip(st.columns(4), camadas):
        with coluna:
            st.image(camada, caption=nome, width='stretch')
            st.metric(nome, f'{pct:.1f}%')
    from ui.vision import mascaras_zip
    base = f"{client.device}_{horario(item['timestamp_ms']).strftime('%Y-%m-%d_%H-%M-%S')}_{name}"
    arquivo, pacote = mascaras_zip(dict(mask_base64=base64.b64encode(png).decode(), source_name=base))
    st.download_button('Baixar máscaras (ZIP)', pacote, arquivo, 'application/zip', key='galeria_mascaras_zip_'+name,
                       on_click='ignore')
