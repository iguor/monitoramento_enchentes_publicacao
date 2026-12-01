"""Item 4 (01/12/2026): períodos maiores que 7 dias no Dashboard, na Galeria e nos Logs.

Fatias diárias com cache dos dias fechados, leitura só em "Aplicar", sem recarga automática, gráfico agregado
por hora ou por dia e tabela paginada. Os períodos de até 7 dias continuam como antes (test_cache, test_periodo)."""
from datetime import datetime, time, timedelta, timezone
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

import pandas as pd
from streamlit.testing.v1 import AppTest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from services.agregacao import agregar, pagina, regra
from services.cache import DayStore, dias_brasilia
from services.firebase_client import FirebaseClient
from services.mock_backend import MockBackend
from ui.periodo import BRASILIA

ROOT = Path(__file__).resolve().parents[1]
DIA = 86_400_000


def ms(momento):
    return int(momento.timestamp()*1000)


class Relogio:
    def __init__(self, agora_s):
        self.agora = agora_s

    def __call__(self):
        return self.agora


class Consultas:
    """query(início, fim) sobre registros em memória, registrando cada consulta."""
    def __init__(self, linhas):
        self.linhas, self.chamadas = linhas, []

    def __call__(self, inicio, fim):
        self.chamadas.append((inicio, fim))
        return {k: v for k, v in self.linhas.items() if inicio <= v['timestamp_ms'] <= fim}


def capturas(inicio, dias, passo_ms=3_600_000):
    """Uma captura por hora (padrão) desde `inicio`, por `dias` dias."""
    return {f'a{i:05d}': dict(timestamp_ms=inicio + i*passo_ms, water_fraction=.5, capture=dict(grande='x'*100))
            for i in range(dias*DIA // passo_ms)}


class DiasBrasiliaTests(unittest.TestCase):
    def test_dias_de_brasilia_em_utc(self):
        inicio = ms(datetime(2026, 11, 14, 11, 52, tzinfo=BRASILIA))
        fim = ms(datetime(2026, 11, 16, 0, 10, tzinfo=BRASILIA))
        dias = dias_brasilia(inicio, fim)
        self.assertEqual(len(dias), 3)
        self.assertEqual(dias[0][0], ms(datetime(2026, 11, 14, 0, 0, tzinfo=BRASILIA)))   # 03:00 UTC
        self.assertEqual(dias[0][1] + 1, dias[1][0])
        self.assertEqual(dias[-1][1], ms(datetime(2026, 11, 17, 0, 0, tzinfo=BRASILIA)) - 1)


class DayStoreTests(unittest.TestCase):
    def setUp(self):
        self.agora = datetime(2026, 12, 1, 14, 37, tzinfo=BRASILIA)
        self.inicio = ms(self.agora - timedelta(days=30))
        self.consultas = Consultas(capturas(ms(datetime(2026, 10, 30, 0, 0, tzinfo=BRASILIA)), 33))
        self.store = DayStore(clock=Relogio(self.agora.timestamp()))

    def test_primeira_consulta_por_dia_e_repeticao_so_le_o_dia_aberto(self):
        linhas = self.store.fetch(('p', 'analises', 'd'), self.consultas, self.inicio, ms(self.agora))
        self.assertEqual(len(self.consultas.chamadas), 31)   # 30 dias fechados + hoje
        self.assertTrue(all(self.inicio <= r['timestamp_ms'] <= ms(self.agora) for r in linhas))
        self.assertEqual(linhas, sorted(linhas, key=lambda r: (r['timestamp_ms'], r['id']), reverse=True))
        esperado = sum(1 for v in self.consultas.linhas.values() if self.inicio <= v['timestamp_ms'] <= ms(self.agora))
        self.assertEqual(len(linhas), esperado)
        # Dias fechados: o dia inteiro é lido (o primeiro dia também), para servir a outros recortes.
        primeiro = dias_brasilia(self.inicio, self.inicio)[0]
        self.assertIn(primeiro, self.consultas.chamadas)
        # Hoje (aberto): só o trecho pedido.
        hoje = dias_brasilia(ms(self.agora), ms(self.agora))[0]
        self.assertEqual(self.consultas.chamadas[-1], (hoje[0], ms(self.agora)))
        self.consultas.chamadas.clear()
        de_novo = self.store.fetch(('p', 'analises', 'd'), self.consultas, self.inicio, ms(self.agora))
        self.assertEqual(self.consultas.chamadas, [(hoje[0], ms(self.agora))])   # só hoje
        self.assertEqual(de_novo, linhas)

    def test_dia_que_acabou_ha_menos_de_10_min_nao_fica_no_cache(self):
        self.store.clock = Relogio(datetime(2026, 12, 1, 0, 5, tzinfo=BRASILIA).timestamp())
        ontem = ms(datetime(2026, 11, 30, 8, 0, tzinfo=BRASILIA))
        fim = ms(datetime(2026, 11, 30, 23, 59, tzinfo=BRASILIA))
        self.store.fetch(('p', 'analises', 'd'), self.consultas, ontem - 8*DIA, fim)
        self.consultas.chamadas.clear()
        self.store.fetch(('p', 'analises', 'd'), self.consultas, ontem - 8*DIA, fim)
        self.assertEqual(self.consultas.chamadas, [(ms(datetime(2026, 11, 30, 0, 0, tzinfo=BRASILIA)), fim)])

    def test_enxuga_e_respeita_o_limite_de_memoria(self):
        enxugar = lambda r: {k: r[k] for k in ('id', 'timestamp_ms')}
        linhas = self.store.fetch(('p', 'analises', 'd'), self.consultas, self.inicio, ms(self.agora), enxugar)
        self.assertNotIn('capture', linhas[-1])
        pequeno = DayStore(max_entries=5, clock=Relogio(self.agora.timestamp()))
        pequeno.fetch(('p', 'analises', 'd'), self.consultas, self.inicio, ms(self.agora))
        self.assertEqual(len(pequeno.fatias.items), 5)

    def test_cliente_usa_fatias_so_acima_de_7_dias(self):
        agora = int(datetime.now(timezone.utc).timestamp()*1000)
        linhas = {f'a{i:04d}': dict(timestamp_ms=agora - i*3_600_000, water_fraction=.4, capture={'x': 1},
                                    quality=dict(imagem_inadequada=True, motivo='escura', brilho=10))
                  for i in range(24*20)}
        chamadas = []

        class Ref:
            def order_by_child(self, _):
                return self

            def start_at(self, v):
                self.s = v
                return self

            def end_at(self, v):
                self.e = v
                return self

            def get(self):
                chamadas.append((self.s, self.e))
                return {k: v for k, v in linhas.items() if self.s <= v['timestamp_ms'] <= self.e}

        client = FirebaseClient.__new__(FirebaseClient)
        client.device, client.token, client.backend = 'pi-001', 'token', Mock()
        client.backend.settings.project_id = 'longo-unit'
        client.backend.db.reference.side_effect = lambda path, app=None: Ref()
        rows = client.analyses(since_ms=agora - 14*DIA, until_ms=agora)
        self.assertGreaterEqual(len(chamadas), 14)   # fatias diárias, nunca o nó inteiro
        self.assertEqual(len(rows), 24*14 + 1)
        self.assertNotIn('capture', rows[0])          # enxuto
        self.assertEqual(rows[0]['quality'], dict(imagem_inadequada=True, motivo='escura'))
        chamadas.clear()
        client.analyses(since_ms=agora - 7*DIA, until_ms=agora)   # 7 dias: caminho de antes (uma consulta)
        self.assertEqual(len(chamadas), 1)


class AgregacaoTests(unittest.TestCase):
    def test_regra_por_duracao(self):
        self.assertIsNone(regra(0, 3*DIA))
        self.assertEqual(regra(0, 3*DIA + 1), 'h')
        self.assertEqual(regra(0, 31*DIA), 'h')
        self.assertEqual(regra(0, 31*DIA + 1), 'D')

    def test_media_por_hora_e_por_dia(self):
        indice = pd.date_range('2026-11-14 00:00', periods=24*30, freq='2min')   # 24 h
        frame = pd.DataFrame({'Água (%)': [10.0 if i % 2 else 30.0 for i in range(len(indice))]}, index=indice)
        horas = agregar(frame, 'h')
        self.assertEqual(len(horas), 24)
        self.assertTrue((horas['Água (%)'] == 20.0).all())
        self.assertEqual(len(agregar(frame, 'D')), 1)
        self.assertIs(agregar(frame, None), frame)

    def test_paginas(self):
        self.assertEqual(pagina(120, 50, 1), (3, 1, 0, 50))
        self.assertEqual(pagina(120, 50, 3), (3, 3, 100, 120))
        self.assertEqual(pagina(120, 50, 9), (3, 3, 100, 120))
        self.assertEqual(pagina(0, 50, 1), (1, 1, 0, 0))


def abrir(client, pagina_):
    patches = [patch.dict(os.environ, {'MONITORAMENTO_AUTH': 'firebase', 'MONITORAMENTO_FONTE': 'firebase'}),
               patch('services.firebase_backend.FirebaseBackend', return_value=MockBackend(generate_data=False)),
               patch('services.firebase_client.FirebaseClient', return_value=client)]
    for item in patches:
        item.start()
    app = AppTest.from_file(str(ROOT/'app.py'), default_timeout=30).run()
    app.text_input[0].set_value('adm@demo.com')
    app.text_input[1].set_value('Adm@12345')
    app.button[0].click().run()
    app.sidebar.radio[0].set_value(pagina_).run()
    return app, patches


class TelasTests(unittest.TestCase):
    def cliente(self, quantas=130):
        agora = datetime.now(BRASILIA)
        registro = lambda i: dict(id=f'a{i:04d}', timestamp=(agora - timedelta(hours=i)).astimezone(timezone.utc).isoformat(),
                                  timestamp_ms=ms(agora - timedelta(hours=i)), water_fraction=.3, inference_ms=5000,
                                  source_name='C270', calibrated=False, model_sha256='9f'*32, reason='',
                                  processing_site='raspberry')
        client = Mock(endpoint='firebase://unit', device='pi-campo-01')
        client.analyses.return_value = [registro(i) for i in range(quantas)]
        client.readings.return_value = dict(readings=[])
        client.heartbeat.return_value = dict(heartbeat=None, active=False)
        client.capture_bounds.return_value = (ms(agora - timedelta(days=40)), ms(agora))
        client.alerts.return_value = []
        client.events.return_value = []
        client.LOG_MAX = 2000
        return client

    def fechar(self, patches):
        for item in patches:
            item.stop()

    def test_dashboard_30_dias_le_so_em_aplicar_e_nao_recarrega(self):
        client = self.cliente()
        app, patches = abrir(client, 'Dashboard')
        self.addCleanup(self.fechar, patches)
        antes = client.analyses.call_count
        app.selectbox(key='periodo_Dashboard').set_value('Últimos 30 dias').run()
        self.assertFalse(app.exception)
        self.assertEqual(client.analyses.call_count, antes)   # escolher não consulta
        self.assertTrue(any('clique em "Aplicar"' in i.value for i in app.info))
        self.assertTrue(any('Estimativa sem cache: ~29.5 MB' in c.value or 'Estimativa sem cache: ~29,5 MB' in c.value
                            for c in app.caption))
        next(b for b in app.button if b.label == 'Aplicar').click().run()
        self.assertFalse(app.exception)
        kwargs = client.analyses.call_args.kwargs
        self.assertAlmostEqual(kwargs['until_ms'] - kwargs['since_ms'], 30*DIA, delta=1000)
        lidas = client.analyses.call_count
        app.run()   # redesenho de 10 s
        app.run()
        self.assertEqual(client.analyses.call_count, lidas)
        self.assertTrue(any('média por hora' in c.value for c in app.caption))
        self.assertEqual(len(app.dataframe[0].value), 50)   # tabela paginada
        app.number_input(key='pagina_dashboard_analises').set_value(3).run()
        self.assertEqual(len(app.dataframe[0].value), 30)
        self.assertEqual(client.analyses.call_count, lidas)

    def test_desde_a_primeira_captura(self):
        client = self.cliente(10)
        app, patches = abrir(client, 'Dashboard')
        self.addCleanup(self.fechar, patches)
        app.selectbox(key='periodo_Dashboard').set_value('Desde a primeira captura').run()
        next(b for b in app.button if b.label == 'Aplicar').click().run()
        self.assertFalse(app.exception)
        self.assertEqual(client.analyses.call_args.kwargs['since_ms'], client.capture_bounds.return_value[0])

    def test_periodo_curto_continua_automatico(self):
        client = self.cliente(10)
        app, patches = abrir(client, 'Dashboard')
        self.addCleanup(self.fechar, patches)
        self.assertNotIn('until_ms', client.analyses.call_args.kwargs)   # 24 h: cache com leitura incremental
        self.assertTrue(any('Atualização automática' in c.value for c in app.caption))

    def test_logs_em_periodo_longo_nao_releem(self):
        client = self.cliente(1)
        app, patches = abrir(client, 'Logs')
        self.addCleanup(self.fechar, patches)
        app.selectbox(key='periodo_Logs').set_value('Últimos 14 dias').run()
        next(b for b in app.button if b.label == 'Aplicar').click().run()
        self.assertFalse(app.exception)
        inicio, fim = client.events.call_args.args
        self.assertAlmostEqual(fim - inicio, 14*DIA, delta=1000)
        lidas = client.events.call_count
        with patch('ui.logs.time.time', return_value=fim/1000 + 120):   # 2 min depois: o TTL de 60 s já passou
            app.run()
        self.assertEqual(client.events.call_count, lidas)

    def test_logs_avisam_o_limite_de_registros(self):
        client = self.cliente(1)
        agora = ms(datetime.now(BRASILIA))
        client.LOG_MAX = 3
        client.events.return_value = [dict(id=f'e{i}', timestamp_ms=agora - i*1000, tipo='camera_falha',
                                           severidade='erro', mensagem='x') for i in range(3)]
        app, patches = abrir(client, 'Logs')
        self.addCleanup(self.fechar, patches)
        self.assertTrue(any('3 registros mais recentes' in w.value for w in app.warning))


if __name__ == '__main__':
    unittest.main()
