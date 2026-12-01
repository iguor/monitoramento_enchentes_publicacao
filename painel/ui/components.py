"""Estilo, imagens sintéticas locais e apresentação de horários."""
from datetime import timezone
from zoneinfo import ZoneInfo

from PIL import Image, ImageDraw
import pandas as pd
import streamlit as st

LOCAL_TZ = ZoneInfo("America/Sao_Paulo")


def timestamp(value):
    # O Firebase guarda horários de log como texto ISO; ausência vira texto vazio.
    if value is None or (not isinstance(value, str) and pd.isna(value)):
        return ""
    if isinstance(value, str):
        value = pd.to_datetime(value, utc=True)
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(LOCAL_TZ).strftime("%d/%m/%Y %H:%M:%S")


def table(frame):
    if frame.empty:
        st.info("Nenhum registro disponível neste intervalo.")
        return
    display = frame.copy()
    if "timestamp" in display:
        display["timestamp"] = display["timestamp"].map(timestamp)
    display = display.rename(columns={"timestamp": "Data e hora (Brasília)",
        "nivel_cm": "Nível (cm)", "email": "E-mail", "evento": "Evento",
        "imagem": "Imagem", "tempo_ms": "Processamento (ms)", "status": "Status",
        "limiar_cm": "Limite no evento (cm)", "canal": "Canal"})
    st.dataframe(display, hide_index=True, width="stretch")


def tabela_paginada(frame, chave, tamanho=50):
    """Tabela em páginas de `tamanho` linhas, na ordem recebida (mais nova primeiro); o CSV continua completo."""
    from services.agregacao import pagina
    if frame.empty:
        table(frame)
        return
    paginas = pagina(len(frame), tamanho, 1)[0]
    escolhida = st.number_input(f'Página da tabela (de {paginas})', min_value=1, max_value=paginas, value=1, step=1,
                                key='pagina_'+chave) if paginas > 1 else 1
    _, atual, inicio, fim = pagina(len(frame), tamanho, escolhida)
    table(frame.iloc[inicio:fim])
    st.caption(f'{len(frame)} registros · página {atual} de {paginas} ({tamanho} por página). O CSV traz o período inteiro.')


def style():
    st.html("""<style>
    .block-container {padding-top:6rem; padding-bottom:2rem; max-width:1400px;}
    .st-key-login_shell {max-width:480px; margin:1.5rem auto;}
    @media (max-width: 900px) {
      [data-testid="stHorizontalBlock"] {flex-wrap:wrap;}
      [data-testid="stHorizontalBlock"] > [data-testid="stColumn"] {min-width:min(100%,280px); flex:1 1 280px;}
    }
    h1 {font-size:clamp(1.9rem,4vw,2.8rem); letter-spacing:-0.04em;} h2,h3 {letter-spacing:-0.02em;}
    [data-testid="stMetricValue"] {font-size:1.7rem;}
    [data-testid="stVerticalBlockBorderWrapper"] {border-radius:16px;}
    [data-testid="stSidebar"] {border-right:1px solid #dbe2ef;}
    </style>""")


@st.cache_data
def avatar():
    """Avatar local fictício; substituir pela foto do perfil autenticado."""
    img = Image.new("RGB", (120, 120), "#DFDAF2")
    draw = ImageDraw.Draw(img)
    draw.ellipse((39, 21, 81, 63), fill="#7063AC")
    draw.ellipse((20, 69, 100, 145), fill="#7063AC")
    return img


def frame_image(level_cm, index=0):
    """Ilustração geométrica, não fotografia nem saída real do modelo U-Net."""
    img = Image.new("RGB", (960, 440), "#DCE9F3")
    d = ImageDraw.Draw(img)
    d.rectangle((0, 100, 960, 440), fill="#9FACAE")
    d.polygon([(290,100),(670,100),(910,440),(50,440)], fill="#728D9E")
    d.polygon([(0,90),(285,100),(50,440),(0,440)], fill="#AEBFAE")
    d.polygon([(675,100),(960,90),(960,440),(915,440)], fill="#ADBBAA")
    y = int(385 - level_cm * .68)
    d.polygon([(280,y),(685,y),(910,440),(50,440)], fill="#669FBA")
    for n in range(12):
        yy=y+12+n*19
        d.line((270-n*9+(index*7),yy,650+n*14,yy), fill="#8ABAD0", width=2)
    d.rectangle((720,108,747,410), fill="#F5F3DF")
    for yy in range(118,405,15):
        d.line((722,yy,739,yy), fill="#465265", width=2)
    d.line((245,y,752,y), fill="#D8D0FF", width=3)
    d.rounded_rectangle((18,18,390,60), radius=8, fill="#24344C")
    d.text((32,32), f"PI-001 / NIVEL {level_cm:.1f} cm", fill="white")
    return img


def header(title, subtitle, user):
    left, right = st.columns([5,1])
    with left:
        st.caption("MONITORAMENTO DE ENCHENTES / PI-001")
        st.title(title)
        st.caption(subtitle)
    with right:
        st.image(avatar(), width=52)
        st.text(user["name"])
        st.caption(user["role"])


def csv_bytes(frame):
    return frame.to_csv(index=False).encode("utf-8-sig")
