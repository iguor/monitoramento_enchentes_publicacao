"""Painel sem tela de login. Execute: python -m streamlit run app.py."""
import streamlit as st

from services.mock_backend import MockBackend
from ui.components import header, style
from ui.views import VIEWS

st.set_page_config(page_title="Monitoramento de Enchentes", page_icon="🌊", layout="wide")


def initialize():
    """Cria o serviço e uma sessão interna, sem solicitar credenciais."""
    if "backend" not in st.session_state:
        st.session_state.backend = MockBackend()
    backend = st.session_state.backend
    token = st.session_state.get("local_token")
    try:
        backend.current_user(token)
    except PermissionError:
        st.session_state.local_token = backend.open_local_session()
    # Remove estado de interface da versão antiga, se ainda existir na sessão.
    for key in ("authenticated", "user", "role", "token", "login_feedback"):
        st.session_state.pop(key, None)
    if st.session_state.get("navigation") not in VIEWS:
        st.session_state.navigation = "Home"


def main():
    """Abre Home e disponibiliza as seis páginas sem autenticação humana."""
    initialize()
    style()
    backend = st.session_state.backend
    token = st.session_state.local_token
    with st.sidebar:
        st.title("🌊 Enchentes")
        st.caption("Barra de mais opções")
        page = st.radio("Navegação", list(VIEWS), key="navigation", label_visibility="collapsed")
    header(page, "Raspberry Pi 4 · Câmera CSI · Estação experimental")
    try:
        VIEWS[page](backend, token)
    except PermissionError:
        st.error("Sessão indisponível. Atualize a página.")
    except (ConnectionError, TimeoutError, OSError):
        st.error("Não foi possível carregar os dados. Tente novamente em instantes.")


main()
