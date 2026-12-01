"""Telas que apresentam somente registros recebidos do coletor."""
from dataclasses import dataclass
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
        st.caption("Contas Firebase." if getattr(backend, "remote_accounts", False) else "Contas locais do painel, válidas nesta sessão.")
        resources(backend, token)
        return
    # Período fora do fragmento de 10 s: a página não se redesenha enquanto o usuário digita.
    live_data(page, client, backend, token, period_selection(page, client))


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
        from ui.vision import calibration_inputs
        with st.expander('Calibração da visão computacional'):
            st.write('A escala deve ser obtida de uma referência física no plano de análise. Alterar a posição da câmera exige recalibrar.')
            modos = ['Coordenadas do plano 256 × 256', 'Sobre a foto original']
            from ui.calibracao import CHAVE_ID
            modo = st.radio('Entrada dos valores', modos, horizontal=True, key='calibracao_modo',
                            index=1 if st.session_state.get(CHAVE_ID) else 0)
            if modo == modos[1]:
                from ui.calibracao import secao
                secao(client, backend, token, key)
                save_calibration = False
            else:
                with st.form('remote_calibration'):
                    calibration = calibration_inputs(st.session_state[key], key+'cal_')
                    save_calibration = st.form_submit_button('Salvar calibração no coletor')
            if save_calibration:
                backend._admin(token)
                current = st.session_state[key]
                saved = client.save_configuration(current['revision'], current['interval_seconds'], current['critical_level_cm'], calibration)
                st.session_state[key] = saved
                st.success('Calibração salva para as próximas análises do coletor.')
        if hasattr(client, 'send_test_alert'):
            email_alerts(client)
        configuration_status(client)
    except ValueError as exc:
        st.error(str(exc))


def email_alerts(client):
    """Destinatários dos alertas por e-mail (configuracoes/{d}/notificacao_email) e o alerta de teste (só ADM)."""
    with st.expander('Alertas por e-mail'):
        st.write('A API na nuvem envia um e-mail quando um alerta de nível é criado (no máximo 1 a cada 15 min por '
                 'dispositivo) e outro quando o nível volta ao normal. Até 5 destinatários, um por linha.')
        try:
            atual = client.notification_settings()
        except (ConnectionError, OSError):
            st.warning('Não foi possível ler os destinatários agora.')
            return
        with st.form('email_recipients'):
            texto = st.text_area('Destinatários', '\n'.join(atual['destinatarios']), height=110)
            salvar = st.form_submit_button('Salvar destinatários')
        if salvar:
            try:
                valor = client.save_notification_recipients(texto)
                st.success(f"{len(valor['destinatarios'])} destinatário(s) salvo(s). A configuração do coletor não muda.")
            except ValueError as exc:
                st.error(str(exc))
            except ConnectionError as exc:
                st.warning(str(exc))
        if not atual['destinatarios'] and not salvar:
            st.info('Nenhum destinatário cadastrado: os alertas ficam registrados, sem e-mail.')
        if st.button('Enviar alerta de teste'):
            try:
                with st.spinner('Enviando pela API na nuvem...'):
                    resultado = client.send_test_alert()
            except ValueError as exc:
                st.error(str(exc))
                return
            except ConnectionError as exc:
                st.warning(str(exc))
                return
            status = resultado.get('notificacao_status')
            if status == 'enviada':
                latencia = resultado.get('latencia_ms')
                st.success(f"Alerta de teste enviado a {resultado.get('destinatarios', 0)} destinatário(s)"
                           + (f" em {latencia/1000:.1f} s." if isinstance(latencia, (int, float)) else '.'))
            elif status == 'sem_destinatarios':
                st.warning('Alerta de teste registrado, mas não há destinatários cadastrados.')
            else:
                st.error(f"Alerta de teste registrado com notificação '{status}'. {resultado.get('erro', '')}".strip())
            st.caption('O teste aparece em Logs > Alertas, marcado como teste.')


@st.fragment(run_every="10s")
def configuration_status(client):
    try:
        report = client.heartbeat()
        desired = client.configuration()
        applied = report.get("heartbeat")
        if not applied or not report["active"]:
            st.warning("Sem confirmação recente do coletor. Configuração salva não significa configuração aplicada.")
        elif all(applied[k] == desired[k] for k in ("interval_seconds", "critical_level_cm", "hysteresis_cm")) and applied.get("calibration") == desired.get("calibration"):
            st.success("O coletor informou que carregou os valores salvos.")
            st.caption("Confirmação de parâmetros em uso, não de uma nova medição. Último contato: " + timestamp(pd.Timestamp(report["received_at"])))
        else:
            st.info("Aguardando o coletor informar os novos valores. Com o envio pela API na nuvem, a Raspberry consulta a configuração a cada 5 minutos.")
    except (OSError, ValueError):
        st.warning("Não foi possível consultar a confirmação do coletor.")


def device_status(client):
    report = client.heartbeat()
    st.success("Firebase acessível" if client.endpoint.startswith("firebase://") else "API acessível")
    beat = report.get("heartbeat")
    if not beat:
        st.info("Nenhum sinal de atividade recebido. Atualize e inicie o coletor.")
        return
    if report["active"]:
        st.success("Coletor com comunicação recente")
    else:
        st.warning(f"Coletor sem comunicação recente (mais de {report.get('limite_s', 35)} segundos). Os valores abaixo são do último contato.")
    st.caption("Último contato da Raspberry: " + timestamp(pd.Timestamp(report["received_at"])))
    a,b,c = st.columns(3)
    a.metric("Intervalo informado", f"{beat['interval_seconds']:g} s")
    b.metric("Limite informado", f"{beat['critical_level_cm']:g} cm")
    c.metric("Registros pendentes", beat["pending"])
    st.metric('Análises aguardando envio ao Firebase',beat.get('analysis_pending',0))
    st.caption('Fonte do coletor: ' + beat.get('source_mode', 'não informada'))
    st.caption('Câmera: ' + beat.get('camera_status', 'não informada'))
    failures = beat.get('camera_failures')
    st.metric('Falhas seguidas da câmera', 'Não informado' if failures is None else failures)
    if beat.get('camera_last_error'):
        st.warning('Último erro da câmera: ' + beat['camera_last_error'])
    total = beat.get('camera_failures_total')
    if isinstance(total, int):   # item 5: acumulado desde o início do coletor (versões antigas não informam)
        st.caption(f'Falhas da câmera desde o início do coletor: {total}.'
                   + (' Última: ' + timestamp(pd.Timestamp(beat['camera_ultima_falha'])) + ' · '
                      + (beat.get('camera_ultima_falha_erro') or 'sem mensagem') if beat.get('camera_ultima_falha') else '')
                   + ' Cada falha aparece em Logs > Eventos do sistema.')
    st.caption('Modelo de IA em uso: ' + (beat.get('model') or 'não informado'))
    if beat.get('model_error'):
        st.error('Modelo indisponível; capturas guardadas sem análise: ' + beat['model_error'])
    if beat.get('last_success'):
        st.caption('Última coleta válida: ' + timestamp(pd.Timestamp(beat['last_success'])))
    if beat.get('last_analysis'):
        st.caption('Última segmentação: '+timestamp(pd.Timestamp(beat['last_analysis'])))
    if beat.get('last_error'):
        st.error('Falha na última coleta: ' + beat['last_error'])
    st.metric("Temperatura do processador", "Indisponível" if beat.get("cpu_c") is None else f"{beat['cpu_c']:.1f} °C")
    if beat.get('horario_confiavel') is False:
        st.warning('Relógio da Raspberry ainda não sincronizado (sem internet desde o boot): os horários das capturas podem estar atrasados.')
    elif beat.get('horario_confiavel') is True:
        st.caption('Relógio da Raspberry sincronizado pela internet.')
    st.metric('Alimentação (tensão)', power_label(beat))
    if beat.get('tensao_baixa_agora'):
        st.error('Tensão baixa agora: troque ou recarregue o powerbank.')
    elif beat.get('tensao_baixa_desde_boot'):
        st.warning('Houve tensão baixa desde o último boot (get_throttled). Confira o powerbank e o cabo.')
    free, total = beat.get("disk_free_bytes"), beat.get("disk_total_bytes")
    if isinstance(free, (int,float)) and isinstance(total, (int,float)) and total > 0 and 0 <= free <= total:
        st.metric("Espaço livre na Raspberry", f"{free / 1024**3:.2f} GiB")
        st.caption(f"Volume de armazenamento: {total / 1024**3:.2f} GiB no total.")
        if free / total < 0.1:
            st.warning("Menos de 10% de espaço livre. Copie os backups para outro dispositivo e revise o armazenamento.")
    else:
        st.caption("Espaço em disco não informado pelo coletor.")
    st.caption("Fila e parâmetros observados em " + timestamp(pd.Timestamp(beat["sampled_at"])) + ". Durante um envio longo, esses valores podem ainda refletir o início do ciclo.")


def power_label(beat):
    """Texto da tensão a partir do heartbeat (vcgencmd get_throttled); 'Não informada' em versões antigas da Pi."""
    if beat.get('throttled') is None:
        return 'Não informada'
    if beat.get('tensao_baixa_agora'):
        return 'Baixa agora'
    if beat.get('tensao_baixa_desde_boot'):
        return 'Normal (houve queda)'
    return 'Normal'


# Até 7 dias: atualização automática (cache compartilhado com leitura incremental).
PERIODS = {"Últimas 6 horas": 6, "Últimas 24 horas": 24, "Últimos 3 dias": 72, "Últimos 7 dias": 168}
# Períodos longos: lidos uma vez, só em "Aplicar", sem atualização automática (item 4, 01/12/2026).
LONG_PERIODS = {"Últimos 14 dias": 14, "Últimos 30 dias": 30, "Desde a primeira captura": None}
CUSTOM = "Personalizado"
DAY_MS = 24 * 3600 * 1000


@dataclass(frozen=True)
class Waiting:
    """Período longo escolhido, ainda sem "Aplicar": nada é consultado."""
    texto: str


def long_estimate(page, start_ms, end_ms):
    """Aviso de custo de um período longo (Dashboard: análises e, com calibração, medições)."""
    from ui import periodo
    if page == 'Logs':
        st.caption('Período longo: alertas, acessos e eventos lidos uma vez, só em "Aplicar" (até 2.000 por aba), '
                   'sem atualização automática.')
        return
    mb, pct = periodo.estimativa(start_ms, end_ms)
    st.caption(f'Período longo: lido uma vez, só em "Aplicar", sem atualização automática. Estimativa sem cache: '
               f'~{mb:.1f} MB de análises ({pct:.1f}% da cota diária sem custo do Firebase, ~{periodo.COTA_DIA_MB} MB); '
               'com medições calibradas, até o dobro. Dias completos já consultados ficam no cache do servidor e não '
               'são baixados de novo.')


def long_relative(page, client, choice):
    """"Últimos 14/30 dias" e "Desde a primeira captura": o intervalo é fixado no clique em "Aplicar"."""
    from ui import periodo
    key = 'periodo_longo_'+page
    end = int(pd.Timestamp.now(tz='UTC').timestamp()*1000)
    days = LONG_PERIODS[choice]
    if days is None:
        bounds = getattr(client, 'capture_bounds', None)
        try:
            limits = bounds() if callable(bounds) else None
        except (ConnectionError, TimeoutError, OSError, ValueError):
            limits = None
        if not limits:
            st.warning('Não foi possível obter a primeira captura agora. Use "Personalizado" ou tente de novo.')
            return Waiting('Primeira captura indisponível.')
        start = int(limits[0])
    else:
        start = end - days*DAY_MS
    long_estimate(page, start, end)
    if st.button('Aplicar', key=key+'_aplicar'):
        st.session_state[key] = (choice, periodo.Intervalo(start, end, False, end))
    applied = st.session_state.get(key)
    if not applied or applied[0] != choice:
        return Waiting(f'Período longo: clique em "Aplicar" para consultar ({choice.lower()}). Nada foi consultado ainda.')
    return applied[1]


def period_selection(page, client):
    """Horas do período relativo, Intervalo (Personalizado ou período longo aplicado), Waiting (período longo
    sem "Aplicar") ou None nas páginas sem período."""
    if page == "Informações do Dispositivo" or (page == 'Home' and client.endpoint.startswith('firebase://')):
        return None
    choice = st.selectbox('Período', [*PERIODS, *LONG_PERIODS, CUSTOM], index=1, key='periodo_'+page)
    if choice == CUSTOM:
        from ui import periodo
        interval = periodo.formulario('periodo_personalizado_'+page, faixa=periodo.limites(client, ate_hoje=page == 'Logs'))
        if periodo.longo(interval.inicio_ms, interval.fim_ms):
            long_estimate(page, interval.inicio_ms, interval.fim_ms)
        return interval
    if choice in LONG_PERIODS:
        return long_relative(page, client, choice)
    return PERIODS[choice]


def row_ms(row):
    if row.get('timestamp_ms') is not None:
        return int(row['timestamp_ms'])
    return int(pd.Timestamp(row['timestamp']).timestamp()*1000)


def with_latency(frame):
    """Exportação: hora de chegada ao Firebase (recebido_em_ms, gravado pela API na nuvem) e
    latência captura -> Firebase em segundos. Registros do envio direto não têm a chegada (vazio)."""
    frame = frame.copy()
    if 'recebido_em_ms' not in frame:
        frame['recebido_em_ms'] = pd.NA
    received = pd.to_numeric(frame['recebido_em_ms'], errors='coerce')
    epoch_ms = (pd.to_datetime(frame['timestamp'], utc=True) - pd.Timestamp(0, tz='UTC')) // pd.Timedelta(milliseconds=1)
    captured = pd.to_numeric(frame['timestamp_ms'], errors='coerce').fillna(epoch_ms) if 'timestamp_ms' in frame else epoch_ms
    frame['recebido_em'] = pd.to_datetime(received, unit='ms', utc=True)
    frame['latencia_s'] = ((received - captured) / 1000).round(1)
    return frame


def period_bounds(period):
    """(início, fim, assinatura) em ms do período da tela: relativo em horas ou Intervalo aplicado."""
    if not isinstance(period, (int, float)) and period is not None:
        return period.inicio_ms, period.fim_ms, ('intervalo', period.inicio_ms, period.fim_ms)
    end = int(pd.Timestamp.now(tz='UTC').timestamp()*1000)
    hours = period or 24
    return end - int(hours*3600*1000), end, ('relativo', hours)


def period_rows(page, client, period):
    """(medições, análises, início, fim, nome de exportação). Personalizado: intervalo fechado, lido
    uma vez por "Aplicar" e guardado na sessão; os redesenhos de 10 s não consultam o Firebase."""
    if not isinstance(period, (int, float)) and period is not None:
        store = st.session_state.setdefault('periodo_dados_'+page, {})
        signature = (client.device, period)
        if store.get('signature') != signature:
            store.clear()
            store.update(signature=signature,
                         data=client.readings(since_ms=period.inicio_ms, until_ms=period.fim_ms),
                         analyses=client.analyses(since_ms=period.inicio_ms, until_ms=period.fim_ms))
        start, end = period.inicio_ms, period.fim_ms
        # A API local não filtra por período: o recorte [início, fim] é feito aqui para as duas fontes.
        inside = lambda rows: [r for r in rows if start <= row_ms(r) <= end]
        data = dict(store['data'], readings=inside(store['data']['readings']))
        return data, inside(store['analyses']), start, end, '_'+period.sufixo()
    end = int(pd.Timestamp.now(tz='UTC').timestamp()*1000)
    start = end - int((period or 24)*3600*1000)
    # Só o período escolhido, com leitura incremental (no Firebase) em vez de 1.000 registros fixos.
    return dict(client.readings(since_ms=start)), client.analyses(since_ms=start), start, end, ''


@st.fragment(run_every="10s")
def live_data(page, client, backend, token, period=None):
    # Trata erros dentro do fragmento, inclusive nas execuções do temporizador.
    try:
        backend.current_user(token)
        render_data(page, client, backend, token, period)
    except PermissionError:
        st.error("Sessão encerrada. Entre novamente no painel.")
    except (ConnectionError, TimeoutError, OSError):
        if client.endpoint.startswith('firebase://'):
            st.error('Firebase indisponível. Nova tentativa automática em 10 segundos.')
            return
        st.error("API indisponível. Verifique se o serviço da API está iniciado na Raspberry e se o túnel SSH está aberto. Se você parou os serviços, este aviso é esperado. Nova tentativa automática em 10 segundos.")


def render_data(page, client, backend, token, period=None):
    if isinstance(period, Waiting):
        st.info(period.texto)
        return
    if isinstance(period, (int, float)) or period is None:
        st.caption("Atualização automática a cada 10 segundos enquanto esta página estiver aberta.")
    else:
        st.caption("Intervalo fechado: " + period.texto() + " (Brasília). Não atualiza sozinho; use \"Aplicar\" para consultar de novo.")
    st.button("Atualizar dados")
    if page == "Informações do Dispositivo":
        device_status(client)
    if page == "Informações do Dispositivo":
        st.caption("O estado da câmera refere-se à última tentativa. O sinal de atividade confirma comunicação, não sucesso na coleta.")
        return
    if page == 'Home' and client.endpoint.startswith('firebase://'):
        # A cada 10 s só o resumo (~1 KB) e o dispositivo; imagens ficam em cache por id.
        summary = client.summary()
        if isinstance(summary, dict) and summary.get('ultima'):
            from ui.cloud_analyses import summary_home
            summary_home(client, summary)
        else:
            st.info('Aguardando dados: o sincronizador da Raspberry ainda não publicou o resumo da última análise.')
        return
    if page == 'Logs':
        # Alertas, acessos e eventos do período; não lê medições nem análises (estão no Dashboard).
        from ui import logs
        start_ms, end_ms, signature = period_bounds(period)
        logs.render(client, backend, token, start_ms, end_ms, signature)
        return
    data, analyses, start_ms, end_ms, suffix = period_rows(page, client, period)
    since, until = pd.Timestamp(start_ms, unit='ms', tz='UTC'), pd.Timestamp(end_ms, unit='ms', tz='UTC')
    raspberry_analyses=[row for row in analyses if row.get('processing_site') == 'raspberry']
    if raspberry_analyses:
        analyses=raspberry_analyses
    if page == 'Home' and analyses:
        from ui.cloud_analyses import render as render_analyses
        render_analyses(page,client,analyses,backend,token,'analises_ia'+suffix+'.csv',periodo_ms=(start_ms,end_ms))
        return
    data['readings']=[row for row in data['readings'] if row.get('source')=='ia']
    st.caption(f"Fonte: {'Firebase' if client.endpoint.startswith('firebase://') else 'API'} · dispositivo {client.device} · registros identificados pela origem")
    if data.get("truncated"):
        st.warning("Exibindo até 10.000 registros recentes. A consulta e a exportação estão limitadas a esse conjunto.")
    if not data["readings"]:
        if analyses:
            from ui.cloud_analyses import render as render_analyses
            render_analyses(page,client,analyses,backend,token,'analises_ia'+suffix+'.csv',periodo_ms=(start_ms,end_ms))
        else:
            st.info("Nenhuma captura neste período.")
        return
    try:
        frame = pd.DataFrame(data["readings"])
        frame["timestamp"] = pd.to_datetime(frame.timestamp, utc=True)
        frame = frame.sort_values("timestamp")
        last = frame.iloc[-1]
    except (ValueError, AttributeError, KeyError) as exc:
        raise ConnectionError("Formato de dados inválido") from exc
    sources = {'IA — todas': None, 'IA — imagens locais': 'images', 'IA — câmera': 'camera', 'IA — envio pelo painel': 'upload'}
    selected_source = st.selectbox('Origem dos registros', list(sources), key='source_'+page)
    criterion = sources[selected_source]
    frame = frame[frame.source == 'ia']
    if criterion == 'synthetic':
        frame = frame[frame.source == 'synthetic']
    elif criterion:
        frame = frame[(frame.source == 'ia') & (frame.scenario == criterion)]
    if frame.empty:
        st.info('Nenhuma medição para esta origem.')
        return
    last = frame.iloc[-1]
    if frame.source.nunique() > 1:
        st.warning('Este histórico reúne IA e dados sintéticos. Selecione a origem para avaliar os resultados separadamente.')
    if page == "Home":
        st.subheader("Última imagem recebida")
        show_image(client, last)
        from ui.cloud_analyses import original_button
        original_button(client, last['id'])
        for col, (_, row) in zip(st.columns(3), frame.iloc[:-1].tail(3).iloc[::-1].iterrows()):
            with col:
                show_image(client, row)
        a,b = st.columns(2)
        a.metric("Medições carregadas", len(frame))
        b.metric("Limite da última medição", f"{last.critical_level_cm:.1f} cm")
        st.success("Conexão com a API disponível")
        if isinstance(last.get('analysis'), dict):
            st.metric('Tempo de inferência', f"{last['analysis']['inference_ms']:.0f} ms")
            try:
                st.image(client.mask(last['id']), caption='Segmentação da última imagem', width=350)
            except OSError:
                st.warning('Máscara indisponível.')
            st.caption('Modelo: ' + last['analysis']['model_sha256'][:16])
        st.caption('Retenção local do coletor: 10 dias para imagens com envio confirmado.')
    elif page == "Dashboard":
        # Gráfico, tabela e exportação usam o mesmo período da tela.
        selected = frame[(frame.timestamp >= since) & (frame.timestamp <= until)]
        if selected.empty:
            st.info("Nenhuma captura neste período.")
            return
        a,b,c = st.columns(3)
        a.metric("Último nível recebido", f"{selected.iloc[-1].nivel_cm:.1f} cm")
        b.metric("Máximo no período", f"{selected.nivel_cm.max():.1f} cm")
        c.metric("Limite da última medição", f"{selected.iloc[-1].critical_level_cm:.1f} cm")
        from services.agregacao import ROTULOS, agregar, regra
        chart = selected[["timestamp","nivel_cm","critical_level_cm"]].copy()
        chart.timestamp = chart.timestamp.dt.tz_convert("America/Sao_Paulo").dt.tz_localize(None)
        mode = regra(start_ms, end_ms)
        st.line_chart(agregar(chart.set_index("timestamp"), mode).rename(columns={"nivel_cm":"Nível (cm)","critical_level_cm":"Limite (cm)"}))
        st.caption(f"Horários de Brasília. Gráfico: {ROTULOS[mode]}. O limite acompanha a configuração de cada registro recebido.")
        st.download_button("Exportar medições (CSV)", csv_bytes(with_latency(selected)), "medicoes" + suffix + ".csv", "text/csv")
        from ui.components import tabela_paginada
        tabela_paginada(selected.iloc[::-1], 'dashboard_medicoes')
    elif page == "Informações do Dispositivo":
        st.metric("Dispositivo", client.device)
        st.write("Última medição recebida:", timestamp(last.timestamp))
        age = pd.Timestamp.now(tz="UTC") - last.timestamp
        if age > pd.Timedelta(minutes=5):
            st.warning("A última medição tem mais de cinco minutos. Verifique coletor e sincronização.")
        st.info("Câmera, temperatura e tempo de resposta do hardware não são informados nesta versão. A disponibilidade da API não confirma que o coletor está ativo.")
