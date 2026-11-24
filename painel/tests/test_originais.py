"""Itens 1 e 2 (23/11/2026): original na Galeria, caminho no Storage e download em lote, com bucket simulado."""
import csv
from datetime import datetime, time, timezone
import hashlib
from io import BytesIO, StringIO
import os
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
import zipfile
from PIL import Image
from streamlit.testing.v1 import AppTest
from services.mock_backend import MockBackend

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from services.cache import ImageCache
from services.firebase_client import FirebaseClient, OriginalAusente, caminho_original
from services import originais_lote
from services.originais_lote import montar_parte, nome_arquivo, estimativa
from services.unidades import formatar_tamanho
from ui.periodo import BRASILIA
from test_gallery import fake_client, thumbnail, ms

BUCKET = 'iarah-c569a.firebasestorage.app'


class Bucket:
    name = BUCKET

    def __init__(self, objetos, falhas=()):
        self.objetos, self.falhas, self.lidos = objetos, set(falhas), []

    def blob(self, nome):
        self.lidos.append(nome)
        def baixar(timeout=None, retry=None):
            if nome in self.falhas:
                raise TimeoutError('rede')
            if nome not in self.objetos:
                raise FileNotFoundError(nome)
            return self.objetos[nome]
        return Mock(download_as_bytes=baixar)

    def list_blobs(self, prefix=None, fields=None):
        self.listagens = getattr(self, 'listagens', []) + [(prefix, fields)]
        if 'listagem' in self.falhas:
            raise TimeoutError('rede')
        return [SimpleNamespace(name=nome, size=len(c)) for nome, c in self.objetos.items() if nome.startswith(prefix)]


def cliente(data, bucket):
    """FirebaseClient sem rede: reference(path).get() lê de `data`."""
    client = FirebaseClient.__new__(FirebaseClient)
    backend = Mock()
    backend.settings.project_id = 'p'
    leituras = []

    def reference(path, app=None):
        leituras.append(path)
        return Mock(get=Mock(return_value=data.get(path)))
    backend.db.reference.side_effect = reference
    client.backend, client.token, client.device, client.endpoint = backend, 't', 'pi-campo-01', 'firebase://p'
    client.publisher = Mock(bucket=bucket)
    client.leituras = leituras
    return client


def jpeg(cor=(30, 120, 200), tamanho=(64, 48)):
    buffer = BytesIO()
    Image.new('RGB', tamanho, cor).save(buffer, format='JPEG', quality=90)
    return buffer.getvalue()


def brasilia_ms(ano, mes, dia, hora, minuto, segundo=0):
    return int(datetime(ano, mes, dia, hora, minuto, segundo, tzinfo=BRASILIA).timestamp()*1000)


def isolar_caches(test):
    for nome, cache in (('ORIGINAIS', ImageCache(max_entries=8, max_bytes=8_000_000)), ('ORIGINAIS_URL', ImageCache(max_entries=512))):
        p = patch('services.cache.'+nome, cache)
        p.start()
        test.addCleanup(p.stop)


class CaminhoTests(unittest.TestCase):
    def test_pasta_pela_data_utc(self):
        # 20:59 de Brasília (UTC-3) ainda é 23:59 UTC; 21:30 já é 00:30 UTC do dia seguinte.
        self.assertEqual(caminho_original('pi-campo-01', 'a1', brasilia_ms(2026, 11, 15, 20, 59)),
                         'originais/pi-campo-01/2026-11-15/a1.jpg')
        self.assertEqual(caminho_original('pi-campo-01', 'a1', brasilia_ms(2026, 11, 15, 21, 30)),
                         'originais/pi-campo-01/2026-11-16/a1.jpg')

    def test_igual_ao_dia_utc_da_api(self):
        # api/servicos.dia_utc: datetime.fromisoformat(timestamp).astimezone(utc).strftime('%Y-%m-%d')
        for ts in (brasilia_ms(2026, 11, 14, 0, 0), brasilia_ms(2026, 11, 14, 23, 59, 59), brasilia_ms(2026, 12, 31, 21, 0)):
            iso = datetime.fromtimestamp(ts/1000, timezone.utc).isoformat()
            dia = datetime.fromisoformat(iso).astimezone(timezone.utc).strftime('%Y-%m-%d')
            self.assertEqual(caminho_original('d', 'x', ts), f'originais/d/{dia}/x.jpg')

    def test_nome_do_arquivo_em_brasilia(self):
        self.assertEqual(nome_arquivo('pi-campo-01', '-Nabc', brasilia_ms(2026, 11, 15, 22, 5, 7)),
                         'pi-campo-01_2026-11-15_22-05-07_-Nabc.jpg')

    def test_estimativa_exata_pelos_tamanhos_listados(self):
        itens = [(i, f'c{i:03d}') for i in range(120)]
        e = estimativa(itens, {n: 300_000 for _, n in itens})   # caso conferido no campo: 120 x ~300 KB
        self.assertTrue(e['exata'])
        self.assertEqual((e['bytes'], e['partes'], e['sem_original']), (36_000_000, 1, 0))
        self.assertEqual(formatar_tamanho(e['bytes']), '34.3 MB')   # igual ao Chrome/Windows
        self.assertAlmostEqual(e['cota_pct'], 0.24)
        e = estimativa(itens, {n: 300_000 for _, n in itens[:100]})
        self.assertEqual((e['sem_original'], e['bytes']), (20, 30_000_000))
        self.assertEqual(estimativa([], {})['partes'], 0)

    def test_estimativa_de_reserva_pela_media_do_campo(self):
        e = estimativa([(i, f'c{i}') for i in range(450)])
        self.assertFalse(e['exata'])
        self.assertEqual(e['bytes'], 450 * 300_000)
        # 40 MB = 41.943.040 bytes cabem 139 originais de 300 KB: o limite de tamanho manda, não o de 200.
        self.assertEqual(e['partes_restantes'], [(0, 139), (139, 278), (278, 417), (417, 450)])

    def test_plano_e_igual_a_montagem(self):
        tamanhos = [300_000, 0, 900_000, 450_000, 1_000_000, 120_000] * 40
        itens = [(i, f'c{i:03d}') for i in range(len(tamanhos))]
        objetos = {caminho_original('pi-campo-01', n, ts): b'x'*t for (ts, n), t in zip(itens, tamanhos) if t}
        client = cliente({}, Bucket(objetos))
        plano = estimativa(itens, {n: t for (_, n), t in zip(itens, tamanhos) if t})['partes_restantes']
        montadas, inicio = [], 0
        while inicio < len(itens):
            parte = montar_parte(client, itens, inicio)
            montadas.append((parte.inicio, parte.proximo))
            self.assertLessEqual(sum(l['bytes'] for l in parte.linhas), originais_lote.MAX_BYTES)
            inicio = parte.proximo
        self.assertEqual(plano, montadas)
        self.assertGreater(len(plano), 2)

    def test_unidades_do_windows(self):
        self.assertEqual(formatar_tamanho(36_000_000), '34.3 MB')
        self.assertEqual(formatar_tamanho(300_000), '293 KB')
        self.assertEqual(formatar_tamanho(1_048_576), '1.0 MB')
        self.assertEqual(formatar_tamanho(originais_lote.MAX_BYTES), '40.0 MB')
        self.assertEqual(formatar_tamanho(None), '0 KB')


class OriginalTests(unittest.TestCase):
    def setUp(self):
        isolar_caches(self)

    def test_sem_imagem_url_e_original_ausente(self):
        client = cliente({}, Bucket({}))
        with self.assertRaises(OriginalAusente):
            client.original('semurl')
        self.assertEqual(client.publisher.bucket.lidos, [])

    def test_objeto_inexistente_e_ausente_e_falha_de_rede_nao(self):
        url = f'gs://{BUCKET}/originais/pi-campo-01/2026-11-15/a1.jpg'
        client = cliente({'analises/pi-campo-01/a1/imagem_url': url}, Bucket({}))
        with self.assertRaises(OriginalAusente):
            client.original('a1')
        falha = cliente({'analises/pi-campo-01/a1/imagem_url': url},
                        Bucket({}, falhas=['originais/pi-campo-01/2026-11-15/a1.jpg']))
        with self.assertRaises(OSError) as ctx:
            falha.original('a1')
        self.assertNotIsInstance(ctx.exception, OriginalAusente)

    def test_url_em_cache_e_sem_novo_download(self):
        url = f'gs://{BUCKET}/originais/pi-campo-01/2026-11-15/a1.jpg'
        bucket = Bucket({'originais/pi-campo-01/2026-11-15/a1.jpg': b'\xff\xd8\xffJ'})
        client = cliente({'analises/pi-campo-01/a1/imagem_url': url}, bucket)
        self.assertEqual(client.original('a1'), b'\xff\xd8\xffJ')
        self.assertEqual(client.original_url('a1'), url)
        lidas = len(client.leituras)
        client.original('a1')
        client.original_url('a1')
        self.assertEqual(len(client.leituras), lidas)   # nada relido do RTDB
        self.assertEqual(len(bucket.lidos), 1)

    def test_caminho_so_do_proprio_dispositivo(self):
        client = cliente({}, Bucket({}))
        for objeto in ('originais/outro/2026-11-15/a.jpg', 'originais/pi-campo-01/../x/a.jpg', 'imagens/a.png'):
            with self.assertRaises(ValueError):
                client._download_object(objeto)


class LoteTests(unittest.TestCase):
    def setUp(self):
        isolar_caches(self)

    def periodo(self, n, inicio=brasilia_ms(2026, 11, 15, 20, 0), passo=120_000):
        return [(inicio + i*passo, f'c{i:04d}') for i in range(n)]

    def test_partes_de_200_200_50_cobrem_tudo_sem_repetir(self):
        itens = self.periodo(450)
        objetos = {caminho_original('pi-campo-01', n, ts): b'\xff\xd8' + n.encode() for ts, n in itens}
        client = cliente({}, Bucket(objetos))
        vistos, inicio, tamanhos = [], 0, []
        while inicio < len(itens):
            parte = client.originais_parte(itens, inicio)
            nomes = zipfile.ZipFile(BytesIO(parte.conteudo)).namelist()
            tamanhos.append(len(nomes) - 1)
            vistos += [n for n in nomes if n != 'manifesto.csv']
            self.assertEqual(zipfile.ZipFile(BytesIO(parte.conteudo)).infolist()[0].compress_type, zipfile.ZIP_STORED)
            inicio = parte.proximo
        self.assertEqual(tamanhos, [200, 200, 50])
        self.assertEqual(len(vistos), len(set(vistos)))
        self.assertEqual(set(vistos), {nome_arquivo('pi-campo-01', n, ts) for ts, n in itens})
        self.assertEqual(client.leituras, [])   # caminho calculado: nenhuma leitura do RTDB

    def test_limite_de_bytes_corta_antes_e_continua_na_proxima(self):
        itens = self.periodo(10)
        objetos = {caminho_original('pi-campo-01', n, ts): b'x'*300_000 for ts, n in itens}
        client = cliente({}, Bucket(objetos))
        parte = montar_parte(client, itens, 0, max_bytes=1_000_000)
        self.assertEqual((parte.inicio, parte.proximo, parte.contagem('incluído')), (0, 3, 3))  # 900 KB; a 4ª passaria
        self.assertLessEqual(sum(l['bytes'] for l in parte.linhas), 1_000_000)
        seguinte = montar_parte(client, itens, parte.proximo, max_bytes=1_000_000)
        self.assertEqual(seguinte.inicio, 3)

    def test_manifesto_alternativa_ausente_e_sha(self):
        itens = self.periodo(3)
        (t0, a), (t1, b), (t2, c) = itens
        movido = 'originais/pi-campo-01/2026-11-14/' + b + '.jpg'   # gravado noutra pasta: só pela imagem_url
        objetos = {caminho_original('pi-campo-01', a, t0): jpeg(), movido: jpeg((200, 0, 0))}
        data = {f'analises/pi-campo-01/{b}/imagem_url': f'gs://{BUCKET}/{movido}'}
        client = cliente(data, Bucket(objetos))
        parte = client.originais_parte(itens)
        zf = zipfile.ZipFile(BytesIO(parte.conteudo))
        manifesto = list(csv.DictReader(StringIO(zf.read('manifesto.csv').decode('utf-8-sig'))))
        porid = {linha['id']: linha for linha in manifesto}
        self.assertEqual(porid[a]['caminho_usado'], 'calculado')
        self.assertEqual(porid[b]['caminho_usado'], 'imagem_url (alternativa)')
        self.assertEqual(porid[b]['caminho'], movido)
        self.assertEqual((porid[c]['status'], porid[c]['arquivo']), ('ausente', ''))
        self.assertEqual((parte.contagem('incluído'), parte.contagem('ausente'), parte.alternativas), (2, 1, 1))
        for linha in manifesto:
            if linha['arquivo']:
                self.assertEqual(hashlib.sha256(zf.read(linha['arquivo'])).hexdigest(), linha['sha256'])
        self.assertEqual(porid[a]['horario_brasilia'][:10], '15/11/2026')

    def test_falhas_de_rede_seguidas_interrompem(self):
        itens = self.periodo(8)
        client = cliente({}, Bucket({}, falhas=[caminho_original('pi-campo-01', n, ts) for ts, n in itens]))
        with self.assertRaises(ConnectionError):
            client.originais_parte(itens)
        poucas = cliente({}, Bucket({caminho_original('pi-campo-01', itens[1][1], itens[1][0]): b'ok'},
                                    falhas=[caminho_original('pi-campo-01', itens[0][1], itens[0][0])]))
        parte = montar_parte(poucas, itens[:2])
        self.assertEqual([l['status'] for l in parte.linhas], ['erro', 'incluído'])

    def test_lote_so_para_adm(self):
        client = cliente({}, Bucket({}))
        client.backend._admin.side_effect = PermissionError('Acesso não permitido')
        with self.assertRaises(PermissionError):
            client.originais_parte(self.periodo(2))
        self.assertEqual(client.publisher.bucket.lidos, [])

    def test_gallery_times_do_mais_antigo(self):
        client, _ = fake_client({'b': dict(timestamp_ms=20), 'a': dict(timestamp_ms=10), 'fora': dict(timestamp_ms=99)})
        self.assertEqual(client.gallery_times(0, 50), [(10, 'a'), (20, 'b')])

    def test_tamanhos_pela_listagem_das_pastas_utc(self):
        # 15/11 20:00 a 16/11 02:00 de Brasília cobre as pastas UTC de 15/11 (23:00) e 16/11.
        inicio, fim = brasilia_ms(2026, 11, 15, 20, 0), brasilia_ms(2026, 11, 16, 2, 0)
        objetos = {'originais/pi-campo-01/2026-11-15/a.jpg': b'1'*10, 'originais/pi-campo-01/2026-11-16/b.jpg': b'2'*20,
                   'originais/pi-campo-01/2026-11-17/fora.jpg': b'3', 'originais/outro/2026-11-16/x.jpg': b'4'}
        bucket = Bucket(objetos)
        client = cliente({}, bucket)
        self.assertEqual(client.original_sizes(inicio, fim), {'a': 10, 'b': 20})
        self.assertEqual([p for p, _ in bucket.listagens], ['originais/pi-campo-01/2026-11-15/', 'originais/pi-campo-01/2026-11-16/'])
        self.assertTrue(all(f == 'items(name,size),nextPageToken' for _, f in bucket.listagens))   # só nome e tamanho
        self.assertEqual(bucket.lidos, [])   # nenhum original baixado
        with self.assertRaises(OSError):
            cliente({}, Bucket({}, falhas=['listagem'])).original_sizes(inicio, fim)
        visitante = cliente({}, Bucket(objetos))
        visitante.backend._admin.side_effect = PermissionError('Acesso não permitido')
        with self.assertRaises(PermissionError):
            visitante.original_sizes(inicio, fim)


class GaleriaOriginalTests(unittest.TestCase):
    """Detalhes e lote na página da Galeria (AppTest), com cliente simulado."""
    def open(self, email='adm@demo.com', password='Adm@12345', bucket=True, ausentes=()):
        isolar_caches(self)
        self.now = datetime.combine(datetime.now(BRASILIA).date(), time(12, 0), BRASILIA)
        clock = patch('ui.periodo.agora', side_effect=lambda: self.now)
        clock.start()
        self.addCleanup(clock.stop)
        base = ms(self.now) - 60_000
        data = {f'img{i:02d}': dict(timestamp_ms=base - i*1000, thumbnail_base64=thumbnail(), water_fraction=.25,
                                    model_name='m', model_sha256='s', source_name='Webcam')
                for i in range(3)}
        real, _ = fake_client(data)
        client = Mock(endpoint='firebase://unit', device='pi-001', GALLERY_PAGE=24, originals_available=bucket)
        client.gallery_count.side_effect = real.gallery_count
        client.gallery_page.side_effect = lambda s, e, b=None: real.gallery_page(s, e, b)
        client.gallery_times.side_effect = real.gallery_times
        client.original_path.side_effect = real.original_path
        client.original_url.side_effect = lambda n: f'gs://{BUCKET}/' + real.original_path(n, data[n]['timestamp_ms'])
        client._object_from_url.side_effect = lambda url: url.split(BUCKET + '/', 1)[1]
        def original(n):
            if n in ausentes:
                raise OriginalAusente('sem original')
            return jpeg()
        client.original.side_effect = original
        client.original_sizes.side_effect = lambda s, e: {n: 300_000 for n in data}
        client.originais_parte.return_value = originais_lote.Parte(b'PK', 0, 3, [dict(status='incluído', caminho_usado='calculado')]*3)
        self.client = client
        env = {'MONITORAMENTO_AUTH': 'firebase', 'MONITORAMENTO_FONTE': 'firebase'}
        for item in (patch.dict(os.environ, env), patch('services.firebase_backend.FirebaseBackend', return_value=MockBackend(generate_data=False)),
                     patch('services.firebase_client.FirebaseClient', return_value=client)):
            item.start()
            self.addCleanup(item.stop)
        app = AppTest.from_file(str(ROOT/'app.py'), default_timeout=30).run()
        app.text_input[0].set_value(email)
        app.text_input[1].set_value(password)
        app.button[0].click().run()
        app.sidebar.radio[0].set_value('Galeria').run()
        self.assertFalse(app.exception)
        return app

    def detalhes(self, app, indice=0):
        [b for b in app.button if b.label == 'Detalhes'][indice].click().run()
        self.assertFalse(app.exception)
        return app

    def test_detalhes_mostra_caminho_utc_e_id_sem_baixar_o_original(self):
        app = self.detalhes(self.open())
        codigos = [c.value for c in app.code]
        self.assertIn('img00', codigos)
        self.assertTrue(any(c.startswith('originais/pi-001/') and c.endswith('/img00.jpg') for c in codigos))
        self.assertTrue(any('data em UTC' in c.value and '21:00 às 23:59' in c.value for c in app.caption))
        self.assertFalse(any('fica na Raspberry' in c.value for c in app.caption))
        self.client.original.assert_not_called()   # só no clique
        self.assertTrue(any(b.label == 'Ver imagem original' for b in app.button))

    # Clicar dentro do st.dialog no AppTest reexecuta a página inteira (o diálogo fecha); no Streamlit real o
    # diálogo é um fragmento e continua aberto. Por isso o conteúdo do diálogo é testado num script próprio.
    SCRIPT = """
import streamlit as st
from unittest.mock import Mock
from services.firebase_client import OriginalAusente
from ui.originais import ver_e_baixar
estado = st.session_state.setdefault('teste', {})
client = estado.setdefault('client', Mock(device='pi-campo-01', originals_available=True))
if 'ausente' in estado:
    client.original.side_effect = OriginalAusente('x')
elif 'falha' in estado:
    client.original.side_effect = TimeoutError('rede')
else:
    client.original.side_effect = None
    client.original.return_value = __import__('pathlib').Path(estado['jpeg']).read_bytes()
client.original_url.return_value = 'gs://b/originais/pi-campo-01/2026-11-16/c1.jpg'
client._object_from_url.return_value = estado.get('gravado', 'originais/pi-campo-01/2026-11-16/c1.jpg')
ver_e_baixar(client, dict(id='c1', timestamp_ms=1_763_253_000_000), 'originais/pi-campo-01/2026-11-16/c1.jpg')
"""

    def dialogo(self, **opcoes):
        caminho = Path(os.environ.get('TEMP', '.'))/'iarah_teste_original.jpg'
        caminho.write_bytes(jpeg())
        app = AppTest.from_string(self.SCRIPT)
        app.session_state['teste'] = dict(jpeg=str(caminho), **opcoes)
        return app.run()

    def test_ver_original_mostra_e_oferece_download(self):
        app = self.dialogo()
        client = app.session_state['teste']['client']
        client.original.assert_not_called()
        self.assertEqual([b.label for b in app.button], ['Ver imagem original'])
        app.button[0].click().run()
        self.assertFalse(app.exception)
        self.assertEqual(client.original.call_count, 1)
        self.assertEqual(len(app.get('download_button')), 1)
        self.assertFalse(any(b.label == 'Ver imagem original' for b in app.button))
        self.assertFalse(app.warning)   # caminho gravado igual ao calculado
        app.run()
        self.assertEqual(len(app.get('download_button')), 1)

    def test_caminho_gravado_diferente_avisa(self):
        app = self.dialogo(gravado='originais/pi-campo-01/2026-11-15/c1.jpg')
        app.button[0].click().run()
        self.assertTrue(any('diferente do calculado' in w.value for w in app.warning))

    def test_falha_do_storage_devolve_o_botao(self):
        app = self.dialogo(falha=True)
        app.button[0].click().run()
        self.assertFalse(app.exception)
        self.assertTrue(any('Storage indisponível' in w.value for w in app.warning))
        app.run()
        self.assertEqual([b.label for b in app.button], ['Ver imagem original'])

    def test_sem_original_e_sem_bucket_mensagem_sem_erro(self):
        app = self.dialogo(ausente=True)
        app.button[0].click().run()
        self.assertFalse(app.exception)
        self.assertTrue(any('não tem original no Storage' in i.value for i in app.info))
        self.assertEqual(len(app.get('download_button')), 0)
        app = self.detalhes(self.open(bucket=False))
        self.assertTrue(any('Originais não configurados' in i.value for i in app.info))
        self.assertFalse(any(b.label == 'Ver imagem original' for b in app.button))

    def test_lote_estimativa_antes_e_montagem_so_com_confirmacao(self):
        app = self.open()
        self.client.gallery_times.assert_not_called()   # abrir a Galeria não lê a lista do lote
        next(b for b in app.button if b.label == 'Preparar download do período').click().run()
        self.assertEqual(self.client.gallery_times.call_count, 1)
        texto = ' '.join(m.value for m in app.markdown)
        self.assertIn('3 imagens', texto)
        self.assertIn('879 KB no total (tamanhos lidos do Storage)', texto)   # 3 x 300.000 bytes
        self.client.originais_parte.assert_not_called()
        montar = next(b for b in app.button if b.label == 'Montar parte 1')
        self.assertTrue(montar.disabled)
        app.checkbox(key='originais_lote_ok_1').check().run()
        next(b for b in app.button if b.label == 'Montar parte 1').click().run()
        self.assertFalse(app.exception)
        self.assertEqual(self.client.originais_parte.call_count, 1)
        self.assertTrue(any(s.value == 'Todas as partes do período foram montadas.' for s in app.success))

    def preparar(self, app):
        next(b for b in app.button if b.label == 'Preparar download do período').click().run()
        self.assertFalse(app.exception)
        return app

    def test_a_preparar_some_no_clique(self):
        app = self.preparar(self.open())
        self.assertFalse(any(b.label == 'Preparar download do período' for b in app.button))   # sem esperar outro redesenho
        self.assertTrue(any(c.value == 'Período preparado. Use Recomeçar para refazer.' for c in app.caption))
        self.assertEqual(self.client.gallery_times.call_count, 1)
        next(b for b in app.button if b.label == 'Recomeçar').click().run()
        self.assertTrue(any(b.label == 'Preparar download do período' for b in app.button))

    def test_b_capturas_sem_original_pela_listagem(self):
        app = self.open()
        self.client.original_sizes.side_effect = lambda s, e: {'img00': 300_000}   # img01 e img02 fora da listagem
        app = self.preparar(app)
        self.assertEqual(self.client.original_sizes.call_count, 1)   # a mesma listagem da estimativa, nada a mais
        self.client.original.assert_not_called()
        self.assertTrue(any('2 de 3 captura(s) da Galeria não têm original no Storage' in w.value
                            and 'ausentes no manifesto' in w.value for w in app.warning))
        app = self.preparar(self.open())   # todas com original
        self.assertTrue(any(c.value == 'Todas as 3 capturas da Galeria têm original no Storage.' for c in app.caption))
        self.assertFalse(any('não têm original' in w.value for w in app.warning))

    def tres_partes(self):
        """Originais de 30 MB: uma imagem por parte (40 MB por parte), três partes."""
        app = self.open()
        self.client.original_sizes.side_effect = lambda s, e: {f'img{i:02d}': 30_000_000 for i in range(3)}
        self.client.originais_parte.side_effect = lambda itens, inicio: originais_lote.Parte(
            b'PK', inicio, inicio + 1, [dict(status='incluído', caminho_usado='calculado')])
        app = self.preparar(app)
        app.checkbox(key='originais_lote_ok_1').check().run()
        next(b for b in app.button if b.label == 'Montar parte 1').click().run()
        self.assertFalse(app.exception)
        return app

    def test_c_cada_parte_exige_confirmacao_nova(self):
        app = self.tres_partes()
        self.assertFalse(app.checkbox(key='originais_lote_ok_2').value)   # não herda a marcação da parte 1
        self.assertNotIn('originais_lote_ok_1', app.session_state)
        self.assertTrue(any('parte 2 de 3' in c.label for c in app.checkbox))

    def test_d_aviso_e_montar_so_depois_do_download(self):
        app = self.tres_partes()
        self.assertTrue(any(i.value == 'Baixe a parte 1 antes de montar a parte 2: ela será descartada da memória.' for i in app.info))
        app.checkbox(key='originais_lote_ok_2').check().run()
        self.assertTrue(next(b for b in app.button if b.label == 'Montar parte 2').disabled)   # parte 1 ainda não baixada
        # O AppTest não clica em download_button: o callback do botão é chamado como o Streamlit faz no clique.
        from ui.originais import _marcar_baixada
        _marcar_baixada(app.session_state['originais_lote'], 1)
        app.run()
        montar = next(b for b in app.button if b.label == 'Montar parte 2')
        self.assertFalse(montar.disabled)
        montar.click().run()
        self.assertEqual([c.args[1] for c in self.client.originais_parte.call_args_list], [0, 1])
        self.assertFalse(app.checkbox(key='originais_lote_ok_3').value)
        self.assertTrue(next(b for b in app.button if b.label == 'Montar parte 3').disabled)   # parte 2 ainda não baixada

    def test_d_callback_do_download_registra_a_parte(self):
        from ui.originais import _marcar_baixada
        estado = {'parte': 2}
        _marcar_baixada(estado, 2)
        self.assertEqual(estado['baixada'], 2)
    def test_visitante_nao_ve_o_lote(self):
        app = self.open('visitante@demo.com', 'Visita@12345')
        self.assertFalse(any(b.label == 'Preparar download do período' for b in app.button))
        self.assertFalse(any('Baixar originais do período' in e.label for e in app.expander))


if __name__ == '__main__':
    unittest.main()
