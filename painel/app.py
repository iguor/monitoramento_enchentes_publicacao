"""Painel funcional com autenticação local simulada e controle de perfis."""
import streamlit as st
import os
from services.mock_backend import MockBackend
from ui.components import header, style
from ui.views import VIEWS

st.set_page_config(page_title="Monitoramento de Enchentes", page_icon="🌊", layout="wide")
VERSION = "ia-tests-2026-10-09"


def initialize():
    # Invalida sessões técnicas da antiga versão sem login após troca de código.
    if st.session_state.get("app_version") != VERSION:
        st.session_state.clear()
        st.session_state.app_version = VERSION
    if "backend" not in st.session_state:
        st.session_state.backend = MockBackend(generate_data=False)
    for key,value in dict(authenticated=False,user=None,role=None,token=None).items():
        st.session_state.setdefault(key,value)


def clear_session():
    for key in list(st.session_state):
        if key not in ("backend","app_version"):
            del st.session_state[key]
    initialize()


def login():
    with st.container(key="login_shell"):
        st.title("Monitoramento de Enchentes")
        st.caption("Acesse o painel da estação de monitoramento.")
        with st.form("login",clear_on_submit=True):
            email=st.text_input("E-mail")
            password=st.text_input("Senha",type="password")
            submit=st.form_submit_button("Login",type="primary")
        if submit:
            result=st.session_state.backend.authenticate(email,password)
            if result is None:
                st.error("Acesso não permitido")
            else:
                st.session_state.update(authenticated=True,token=result["token"],user=result["user"],role=result["user"]["role"],login_feedback=True)
                st.rerun()


def main():
    initialize()
    style()
    if not st.session_state.authenticated:
        login()
        return
    backend,token=st.session_state.backend,st.session_state.token
    try:
        user=backend.current_user(token)
    except PermissionError:
        clear_session()
        st.rerun()
    st.session_state.user,st.session_state.role=user,user["role"]
    allowed=list(VIEWS)+["Análise IA"] if user["role"]=="ADM" else list(VIEWS)[:4]
    if st.session_state.get("navigation") not in allowed:
        st.session_state.navigation="Home"
    with st.sidebar:
        st.title("🌊 Enchentes")
        st.caption("Barra de mais opções")
        page=st.radio("Navegação",allowed,key="navigation",label_visibility="collapsed")
        source = st.selectbox('Dados exibidos', ['Testes IA recebidos', 'API do coletor'],
                              index=1 if os.environ.get('MONITORAMENTO_FONTE') == 'api' else 0,
                              key='data_source')
        st.caption('Versão: '+VERSION)
        st.divider()
        st.text(user["email"])
        st.caption(f"Permissão: {user['role']}")
        if st.button("Sair"):
            backend.logout(token)
            clear_session()
            st.rerun()
    header(page,"Monitoramento de enchentes · Estação experimental",user)
    if st.session_state.pop("login_feedback",False):
        st.success("Login realizado com sucesso.")
    try:
        endpoint = os.environ.get("MONITORAMENTO_API_URL", "").strip()
        if source == 'Testes IA recebidos':
            if page == 'Análise IA':
                from ui.vision import render as render_ia
                render_ia(None, backend, token)
            else:
                from ui.test_results import render as render_tests
                render_tests(page, backend, token)
            return
        if endpoint:
            from services.api_client import ApiClient
            from ui.connected import render
            try:
                client = ApiClient(endpoint, os.environ.get("MONITORAMENTO_DEVICE_ID", "pi-001"))
            except ValueError as exc:
                st.error(str(exc))
                return
            if page == "Análise IA":
                from ui.vision import render as render_ia
                render_ia(client, backend, token)
            else:
                render(page, client, backend, token)
        else:
            st.info('Configure MONITORAMENTO_API_URL para consultar o coletor, ou selecione Testes IA recebidos na barra lateral.')
    except PermissionError:
        st.error("Acesso não permitido")
    except (ConnectionError,TimeoutError,OSError):
        st.error("Não foi possível carregar os dados. Verifique a API e o túnel SSH e tente atualizar novamente.")


main()
