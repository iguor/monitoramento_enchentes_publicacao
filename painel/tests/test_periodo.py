"""Período com data e hora (Brasília): validação, fuso, virada de dia, sem limite de duração, minuto final,
atalhos, hora digitada, recorte do cache e consulta limitada do intervalo personalizado."""
from datetime import date, datetime, time, timezone
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch
from streamlit.testing.v1 import AppTest
from services.mock_backend import MockBackend

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from services.cache import HistoryStore, ImageCache, RANGES
from services.firebase_client import FirebaseClient
from ui.periodo import BRASILIA, Intervalo, atalho, ler_hora, mover_fim, validar

AGORA = datetime(2026, 11, 5, 14, 37, 20, tzinfo=BRASILIA)


def ms(texto):
    """'2026-11-05 14:37' em Brasília -> ms UTC."""
    return int(datetime.strptime(texto, '%Y-%m-%d %H:%M').replace(tzinfo=BRASILIA).timestamp()*1000)


class ValidacaoTests(unittest.TestCase):
    def ok(self, di, hi, df, hf, **kw):
        intervalo, erro, aviso = validar(di, hi, df, hf, AGORA, **kw)
        self.assertIsNone(erro)
        return intervalo, aviso

    def erro(self, di, hi, df, hf):
        intervalo, erro, _ = validar(di, hi, df, hf, AGORA)
        self.assertIsNone(intervalo)
        return erro

    def test_fuso_brasilia_para_utc(self):
        intervalo, _ = self.ok(date(2026, 11, 5), time(0, 0), date(2026, 11, 5), time(8, 0))
        self.assertEqual(datetime.fromtimestamp(intervalo.inicio_ms/1000, timezone.utc).isoformat(), '2026-11-05T03:00:00+00:00')

    def test_minuto_final_incluido(self):
        intervalo, _ = self.ok(date(2026, 11, 4), time(8, 0), date(2026, 11, 4), time(18, 59))
        self.assertEqual(intervalo.fim_ms, ms('2026-11-04 18:59') + 59_999)  # 18:59:59,999 entra
        self.assertLess(intervalo.fim_ms, ms('2026-11-04 19:00'))             # 19:00:00,000 não entra
        self.assertFalse(intervalo.ate_agora)

    def test_virada_de_dia(self):
        intervalo, _ = self.ok(date(2026, 11, 4), time(23, 30), date(2026, 11, 5), time(0, 30))
        self.assertEqual(intervalo.fim_ms - intervalo.inicio_ms, 3600_000 + 59_999)

    def test_fim_igual_ou_anterior(self):
        self.assertIn('depois do início', self.erro(date(2026, 11, 4), time(10, 0), date(2026, 11, 4), time(10, 0)))
        self.assertIn('depois do início', self.erro(date(2026, 11, 4), time(10, 0), date(2026, 11, 3), time(23, 0)))

    def test_inicio_no_futuro_tem_erro_proprio(self):
        # Sem a regra, o ajuste do fim para agora viraria "fim anterior ao início".
        self.assertEqual(self.erro(date(2026, 11, 5), time(15, 0), date(2026, 11, 5), time(16, 0)), 'O início está no futuro.')

    def test_fim_no_futuro_ajusta_para_agora_com_aviso(self):
        intervalo, aviso = self.ok(date(2026, 11, 5), time(8, 0), date(2026, 11, 5), time(20, 0))
        self.assertEqual(intervalo.fim_ms, int(AGORA.timestamp()*1000))
        self.assertTrue(intervalo.ate_agora)
        self.assertIn('ajustado para agora', aviso)

    def test_fim_no_minuto_atual_sem_aviso(self):
        intervalo, aviso = self.ok(date(2026, 11, 5), time(8, 0), date(2026, 11, 5), time(14, 37))
        self.assertIsNone(aviso)
        self.assertEqual(intervalo.fim_ms, int(AGORA.timestamp()*1000))

    def test_sem_limite_de_7_dias(self):
        # Item 4 (01/12/2026): qualquer duração desde a primeira captura; acima de 7 dias o período é "longo".
        from ui.periodo import longo
        for inicio in (date(2026, 10, 29), date(2026, 10, 22), date(2026, 10, 6)):   # 7 dias e 1 min, 14 e 30 dias
            intervalo, aviso = self.ok(inicio, time(10, 0), date(2026, 11, 5), time(10, 1))
            self.assertIsNone(aviso)
            self.assertTrue(longo(intervalo.inicio_ms, intervalo.fim_ms))
        curto, _ = self.ok(date(2026, 10, 29), time(10, 0), date(2026, 11, 5), time(9, 59))
        self.assertFalse(longo(curto.inicio_ms, curto.fim_ms))   # 7 dias inteiros: ainda curto (até 23:59,999 s a menos)

    def test_estimativa_de_download(self):
        from ui.periodo import estimativa
        dia = 86_400_000
        for dias, mb in ((7, 6.9), (14, 13.8), (30, 29.5)):
            valor, pct = estimativa(0, dias*dia)
            self.assertAlmostEqual(valor, mb, delta=0.1)
            self.assertAlmostEqual(pct, 100*valor/360)
        self.assertAlmostEqual(estimativa(0, 30*dia, nos=2)[0], 2*estimativa(0, 30*dia)[0])

    def test_fim_em_agora_vale_o_momento_da_aplicacao(self):
        # "Hoje" preenchido às 14:00 e aplicado às 14:37: o fim é agora, não 14:00:59.
        intervalo, aviso = self.ok(date(2026, 11, 5), time(0, 0), date(2026, 11, 5), time(14, 0), fim_em_agora=True)
        self.assertEqual((intervalo.fim_ms, intervalo.ate_agora, aviso), (int(AGORA.timestamp()*1000), True, None))


class AtalhosTests(unittest.TestCase):
    def test_hoje_ontem_e_ultima_hora(self):
        self.assertEqual(atalho('Hoje', AGORA), (date(2026, 11, 5), time(0, 0), date(2026, 11, 5), time(14, 37), True))
        self.assertEqual(atalho('Ontem', AGORA), (date(2026, 11, 4), time(0, 0), date(2026, 11, 4), time(23, 59), False))
        meia_noite = datetime(2026, 11, 5, 0, 20, tzinfo=BRASILIA)
        self.assertEqual(atalho('Última hora', meia_noite), (date(2026, 11, 4), time(23, 20), date(2026, 11, 5), time(0, 20), True))

    def test_mover_fim(self):
        aberto = Intervalo(ms('2026-11-05 00:00'), ms('2026-11-05 14:00'), True)
        movido, erro = mover_fim(aberto, AGORA)
        self.assertIsNone(erro)
        self.assertEqual((movido.inicio_ms, movido.fim_ms), (aberto.inicio_ms, int(AGORA.timestamp()*1000)))
        fechado = Intervalo(ms('2026-11-04 00:00'), ms('2026-11-04 23:59') + 59_999, False)
        self.assertEqual(mover_fim(fechado, AGORA), (fechado, None))
        longo = Intervalo(ms('2026-10-06 14:00'), ms('2026-11-05 14:00'), True)   # 30 dias: sem limite
        movido, erro = mover_fim(longo, AGORA)
        self.assertIsNone(erro)
        self.assertEqual(movido.fim_ms, int(AGORA.timestamp()*1000))


class HoraDigitadaTests(unittest.TestCase):
    def test_formatos_aceitos(self):
        for texto in ('0930', '09:30', ' 09:30 '):
            self.assertEqual(ler_hora(texto), time(9, 30), texto)
        self.assertEqual(ler_hora('2359'), time(23, 59))
        self.assertEqual(ler_hora('1000'), time(10, 0))

    def test_so_hora_completa(self):
        # Pedido de 23/11/2026: sem formatos quebrados; a hora tem de vir completa (HH:MM ou HHMM).
        for texto in ('930', '9:30', '9h30', '09H30', '10h15', '9.30', '09:3'):
            with self.assertRaisesRegex(ValueError, 'Digite a hora completa, HH:MM ou HHMM'):
                ler_hora(texto)

    def test_recusas_com_mensagem(self):
        with self.assertRaisesRegex(ValueError, '24:00 não existe'):
            ler_hora('24:00')
        with self.assertRaisesRegex(ValueError, 'minutos vão de 00 a 59'):
            ler_hora('09:60')
        for texto in ('', 'abc', '9', '12345'):
            with self.assertRaisesRegex(ValueError, 'HH:MM ou HHMM'):
                ler_hora(texto)


class CacheTests(unittest.TestCase):
    def test_snapshot_so_quando_cobre(self):
        clock = Mock(return_value=1_000_000.0)
        store = HistoryStore(clock=clock)
        rows = {f'a{i}': dict(timestamp_ms=1_000_000_000 - i*60_000) for i in range(30)}
        store.fetch(lambda start: {k: v for k, v in rows.items() if v['timestamp_ms'] >= start}, 1_000_000_000 - 3600_000)
        dentro = store.snapshot(1_000_000_000 - 600_000, 1_000_000_000 - 300_000)
        self.assertEqual(len(dentro), 6)
        self.assertIsNone(store.snapshot(1_000_000_000 - 7200_000, 1_000_000_000))       # início antes do carregado
        self.assertIsNone(store.snapshot(1_000_000_000 - 600_000, 1_000_000_000 + 61_000))  # desatualizado após o fim

    def test_lru_limita_bytes(self):
        cache = ImageCache(max_entries=8, max_bytes=100)
        for i in range(5):
            cache.put(i, f'v{i}', 30)
        self.assertEqual(cache.total_bytes(), 90)
        self.assertIsNone(cache.get(0))
        cache.put('grande', 'x', 101)  # sozinho passa do limite: não guarda
        self.assertIsNone(cache.get('grande'))
        self.assertEqual(cache.get(4), 'v4')


class Query:
    def __init__(self, rows, calls):
        self.rows, self.calls, self.start, self.end = rows, calls, None, None

    def order_by_child(self, key):
        return self

    def start_at(self, value):
        self.start = value
        return self

    def end_at(self, value):
        self.end = value
        return self

    def get(self):
        self.calls.append((self.start, self.end))
        return {k: v for k, v in self.rows.items()
                if v['timestamp_ms'] >= self.start and (self.end is None or v['timestamp_ms'] <= self.end)}


class ConsultaPersonalizadaTests(unittest.TestCase):
    def client(self, project):
        now = int(datetime.now(timezone.utc).timestamp()*1000)
        rows = {f'a{i:03d}': dict(timestamp_ms=now - i*120_000) for i in range(200)}
        calls = []
        client = FirebaseClient.__new__(FirebaseClient)
        client.device, client.token, client.backend = 'pi-001', 'token', Mock()
        client.backend.settings.project_id = project
        client.backend.db.reference.side_effect = lambda path, app=None: Query(rows, calls)
        return client, calls, now

    def test_dentro_do_cache_nao_consulta(self):
        client, calls, now = self.client('dentro')
        client.analyses(since_ms=now - 6*3600_000)  # período relativo carrega 6 h no cache
        antes = len(calls)
        rows = client.analyses(since_ms=now - 3600_000, until_ms=now - 1800_000)
        self.assertEqual(len(calls), antes)
        self.assertEqual(len(rows), 16)

    def test_fora_do_cache_consulta_limitada_sem_ampliar(self):
        client, calls, now = self.client('fora')
        client.analyses(since_ms=now - 3600_000)
        inicio, fim = now - 5*3600_000, now - 4*3600_000
        rows = client.analyses(since_ms=inicio, until_ms=fim)
        self.assertEqual(calls[-1], (inicio, fim))  # start_at e end_at: nunca o nó inteiro
        self.assertEqual(len(rows), 31)
        client.analyses(since_ms=inicio, until_ms=fim)
        self.assertEqual(len(calls), 2)  # repetição: LRU de intervalos fechados
        from services.cache import history
        self.assertEqual(history('fora', 'analises', 'pi-001').loaded_from, now - 3600_000)  # não ampliou

    def test_intervalo_recente_nao_vai_para_o_lru(self):
        client, calls, now = self.client('recente')
        client.analyses(since_ms=now - 3600_000, until_ms=now)
        self.assertIsNone(RANGES.get(('recente', 'analises', 'pi-001', now - 3600_000, now)))


class DashboardPersonalizadoTests(unittest.TestCase):
    def test_intervalo_fechado_no_grafico_e_sem_redesenho_consultando(self):
        hoje = datetime.now(BRASILIA).date()
        meio_dia = datetime.combine(hoje, time(12, 0), BRASILIA)
        at = lambda h, m, s=0: datetime.combine(hoje, time(h, m, s), BRASILIA)
        record = lambda name, moment: dict(id=name, timestamp=moment.astimezone(timezone.utc).isoformat(),
                                           timestamp_ms=int(moment.timestamp()*1000), water_fraction=.3, inference_ms=6100,
                                           source_name='Webcam USB Logitech C270', calibrated=False, model_sha256='9f'*32,
                                           reason='', processing_site='raspberry')
        # O cliente simulado devolve também registros fora do intervalo: o painel precisa recortar.
        rows = [record('antes', at(7, 59, 59)), record('inicio', at(8, 0)), record('fim', at(9, 59, 59)), record('depois', at(10, 0))]
        client = Mock(endpoint='firebase://unit', device='pi-001')
        client.analyses.return_value = rows
        client.readings.return_value = dict(readings=[])
        client.heartbeat.return_value = dict(heartbeat=None, active=False)
        patches = [patch.dict(os.environ, {'MONITORAMENTO_AUTH': 'firebase', 'MONITORAMENTO_FONTE': 'firebase'}),
                   patch('services.firebase_backend.FirebaseBackend', return_value=MockBackend(generate_data=False)),
                   patch('services.firebase_client.FirebaseClient', return_value=client),
                   patch('ui.periodo.agora', return_value=meio_dia)]
        for item in patches:
            item.start()
            self.addCleanup(item.stop)
        app = AppTest.from_file(str(Path(__file__).resolve().parents[2]/'app.py'), default_timeout=30).run()
        app.text_input[0].set_value('adm@demo.com')
        app.text_input[1].set_value('Adm@12345')
        app.button[0].click().run()
        app.sidebar.radio[0].set_value('Dashboard').run()
        app.selectbox(key='periodo_Dashboard').set_value('Personalizado').run()
        self.assertFalse(app.exception)
        chave = 'periodo_personalizado_Dashboard'
        app.text_input(key=chave+'_hi').set_value('08:00')
        app.text_input(key=chave+'_hf').set_value('09:59')
        next(b for b in app.button if b.label == 'Aplicar').click().run()
        self.assertFalse(app.exception)
        kwargs = client.analyses.call_args.kwargs
        self.assertEqual((kwargs['since_ms'], kwargs['until_ms']), (int(at(8, 0).timestamp()*1000), int(at(9, 59).timestamp()*1000) + 59_999))
        self.assertEqual({m.label: m.value for m in app.metric}['Análises registradas'], '2')  # 08:00 e 09:59:59
        self.assertTrue(any(c.value.startswith('Intervalo fechado:') for c in app.caption))
        calls = client.analyses.call_count
        app.run()  # redesenho (como o de 10 s): usa o resultado guardado
        self.assertEqual(client.analyses.call_count, calls)
        client.analyses.return_value = []
        next(b for b in app.button if b.label == 'Ontem').click().run()  # atalho já aplica
        self.assertEqual(client.analyses.call_args.kwargs['until_ms'], int(at(23, 59).timestamp()*1000) - 86_400_000 + 59_999)
        self.assertTrue(any(i.value == 'Nenhuma captura neste período.' for i in app.info))


if __name__ == '__main__':
    unittest.main()
