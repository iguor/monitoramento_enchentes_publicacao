"""Telas que apresentam somente registros recebidos do coletor."""
from io import BytesIO
import pandas as pd
from PIL import Image, UnidentifiedImageError
import streamlit as st
from ui.components import table, timestamp, csv_bytes


def show_image(client, row):
    try:
        picture = Image.open(BytesIO(client.image(row['id'])))
        picture.load()
        st.image(picture, width="stretch")
        st.caption(f"{timestamp(row['timestamp'])} · {row['nivel_cm']:.1f} cm")
    except (OSError, UnidentifiedImageError, ValueError):
        st.warning("Não foi possível carregar esta imagem.")


def render(page, client, backend, token):
    if page == "Configuração":
        remote_configuration(client, backend, token)
        return
    if page == "Recursos":
        from ui.views import resources
        st.caption("Contas locais do painel, válidas nesta sessão.")
        resources(backend, token)
        return
    live_data(page, client, backend, token)


def remote_configuration(client, backend, token):
    if backend.current_user(token)["role"] != "ADM":
        raise PermissionError("Acesso não permitido")
    st.subheader("Configuração do coletor")
    st.caption("Os valores são salvos na Raspberry. O limite será usado nas próximas medições; registros anteriores permanecem iguais.")
    key = "remote_config:" + client.endpoint + ":" + client.device
    if st.button("Recarregar configuração"):
        st.session_state.pop(key, None)
        for field in ("interval", "limit"):
            st.session_state.pop(key + field, None)
    try:
        if key not in st.session_state:
            st.session_state[key] = client.configuration()
        settings = st.session_state[key]
        st.caption(f"Dispositivo: {client.device} · Histerese: {settings['hysteresis_cm']} cm")
        with st.form("remote_configuration"):
            interval = st.number_input("Intervalo de coleta (segundos)", min_value=1.0, max_value=86400.0, value=float(settings["interval_seconds"]), key=key + "interval")
            limit = st.number_input("Limite crítico (cm)", min_value=0.01, max_value=100000.0, value=float(settings["critical_level_cm"]), key=key + "limit")
            submitted = st.form_submit_button("Salvar no coletor")
        if submitted:
            if limit <= settings["hysteresis_cm"]:
                st.error("O limite crítico deve ser maior que a histerese.")
                return
            backend._admin(token)
            saved = client.save_configuration(settings["revision"], interval, limit)
            st.session_state[key] = saved
            st.success("Configuração salva na Raspberry. O coletor ativo a utiliza nas próximas medições; salvar não inicia um coletor parado.")
        st.caption("O coletor verifica mudanças durante a espera entre ciclos. Envios em andamento podem atrasar a aplicação. Sem confirmação de execução remota nesta versão.")
    except ValueError as exc:
        st.error(str(exc))


@st.fragment(run_every="10s")
def live_data(page, client, backend, token):
    # Trata erros dentro do fragmento, inclusive nas execuções do temporizador.
    try:
        backend.current_user(token)
        render_data(page, client, backend, token)
    except PermissionError:
        st.error("Sessão encerrada. Entre novamente no painel.")
    except (ConnectionError, TimeoutError, OSError):
        st.error("API indisponível. Verifique se o serviço da API está iniciado na Raspberry e se o túnel SSH está aberto. Se você parou os serviços, este aviso é esperado. Nova tentativa automática em 10 segundos.")


def render_data(page, client, backend, token):
    st.caption("Atualização automática a cada 10 segundos enquanto esta página estiver aberta.")
    st.button("Atualizar dados")
    data = client.readings()
    st.caption(f"Fonte: API · dispositivo {client.device} · leituras de teste enviadas pelo coletor")
    if data.get("truncated"):
        st.warning("Exibindo até 10.000 registros recentes. A consulta e a exportação estão limitadas a esse conjunto.")
    if not data["readings"]:
        st.info("Nenhuma medição recebida para este dispositivo.")
        return
    try:
        frame = pd.DataFrame(data["readings"])
        frame["timestamp"] = pd.to_datetime(frame.timestamp, utc=True)
        frame = frame.sort_values("timestamp")
        last = frame.iloc[-1]
    except (ValueError, AttributeError, KeyError) as exc:
        raise ConnectionError("Formato de dados inválido") from exc
    if page == "Home":
        st.subheader("Última imagem recebida")
        show_image(client, last)
        for col, (_, row) in zip(st.columns(3), frame.iloc[:-1].tail(3).iloc[::-1].iterrows()):
            with col:
                show_image(client, row)
        a,b = st.columns(2)
        a.metric("Medições carregadas", len(frame))
        b.metric("Limite da última medição", f"{last.critical_level_cm:.1f} cm")
        st.success("Conexão com a API disponível")
        st.caption("Tempo de processamento, erros e armazenamento local não são enviados pelo coletor.")
    elif page == "Dashboard":
        periods = {"Últimas 6 horas":6, "Últimas 24 horas":24, "Últimos 3 dias":72, "Últimos 7 dias":168}
        choice = st.selectbox("Intervalo de tempo", list(periods), index=1)
        now = pd.Timestamp.now(tz="UTC")
        selected = frame[(frame.timestamp >= now-pd.Timedelta(hours=periods[choice])) & (frame.timestamp <= now)]
        if selected.empty:
            st.info("Nenhuma medição no período selecionado.")
            return
        a,b,c = st.columns(3)
        a.metric("Último nível recebido", f"{selected.iloc[-1].nivel_cm:.1f} cm")
        b.metric("Máximo no período", f"{selected.nivel_cm.max():.1f} cm")
        c.metric("Limite da última medição", f"{selected.iloc[-1].critical_level_cm:.1f} cm")
        chart = selected[["timestamp","nivel_cm","critical_level_cm"]].copy()
        chart.timestamp = chart.timestamp.dt.tz_convert("America/Sao_Paulo").dt.tz_localize(None)
        st.line_chart(chart.set_index("timestamp").rename(columns={"nivel_cm":"Nível (cm)","critical_level_cm":"Limite (cm)"}))
        st.caption("Horários de Brasília. O limite acompanha a configuração de cada registro recebido.")
        st.download_button("Exportar medições (CSV)", csv_bytes(selected), "medicoes.csv", "text/csv")
        table(selected.tail(10).iloc[::-1])
    elif page == "Informações do Dispositivo":
        st.metric("Dispositivo", client.device)
        st.write("Última medição recebida:", timestamp(last.timestamp))
        age = pd.Timestamp.now(tz="UTC") - last.timestamp
        if age > pd.Timedelta(minutes=5):
            st.warning("A última medição tem mais de cinco minutos. Verifique coletor e sincronização.")
        st.info("Câmera, temperatura e tempo de resposta do hardware não são informados nesta versão. A disponibilidade da API não confirma que o coletor está ativo.")
    elif page == "Logs":
        processing, accesses, alerts = st.tabs(["Registros recebidos", "Acessos ao painel", "Alertas do coletor"])
        with processing:
            table(frame.iloc[::-1])
        with accesses:
            table(backend.logs(token, "acessos"))
        with alerts:
            table(frame.loc[frame.alert_triggered == True].iloc[::-1])
            st.caption("Eventos enviados pelo coletor; não representam notificações externas.")
