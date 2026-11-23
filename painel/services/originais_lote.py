"""Download em lote dos originais de um período (perfil ADM), em partes, sem Streamlit.

Cada parte é um ZIP sem compressão (os JPEGs já são comprimidos) com até MAX_ITENS imagens e MAX_BYTES,
montado numa BytesIO só quando o ADM confirma. Só uma parte fica na memória do servidor por vez.
O caminho de cada original é calculado pelo horário (originais/{d}/{dia UTC}/{id}.jpg, sem consulta);
se o objeto não existir, a alternativa é a imagem_url gravada pela API (~0,1 KB do RTDB por item)."""
import csv
from dataclasses import dataclass, field
from datetime import datetime
import hashlib
from io import BytesIO, StringIO
import math
import zipfile
from zoneinfo import ZoneInfo

BRASILIA = ZoneInfo('America/Sao_Paulo')
MAX_ITENS = 200
MAX_BYTES = 40_000_000
MEDIA_BYTES = 63_000        # média dos originais de campo (10/11/2026, ALTERACOES)
MAX_OBSERVADO_BYTES = 168_000
COTA_DOWNLOADS_MES = 50_000  # operações de download sem custo por mês (bucket firebasestorage.app em us-central1)
ERROS_SEGUIDOS = 5
CALCULADO, ALTERNATIVA = 'calculado', 'imagem_url (alternativa)'
COLUNAS = ['arquivo', 'id', 'horario_brasilia', 'caminho', 'caminho_usado', 'status', 'bytes', 'sha256']


def horario(ts_ms):
    return datetime.fromtimestamp(int(ts_ms)/1000, BRASILIA)


def nome_arquivo(device, name, ts_ms):
    """<dispositivo>_<AAAA-MM-DD_HH-MM-SS em Brasília>_<id>.jpg"""
    return f"{device}_{horario(ts_ms).strftime('%Y-%m-%d_%H-%M-%S')}_{name}.jpg"


def estimativa(n):
    """Partes e tamanho estimado de n originais, antes de qualquer download do Storage."""
    return dict(imagens=n, partes=math.ceil(n/MAX_ITENS) if n else 0,
                media_mb=n*MEDIA_BYTES/1e6, max_mb=n*MAX_OBSERVADO_BYTES/1e6,
                cota_pct=100*n/COTA_DOWNLOADS_MES)


@dataclass
class Parte:
    conteudo: bytes
    inicio: int
    proximo: int          # índice do primeiro item da parte seguinte (== total: acabou)
    linhas: list = field(default_factory=list)

    def contagem(self, status):
        return sum(1 for linha in self.linhas if linha['status'] == status)

    @property
    def alternativas(self):
        return sum(1 for linha in self.linhas if linha['caminho_usado'] == ALTERNATIVA)


def _baixar(client, name, ts):
    """(bytes ou None, caminho, caminho_usado, status)."""
    from services.firebase_client import OriginalAusente, caminho_original
    calculado = caminho_original(client.device, name, ts)
    try:
        return client._download_object(calculado), calculado, CALCULADO, 'incluído'
    except OriginalAusente:
        pass
    objeto = client._object_from_url(client.original_url(name))
    if objeto is None or objeto == calculado:
        return None, calculado, CALCULADO, 'ausente'
    try:
        return client._download_object(objeto), objeto, ALTERNATIVA, 'incluído'
    except OriginalAusente:
        return None, objeto, ALTERNATIVA, 'ausente'


def montar_parte(client, itens, inicio=0, max_itens=MAX_ITENS, max_bytes=MAX_BYTES):
    """itens: [(timestamp_ms, id)] do período, do mais antigo ao mais novo. Monta a parte que começa em
    itens[inicio]: para em max_itens ou antes de passar de max_bytes (o item seguinte abre a próxima parte).
    Falhas de rede viram 'erro' no manifesto; ERROS_SEGUIDOS falhas seguidas interrompem com ConnectionError."""
    buffer, linhas, usados, seguidos, i = BytesIO(), [], 0, 0, inicio
    with zipfile.ZipFile(buffer, 'w', compression=zipfile.ZIP_STORED) as zf:
        while i < len(itens) and i - inicio < max_itens:
            ts, name = itens[i]
            try:
                conteudo, caminho, usado, status = _baixar(client, name, ts)
                seguidos = 0
            except PermissionError:   # sessão encerrada (subclasse de OSError): não vira "erro" do item
                raise
            except OSError:
                seguidos += 1
                if seguidos >= ERROS_SEGUIDOS:
                    raise ConnectionError('Storage indisponível: várias falhas seguidas. Tente a parte de novo.') from None
                conteudo, caminho, usado, status = None, '', CALCULADO, 'erro'
            if conteudo is not None and usados + len(conteudo) > max_bytes and i > inicio:
                break   # não cabe nesta parte: começa a próxima
            arquivo = nome_arquivo(client.device, name, ts)
            if conteudo is not None:
                zf.writestr(arquivo, conteudo)
                usados += len(conteudo)
            linhas.append(dict(arquivo=arquivo if conteudo is not None else '', id=name,
                               horario_brasilia=horario(ts).strftime('%d/%m/%Y %H:%M:%S'), caminho=caminho,
                               caminho_usado=usado, status=status, bytes=len(conteudo) if conteudo else 0,
                               sha256=hashlib.sha256(conteudo).hexdigest() if conteudo else ''))
            i += 1
        texto = StringIO()
        escritor = csv.DictWriter(texto, fieldnames=COLUNAS)
        escritor.writeheader()
        escritor.writerows(linhas)
        zf.writestr('manifesto.csv', texto.getvalue().encode('utf-8-sig'))
    return Parte(buffer.getvalue(), inicio, i, linhas)
