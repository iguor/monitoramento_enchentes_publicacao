"""Item 19 (01/12/2026): máscaras no Storage, "Ver máscaras" na Galeria e máscaras no lote do ADM."""
import base64
import csv
from io import BytesIO, StringIO
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
import zipfile

import numpy as np
from PIL import Image
from streamlit.testing.v1 import AppTest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from services.cache import ImageCache
from services.firebase_client import MascaraAusente, caminho_mascara, caminho_original
from segmentation_media import COLORS
from test_originais import Bucket, brasilia_ms, cliente, isolar_caches


def mascara_png():
    """Quatro faixas, uma por classe: 25% cada."""
    pixels = np.zeros((256, 256, 3), dtype=np.uint8)
    for indice, cor in enumerate(COLORS):
        pixels[indice*64:(indice+1)*64] = cor
    buffer = BytesIO()
    Image.fromarray(pixels).save(buffer, format='PNG')
    return buffer.getvalue()


def isolar_mascaras(test):
    isolar_caches(test)
    p = patch('services.cache.MASCARAS', ImageCache(max_entries=64, max_bytes=4_000_000))
    p.start()
    test.addCleanup(p.stop)


class CaminhoMascaraTests(unittest.TestCase):
    def test_mesma_pasta_utc_do_original(self):
        # A pasta do original já é conferida contra api/servicos.dia_utc em test_originais.
        ts = brasilia_ms(2026, 11, 15, 21, 30)   # 00:30 UTC do dia 16
        self.assertEqual(caminho_mascara('pi-campo-01', 'a1', ts), 'mascaras/pi-campo-01/2026-11-16/a1.png')
        self.assertEqual(caminho_original('pi-campo-01', 'a1', ts), 'originais/pi-campo-01/2026-11-16/a1.jpg')


class ClienteMascaraTests(unittest.TestCase):
    def setUp(self):
        isolar_mascaras(self)

    def test_baixa_so_o_caminho_calculado_e_guarda_em_cache(self):
        ts = brasilia_ms(2026, 11, 15, 10, 0)
        bucket = Bucket({caminho_mascara('pi-campo-01', 'a1', ts): mascara_png()})
        client = cliente({}, bucket)
        self.assertEqual(client.mascara('a1', ts), mascara_png())
        client.mascara('a1', ts)
        self.assertEqual(bucket.lidos, ['mascaras/pi-campo-01/2026-11-15/a1.png'])   # 1 download
        self.assertEqual(client.leituras, [])   # nenhuma leitura do RTDB

    def test_ausente_e_falha_de_rede(self):
        ts = brasilia_ms(2026, 11, 15, 10, 0)
        with self.assertRaises(MascaraAusente):
            cliente({}, Bucket({})).mascara('a1', ts)
        with self.assertRaises(OSError) as ctx:
            cliente({}, Bucket({}, falhas=[caminho_mascara('pi-campo-01', 'a1', ts)])).mascara('a1', ts)
        self.assertNotIsInstance(ctx.exception, MascaraAusente)

    def test_prefixos_permitidos_so_do_proprio_dispositivo(self):
        client = cliente({}, Bucket({'mascaras/pi-campo-01/2026-11-15/a.png': b'\x89PNG'}))
        self.assertEqual(client._download_object('mascaras/pi-campo-01/2026-11-15/a.png'), b'\x89PNG')
        for objeto in ('mascaras/outro/2026-11-15/a.png', 'mascaras/pi-campo-01/../x/a.png', 'previas/pi-campo-01/a.png',
                       'outro/pi-campo-01/a.png'):
            with self.assertRaises(ValueError):
                client._download_object(objeto)
        grande = cliente({}, Bucket({'mascaras/pi-campo-01/2026-11-15/g.png': b'\x89PNG' + b'0'*200_000}))
        with self.assertRaises(OSError):
            grande._download_object('mascaras/pi-campo-01/2026-11-15/g.png')


class LoteComMascarasTests(unittest.TestCase):
    def setUp(self):
        isolar_mascaras(self)

    def test_zip_com_mascaras_e_manifesto(self):
        inicio = brasilia_ms(2026, 11, 15, 20, 0)
        itens = [(inicio + i*120_000, f'c{i}') for i in range(3)]
        objetos = {caminho_original('pi-campo-01', n, ts): b'\xff\xd8' + n.encode() for ts, n in itens}
        objetos[caminho_mascara('pi-campo-01', 'c0', itens[0][0])] = mascara_png()
        objetos[caminho_mascara('pi-campo-01', 'c2', itens[2][0])] = mascara_png()
        falhas = [caminho_mascara('pi-campo-01', 'c2', itens[2][0])]
        client = cliente({}, Bucket(objetos, falhas=falhas))
        parte = client.originais_parte(itens, 0, mascaras=True)
        with zipfile.ZipFile(BytesIO(parte.conteudo)) as zf:
            nomes = zf.namelist()
            manifesto = list(csv.DictReader(StringIO(zf.read('manifesto.csv').decode('utf-8-sig'))))
        self.assertEqual(len([n for n in nomes if n.startswith('mascaras/') and n.endswith('.png')]), 1)
        self.assertEqual([l['mascara_status'] for l in manifesto], ['incluído', 'ausente', 'erro'])
        self.assertEqual([l['status'] for l in manifesto], ['incluído']*3)   # a falha da máscara não afeta o original
        self.assertTrue(manifesto[0]['mascara_sha256'])
        # Sem a opção: o manifesto de antes, sem as colunas da máscara.
        sem = client.originais_parte(itens, 0)
        with zipfile.ZipFile(BytesIO(sem.conteudo)) as zf:
            self.assertFalse([n for n in zf.namelist() if n.startswith('mascaras/')])
            self.assertNotIn('mascara_status', zf.read('manifesto.csv').decode('utf-8-sig'))


class VerMascarasTests(unittest.TestCase):
    SCRIPT = """
import streamlit as st
from unittest.mock import Mock
from services.firebase_client import MascaraAusente
from ui.mascaras import ver
estado = st.session_state['teste']
if 'client' not in estado:
    client = Mock(device='pi-campo-01', originals_available=True)
    if estado.get('ausente'):
        client.mascara.side_effect = MascaraAusente('x')
    elif estado.get('falha'):
        client.mascara.side_effect = OSError('rede')
    else:
        client.mascara.return_value = open(estado['png'], 'rb').read()
    estado['client'] = client
ver(estado['client'], dict(id='c1', timestamp_ms=1_763_253_000_000))
"""

    def abrir(self, **opcoes):
        import os
        caminho = Path(os.environ.get('TEMP', '.'))/'iarah_teste_mascara.png'
        caminho.write_bytes(mascara_png())
        app = AppTest.from_string(self.SCRIPT)
        app.session_state['teste'] = dict(png=str(caminho), **opcoes)
        return app.run()

    def test_so_baixa_no_clique_e_mostra_as_camadas_com_zip(self):
        app = self.abrir()
        client = app.session_state['teste']['client']
        client.mascara.assert_not_called()
        self.assertEqual([b.label for b in app.button], ['Ver máscaras'])
        app.button[0].click().run()
        self.assertFalse(app.exception)
        self.assertEqual(client.mascara.call_count, 1)
        self.assertEqual({m.label: m.value for m in app.metric},
                         {'Fundo': '25.0%', 'Vegetação': '25.0%', 'Margem': '25.0%', 'Água': '25.0%'})
        botao = app.get('download_button')[0].proto
        self.assertEqual(botao.label, 'Baixar máscaras (ZIP)')

    def test_sem_mascara_e_falha(self):
        app = self.abrir(ausente=True)
        app.button[0].click().run()
        self.assertTrue(any('ainda não tem máscara' in i.value for i in app.info))
        app = self.abrir(falha=True)
        app.button[0].click().run()
        self.assertTrue(any('Storage indisponível' in w.value for w in app.warning))
        self.assertEqual([b.label for b in app.button], [])   # o botão volta no próximo redesenho
        app.run()
        self.assertEqual([b.label for b in app.button], ['Ver máscaras'])


if __name__ == '__main__':
    unittest.main()
