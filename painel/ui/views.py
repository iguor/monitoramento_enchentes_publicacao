"""Seis páginas. As duas páginas administrativas validam o perfil na entrada."""
import pandas as pd
import streamlit as st

from ui.components import csv_bytes, frame_image, table, timestamp


def home(backend, token):
    images = backend.recent_images(token)
    device, config = backend.device(token), backend.settings(token)
    gallery, status = st.columns([1.55,1], gap="large")
    with gallery:
        with st.container(border=True):
            st.subheader("Última imagem tirada pela aplicação")
            if not images:
                st.info("Nenhuma imagem disponível.")
            else:
                latest = images[0]
                st.image(frame_image(latest["level_cm"]), width="stretch")
                st.caption(f"{latest['description']} · {timestamp(latest['timestamp'])}")
                for col, item, label in zip(st.columns(3), images[1:],
                        ["Penúltima imagem", "Antepenúltima imagem", "Pré-antepenúltima imagem"]):
                    with col:
                        st.image(frame_image(item["level_cm"], item["asset_index"]), width="stretch")
                        st.caption(label)
                        st.caption(timestamp(item["timestamp"]))
    with status:
        with st.container(border=True):
            st.subheader("Processamento das imagens")
            a,b = st.columns(2)
            a.metric("Tempo de processamento", f"{device['processing_ms']} ms")
            b.metric("Processadas", f"{device['processed']:,}".replace(",", "."))
            a.metric("Erros", device["errors"])
            b.metric("Sincronização com banco", device["synced"], help="Quantidade de registros; não representa porcentagem.")
            a.metric("Dias de armazenamento local", device["retention_days"])
            b.metric("Em fila", device["queue"])
            st.caption(f"Em armazenamento local: {device['local']} imagens. Os logs mostram apenas os últimos registros.")
        with st.container(border=True):
            st.subheader("Status do dispositivo")
            if device["database"] == "Online":
                st.success("Comunicação com banco online")
            else:
                st.error("Banco indisponível • aguardando sincronização")
            st.metric("Nível de água configurado", f"{config['critical_level_cm']:.1f} cm")
            st.caption(f"Última medição: {timestamp(device['last_seen'])}")


def dashboard(backend, token):
    options = {"Últimas 6 horas": 6, "Últimas 24 horas": 24,
               "Últimos 3 dias": 72, "Últimos 7 dias": 168}
    choice = st.selectbox("Intervalo de tempo", list(options), index=1)
    if st.button("Atualizar dados"):
        added = backend.refresh(token)
        st.success(f"Histórico atualizado: {added} novo(s) intervalo(s)." if added else "Histórico consultado. Nenhum novo intervalo de 2 minutos disponível.")
    history = backend.measurements(token, options[choice])
    config = backend.settings(token)
    if history.empty:
        st.info("Nenhuma medição disponível no período.")
    else:
        a,b,c = st.columns(3)
        current = float(history.iloc[-1].nivel_cm)
        a.metric("Nível atual", f"{current:.1f} cm")
        b.metric("Máximo no período", f"{history.nivel_cm.max():.1f} cm")
        c.metric("Limite crítico", f"{config['critical_level_cm']:.1f} cm")
        if current >= config["critical_level_cm"]:
            st.error("Nível atingiu o limite crítico.")
        else:
            st.success("Nível abaixo do limite crítico.")
        chart = history.copy()
        chart["timestamp"] = chart.timestamp.dt.tz_convert("America/Sao_Paulo").dt.tz_localize(None)
        chart = chart.rename(columns={"timestamp":"Horário de Brasília", "nivel_cm":"Nível estimado (cm)"})
        chart["Limite crítico (cm)"] = config["critical_level_cm"]
        st.line_chart(chart.set_index("Horário de Brasília"),color=["#4A8CAF","#9782C5"],height=330)
        st.caption("Horários de Brasília • intervalo entre medições: 2 minutos.")
        st.download_button("Exportar medições (CSV)",csv_bytes(history),"medicoes.csv","text/csv")
    st.subheader("Últimas imagens processadas")
    table(backend.logs(token, "processamento").head(10))


def device_info(backend, token):
    info = backend.device(token)
    with st.container(border=True):
        st.subheader(info["model"])
        a,b,c = st.columns(3)
        a.metric("Câmera", info["camera"])
        b.metric("Temperatura do processador", f"{info['cpu_c']:.0f} °C")
        c.metric("Tempo de resposta", f"{info['response_ms']} ms")
        st.caption(f"Raspberry Pi Camera Module v2 · Firmware {info['firmware']} · Identificador {info['id']}")
        st.caption(f"Última comunicação: {timestamp(info['last_seen'])}")
        st.info("Tempo de resposta total e tempo de processamento são métricas distintas.")


def logs(backend, token):
    for tab, kind in zip(st.tabs(["Processamento", "Acessos ao painel", "Alertas de transbordamento"]),
                         ["processamento", "acessos", "alertas"]):
        with tab:
            table(backend.logs(token, kind))
            if kind == "alertas":
                st.caption("Cada evento conserva o limite configurado no momento do registro.")


def require_admin(backend, token):
    if backend.current_user(token)["role"] != "ADM":
        raise PermissionError("Acesso não permitido")


def configuration(backend, token):
    require_admin(backend, token)
    config = backend.settings(token)
    with st.container(border=True):
        st.subheader("Calibração da visão computacional")
        st.caption("A relação representa quantos pixels correspondem a 1 metro na região calibrada.")
        with st.form("calibration"):
            ppm = st.number_input("Relação pixel/metro (px/m)", min_value=0.01,
                                  value=config["pixels_per_meter"], step=1.0)
            critical = st.number_input("Linha de limite — nível crítico (cm)", min_value=0.01,
                                       value=config["critical_level_cm"], step=1.0)
            submit = st.form_submit_button("Salvar configuração", type="primary")
        if submit:
            try:
                backend.save_settings(token, ppm, critical)
            except ValueError as exc:
                st.error(str(exc))
            else:
                st.success("Configuração salva nesta sessão.")
        st.caption("O limite é uma altura física em centímetros, não uma coordenada vertical da imagem. As alterações aparecem na Home e no Dashboard.")
        with st.expander("Referência para integração com a câmera"):
            st.write("Em uma região com escala linear: nível_cm = (y_zero − y_água) × 100 / pixels_por_metro. O eixo y cresce para baixo; y_zero precisa ser obtido na calibração física.")
            st.write("A linha crítica da imagem será y_zero − limite_cm × pixels_por_metro / 100. A câmera deve corrigir perspectiva/distorção antes da conversão. Este painel apenas armazena os parâmetros; não recalcula medições passadas.")


def resources(backend, token):
    require_admin(backend, token)
    if message := st.session_state.pop("user_feedback", None):
        st.success(message)
    users = backend.list_users(token)
    st.subheader("Gestão de usuários")
    st.dataframe(pd.DataFrame(users)[["name","email","role"]].rename(
        columns={"name":"Nome","email":"E-mail","role":"Permissão"}), hide_index=True)
    add, remove = st.tabs(["Adicionar usuário", "Remover usuário"])
    with add:
        with st.form("add_user", clear_on_submit=True):
            name = st.text_input("Nome")
            email = st.text_input("E-mail do novo usuário")
            password = st.text_input("Senha inicial", type="password")
            role = st.selectbox("Perfil", ["Visitante", "ADM"])
            submitted = st.form_submit_button("Adicionar usuário", type="primary")
        if submitted:
            try:
                backend.add_user(token, name, email, password, role)
            except ValueError as exc:
                st.error(str(exc))
            else:
                st.session_state.user_feedback = "Usuário cadastrado no Firebase." if getattr(backend, "remote_accounts", False) else "Usuário cadastrado nesta sessão."
                st.rerun()
    with remove:
        targets = {u["uid"]: u for u in users if u["role"] == "Visitante"}
        st.caption("Administradores são protegidos contra remoção nesta versão.")
        if not targets:
            st.info("Não há visitantes para remover.")
        else:
            with st.form("delete_user"):
                uid = st.selectbox("Usuário a remover", list(targets),
                                   format_func=lambda uid: targets[uid]["email"])
                confirm = st.checkbox("Confirmo a remoção do usuário selecionado")
                submitted = st.form_submit_button("Remover usuário")
            if submitted:
                if not confirm:
                    st.error("Marque a confirmação para remover o usuário.")
                else:
                    try:
                        backend.delete_user(token, uid)
                    except ValueError as exc:
                        st.error(str(exc))
                    else:
                        st.session_state.user_feedback = "Usuário removido."
                        st.rerun()


VIEWS = {"Home": home, "Dashboard": dashboard, "Informações do Dispositivo": device_info,
         "Logs": logs, "Configuração": configuration, "Recursos": resources}
