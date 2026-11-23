"""Painel com autenticação do protótipo/Firebase e controle de perfis."""
import streamlit as st
import os
from services.mock_backend import MockBackend
from ui.components import header, style
from ui.views import VIEWS

st.set_page_config(page_title="Monitoramento de Enchentes", page_icon="🌊", layout="wide")
# Marca do formato da sessão: trocá-la invalida as sessões abertas. A versão exibida é o commit do código.
VERSION = "fonte-unica-firebase-2026-10-10"


def initialize():
    # Invalida sessões técnicas da antiga versão sem login após troca de código.
    if st.session_state.get("app_version") != VERSION:
        st.session_state.clear()
        st.session_state.app_version = VERSION
    mode = os.environ.get('MONITORAMENTO_AUTH', 'local').lower()
    if mode not in ('local', 'firebase','prototype'):
        raise ValueError('MONITORAMENTO_AUTH deve ser local, firebase ou prototype')
    if st.session_state.get('auth_mode') != mode:
        for field in ('backend', 'token', 'user', 'role'):
            st.session_state.pop(field, None)
        st.session_state.authenticated = False
        st.session_state.auth_mode = mode
    if "backend" not in st.session_state:
        if mode == 'firebase':
            from services.firebase_backend import FirebaseBackend
            st.session_state.backend = FirebaseBackend()
        elif mode == 'prototype':
            from services.prototype_backend import PrototypeBackend
            st.session_state.backend=PrototypeBackend()
        else:
            st.session_state.backend = MockBackend(generate_data=False)
    for key,value in dict(authenticated=False,user=None,role=None,token=None).items():
        st.session_state.setdefault(key,value)


def clear_session():
    for key in list(st.session_state):
        if key not in ("backend","app_version","auth_mode"):
            del st.session_state[key]
    initialize()


def login():
    # O frontend preserva a expansão da sidebar após logout; escondê-la somente
    # nesta tela também remove o espaço vazio e o botão de reabertura.
    st.html('''<style>
    [data-testid="stSidebar"], [data-testid="stSidebarCollapsedControl"] {display:none !important;}
    </style>''')
    with st.container(key="login_shell"):
        st.title("Monitoramento de Enchentes")
        st.caption("Acesse o painel da estação de monitoramento.")
        with st.form("login",clear_on_submit=True):
            email=st.text_input("E-mail")
            password=st.text_input("Senha",type="password")
            submit=st.form_submit_button("Login",type="primary")
        if submit:
            if not email.strip() or not password:
                st.error('Preencha o e-mail e a senha.')
                return
            try:
                from services.login_attempt import authenticate
                with st.spinner('Verificando login… Aguarde até 30 segundos.', show_time=True):
                    result=authenticate(st.session_state.backend,email,password)
            except TimeoutError as exc:
                st.error(str(exc))
                return
            except ConnectionError:
                st.error('Não foi possível confirmar o login no Firebase. Verifique a conexão da Raspberry, as credenciais do servidor e a data/hora do sistema.')
                return
            if result is None:
                st.error("Acesso não permitido")
            else:
                st.session_state.update(authenticated=True,token=result["token"],user=result["user"],role=result["user"]["role"],login_feedback=True)
                st.rerun()


def main():
    try:
        initialize()
    except (ImportError, ValueError, OSError):
        st.error('Configuração Firebase incompleta. Execute deploy/firebase_setup.py --configure e confira as dependências.')
        return
    style()
    if not st.session_state.authenticated:
        login()
        return
    backend,token=st.session_state.backend,st.session_state.token
    try:
        from services.login_attempt import current_user
        with st.spinner('Verificando sessão…', show_time=True):
            user=current_user(backend,token)
    except (ConnectionError, TimeoutError):
        st.error("Não foi possível verificar a sessão Firebase. Tente novamente quando a conexão voltar.")
        if st.button('Voltar ao login'):
            backend.logout(token)
            clear_session()
            st.rerun()
        return
    except PermissionError:
        clear_session()
        st.rerun()
    st.session_state.user,st.session_state.role=user,user["role"]
    # Listas explícitas por papel: a Galeria é visível para ADM e visitante.
    visitor=["Home","Dashboard","Galeria","Informações do Dispositivo","Logs"]
    allowed=visitor+["Configuração","Recursos","Análise IA"] if user["role"]=="ADM" else visitor
    if st.session_state.get("navigation") not in allowed:
        st.session_state.navigation="Home"
    with st.sidebar:
        st.title("🌊 Enchentes")
        st.caption("Barra de mais opções")
        page=st.radio("Navegação",allowed,key="navigation",label_visibility="collapsed")
        # Com login Firebase (Pi e nuvem) a única fonte é o Firebase; o seletor só existe no modo local de desenvolvimento.
        if st.session_state.auth_mode in ('firebase','prototype') or os.environ.get('MONITORAMENTO_DEPLOYMENT') == 'cloud':
            source = 'Firebase'
            st.session_state['data_source'] = source
            st.caption('Dados: Firebase (Realtime Database)')
        else:
            choices = ['Testes IA recebidos', 'API do coletor']
            if st.session_state.get('data_source') not in choices:
                st.session_state.pop('data_source', None)
            requested = {'api':'API do coletor'}.get(os.environ.get('MONITORAMENTO_FONTE'))
            source = st.selectbox('Dados exibidos', choices, index=choices.index(requested) if requested in choices else 0, key='data_source')
        st.caption('Login: ' + user.get('auth_provider',st.session_state.auth_mode))
        from services.versao import versao_codigo
        st.caption('Versão: ' + versao_codigo())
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
        if page == 'Galeria' and source != 'Firebase':
            st.info('A Galeria consulta as miniaturas guardadas no Firebase. Selecione a fonte Firebase para usá-la.')
            return
        if source == 'Testes IA recebidos':
            if page == 'Análise IA':
                from ui.vision import render as render_ia
                render_ia(None, backend, token)
            else:
                from ui.test_results import render as render_tests
                render_tests(page, backend, token)
            return
        if source == 'Firebase':
            from services.firebase_client import FirebaseClient
            from ui.connected import render
            reader=backend
            if st.session_state.auth_mode == 'prototype':
                from services.prototype_backend import CloudReader
                reader=CloudReader(backend)
            client = FirebaseClient(reader, token, os.environ.get('MONITORAMENTO_DEVICE_ID', 'pi-001'))
            if page == 'Análise IA':
                from ui.vision import render as render_ia
                render_ia(client, backend, token)
            elif page == 'Galeria':
                # Fora do fragmento de 10 s: as miniaturas só são baixadas ao mudar filtro ou página.
                from ui.gallery import render as render_gallery
                render_gallery(client, admin=user['role'] == 'ADM')
            else:
                render(page, client, backend, token)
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
    except ValueError:
        st.error('Configuração incompleta. Na nuvem, preencha os Secrets conforme docs/RASPBERRY_COMPLETA.md.')
    except (ConnectionError,TimeoutError,OSError):
        st.error("Não foi possível carregar os dados. Verifique a API e o túnel SSH e tente atualizar novamente.")


from settings import load_secrets
load_secrets()
main()
