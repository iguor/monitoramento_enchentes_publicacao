"""Download em lote dos originais de um período (perfil ADM), em partes, sem Streamlit.

Cada parte é um ZIP sem compressão (os JPEGs já são comprimidos) com até MAX_ITENS imagens e MAX_BYTES,
montado numa BytesIO só quando o ADM confirma. Só uma parte fica na memória do servidor por vez.
O caminho de cada original é calculado pelo horário (originais/{d}/{dia UTC}/{id}.jpg, sem consulta);
se o objeto não existir, a alternativa é a imagem_url gravada pela API (~0,1 KB do RTDB por item).

Estimativa: os tamanhos vêm da listagem das pastas do período (uma operação por pasta de dia UTC, até
1.000 objetos por página, só nome e tamanho), e as partes são planejadas com a mesma regra da montagem.
Se a listagem falhar, a estimativa usa MEDIA_BYTES."""
import csv
from dataclasses import dataclass, field
from datetime import datetime
import hashlib
from io import BytesIO, StringIO
import zipfile
from zoneinfo import ZoneInfo
from services.unidades import MIB

BRASILIA = ZoneInfo('America/Sao_Paulo')
MAX_ITENS = 200
MAX_BYTES = 40 * MIB
# Média de reserva, usada só se a listagem do bucket falhar: originais do campo (pi-campo-01), conferidos pelo
# Igor em 23/11/2026: 120 originais da noite de 18/11 somaram 36,0 MB (~300 KB cada). O ensaio em casa de
# 09–10/11 (pi-001) teve média de 63 KB e não representa o campo.
MEDIA_BYTES = 300_000
MAX_BYTES_ORIGINAL = 1_000_000   # limite da Pi e da API (backend/envio_nuvem.py, api/main.py)
COTA_DOWNLOADS_MES = 50_000  # operações de download sem custo por mês (bucket firebasestorage.app em us-central1)
ERROS_SEGUIDOS = 5
CALCULADO, ALTERNATIVA = 'calculado', 'imagem_url (alternativa)'
COLUNAS = ['arquivo', 'id', 'horario_brasilia', 'caminho', 'caminho_usado', 'status', 'bytes', 'sha256']
# Com "Incluir máscaras" (item 19): o PNG de cada captura em mascaras/ dentro do ZIP e estas colunas a mais.
COLUNAS_MASCARA = ['mascara_arquivo', 'mascara_caminho', 'mascara_status', 'mascara_bytes', 'mascara_sha256']


def horario(ts_ms):
    return datetime.fromtimestamp(int(ts_ms)/1000, BRASILIA)


def nome_arquivo(device, name, ts_ms):
    """<dispositivo>_<AAAA-MM-DD_HH-MM-SS em Brasília>_<id>.jpg"""
    return f"{device}_{horario(ts_ms).strftime('%Y-%m-%d_%H-%M-%S')}_{name}.jpg"


def planejar(tamanhos_itens, inicio=0, max_itens=MAX_ITENS, max_bytes=MAX_BYTES):
    """[(início, fim)] das partes a partir de `inicio`, com a mesma regra de montar_parte: até max_itens por
    parte e corte antes do item que passaria de max_bytes (uma parte nunca fica vazia). tamanhos_itens: bytes de
    cada item, 0 para quem não tem original."""
    partes, i, total = [], inicio, len(tamanhos_itens)
    while i < total:
        comeco, usados = i, 0
        while i < total and i - comeco < max_itens:
            n = tamanhos_itens[i]
            if n and usados + n > max_bytes and i > comeco:
                break
            usados += n
            i += 1
        partes.append((comeco, i))
    return partes


def estimativa(itens, tamanhos=None, inicio=0):
    """Imagens, bytes e partes de [(ts, id)] antes de qualquer download.

    tamanhos: {id: bytes} da listagem do bucket (exata; ids fora dela não têm original no caminho calculado)
    ou None (reserva: MEDIA_BYTES por imagem)."""
    exata = tamanhos is not None
    porid = [tamanhos.get(name, 0) if exata else MEDIA_BYTES for _, name in itens]
    partes = planejar(porid, inicio)
    return dict(imagens=len(itens), exata=exata, bytes=sum(porid), bytes_restantes=sum(porid[inicio:]),
                sem_original=sum(1 for n in porid if not n) if exata else None,
                partes=len(planejar(porid)), partes_restantes=partes,
                cota_pct=100*len(itens)/COTA_DOWNLOADS_MES)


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


def _mascara(client, name, ts):
    """(bytes ou None, caminho, status) da máscara; uma falha de rede vira 'erro' sem interromper a parte."""
    from services.firebase_client import MascaraAusente, caminho_mascara
    caminho = caminho_mascara(client.device, name, ts)
    try:
        return client._download_object(caminho), caminho, 'incluído'
    except MascaraAusente:
        return None, caminho, 'ausente'
    except PermissionError:
        raise
    except OSError:
        return None, caminho, 'erro'


def montar_parte(client, itens, inicio=0, max_itens=MAX_ITENS, max_bytes=MAX_BYTES, mascaras=False):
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
            linha = dict(arquivo=arquivo if conteudo is not None else '', id=name,
                         horario_brasilia=horario(ts).strftime('%d/%m/%Y %H:%M:%S'), caminho=caminho,
                         caminho_usado=usado, status=status, bytes=len(conteudo) if conteudo else 0,
                         sha256=hashlib.sha256(conteudo).hexdigest() if conteudo else '')
            if mascaras:
                png, caminho_png, status_png = _mascara(client, name, ts)
                arquivo_png = 'mascaras/' + arquivo[:-4] + '.png'
                if png is not None:
                    zf.writestr(arquivo_png, png)
                    usados += len(png)
                linha.update(mascara_arquivo=arquivo_png if png is not None else '', mascara_caminho=caminho_png,
                             mascara_status=status_png, mascara_bytes=len(png) if png else 0,
                             mascara_sha256=hashlib.sha256(png).hexdigest() if png else '')
            linhas.append(linha)
            i += 1
        texto = StringIO()
        escritor = csv.DictWriter(texto, fieldnames=COLUNAS + (COLUNAS_MASCARA if mascaras else []))
        escritor.writeheader()
        escritor.writerows(linhas)
        zf.writestr('manifesto.csv', texto.getvalue().encode('utf-8-sig'))
    return Parte(buffer.getvalue(), inicio, i, linhas)
