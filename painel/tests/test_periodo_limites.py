"""Período (23/11/2026): hora só completa e mostrada como HH:MM, calendário limitado às datas com capturas,
igual em Galeria, Dashboard e Logs."""
from datetime import date, datetime, time, timedelta
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch
from streamlit.testing.v1 import AppTest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from services.cache import TTLCache
from services.firebase_client import FirebaseClient
from services.mock_backend import MockBackend
from ui.periodo import BRASILIA, Faixa, atalho, atalho_permitido, faixa_de_datas, limites
from test_gallery import fake_client, thumbnail

ROOT = Path(__file__).resolve().parents[2]
AGORA = datetime(2026, 11, 23, 12, 0, tzinfo=BRASILIA)


def ms(momento):
    return int(momento.timestamp()*1000)


class FaixaTests(unittest.TestCase):
    def test_dispositivo_ativo_vai_ate_hoje(self):
        faixa = faixa_de_datas((ms(datetime(2026, 11, 11, 23, 46, tzinfo=BRASILIA)), ms(AGORA - timedelta(minutes=2))), AGORA)
        self.assertEqual((faixa.minima, faixa.maxima), (date(2026, 11, 11), date(2026, 11, 23)))

    def test_dispositivo_parado_vai_ate_a_ultima_captura(self):
        ultima = datetime(2026, 11, 21, 17, 48, tzinfo=BRASILIA)   # Pi desligada em 21/11 17:50
        faixa = faixa_de_datas((ms(datetime(2026, 11, 11, 23, 46, tzinfo=BRASILIA)), ms(ultima)), AGORA)
        self.assertEqual((faixa.minima, faixa.maxima, faixa.ultima_ms), (date(2026, 11, 11), date(2026, 11, 21), ms(ultima)))
        self.assertFalse(atalho_permitido('Hoje', faixa, AGORA))
        self.assertFalse(atalho_permitido('Última hora', faixa, AGORA))
        self.assertFalse(atalho_permitido('Ontem', faixa, AGORA))          # 22/11 não tem capturas
        self.assertTrue(atalho_permitido('Último dia com capturas', faixa, AGORA))
        self.assertEqual(atalho('Último dia com capturas', AGORA, faixa),
                         (date(2026, 11, 21), time(0, 0), date(2026, 11, 21), time(23, 59), False))

    def test_limites_invalidos_ou_cliente_sem_consulta(self):
        for valor in (None, (), (1,), ('a', 'b'), (True, False), Mock()):
            self.assertIsNone(faixa_de_datas(valor, AGORA), valor)
        self.assertIsNone(limites(object()))                    # API local: calendário como antes
        falha = Mock()
        falha.capture_bounds.side_effect = ConnectionError('rede')
        self.assertIsNone(limites(falha))                       # falha na consulta: calendário como antes
        self.assertTrue(atalho_permitido('Hoje', None))


class Ref:
    """galeria_tempos/{d} ordenado pelo valor, com limit_to_first/limit_to_last (conta as consultas)."""
    def __init__(self, data, calls):
        self.data, self.calls, self.n, self.ultimo = data, calls, None, False

    def order_by_value(self):
        return self

    def limit_to_first(self, n):
        self.n = n
        return self

    def limit_to_last(self, n):
        self.n, self.ultimo = n, True
        return self

    def get(self):
        itens = sorted(self.data.items(), key=lambda kv: kv[1])
        itens = itens[-self.n:] if self.ultimo else itens[:self.n]
        self.calls.append((self.ultimo, self.n, len(itens)))
        return dict(itens)


class ConsultaLimitesTests(unittest.TestCase):
    def client(self, data):
        calls = []
        client = FirebaseClient.__new__(FirebaseClient)
        client.device, client.token, client.backend = 'pi-campo-01', 't', Mock()
        client.backend.settings.project_id = 'p'
        client.backend.db.reference.side_effect = lambda path, app=None: Ref(data, calls)
        return client, calls

    def test_um_item_de_cada_ponta_e_cache(self):
        with patch('services.cache.LIMITES', TTLCache(ttl_s=300)):
            client, calls = self.client({f'c{i}': 1_000 + i for i in range(500)})
            self.assertEqual(client.capture_bounds(), (1_000, 1_499))
            self.assertEqual(calls, [(False, 1, 1), (True, 1, 1)])   # só 1 item por consulta, nunca o histórico
            self.assertEqual(client.capture_bounds(), (1_000, 1_499))
            self.assertEqual(len(calls), 2)                          # cache de 5 min
            vazio, _ = self.client({})
            vazio.device = 'outro'
            self.assertIsNone(vazio.capture_bounds())

    def test_ttl(self):
        relogio = Mock(return_value=0)
        cache = TTLCache(ttl_s=300, clock=relogio)
        cache.put('k', (1, 2))
        relogio.return_value = 299
        self.assertEqual(cache.get('k'), (1, 2))
        relogio.return_value = 300
        self.assertIsNone(cache.get('k'))


class TelasTests(unittest.TestCase):
    """O mesmo componente na Galeria e no "Personalizado" de Dashboard e Logs."""
    def open(self, ultima, pagina='Galeria', primeira=None):
        self.now = datetime.combine(datetime.now(BRASILIA).date(), time(12, 0), BRASILIA)
        primeira = primeira or self.now - timedelta(days=10)
        relogio = patch('ui.periodo.agora', side_effect=lambda: self.now)
        relogio.start()
        self.addCleanup(relogio.stop)
        data = {f'img{i:02d}': dict(timestamp_ms=ms(ultima) - i*120_000, thumbnail_base64=thumbnail(), water_fraction=.25)
                for i in range(3)}
        real, _ = fake_client(data)
        client = Mock(endpoint='firebase://unit', device='pi-campo-01', GALLERY_PAGE=24, originals_available=False)
        client.capture_bounds.return_value = (ms(primeira), ms(ultima))
        client.gallery_count.side_effect = real.gallery_count
        client.gallery_page.side_effect = lambda s, e, b=None: real.gallery_page(s, e, b)
        client.original_path.side_effect = real.original_path
        client.analyses.return_value = []
        client.readings.return_value = dict(readings=[])
        client.alerts.return_value = []
        client.events.return_value = []
        client.heartbeat.return_value = dict(heartbeat=None, active=False)
        client.summary.return_value = None
        self.client = client
        env = {'MONITORAMENTO_AUTH': 'firebase', 'MONITORAMENTO_FONTE': 'firebase'}
        for item in (patch.dict(os.environ, env), patch('services.firebase_backend.FirebaseBackend', return_value=MockBackend(generate_data=False)),
                     patch('services.firebase_client.FirebaseClient', return_value=client)):
            item.start()
            self.addCleanup(item.stop)
        app = AppTest.from_file(str(ROOT/'app.py'), default_timeout=30).run()
        app.text_input[0].set_value('adm@demo.com')
        app.text_input[1].set_value('Adm@12345')
        app.button[0].click().run()
        app.sidebar.radio[0].set_value(pagina).run()
        if pagina != 'Galeria':
            app.selectbox(key='periodo_'+pagina).set_value('Personalizado').run()
        self.assertFalse(app.exception)
        return app

    def limites_do_calendario(self, app, chave):
        return [(app.date_input(key=chave+s).proto.min, app.date_input(key=chave+s).proto.max) for s in ('_di', '_df')]

    def test_galeria_ativa_calendario_da_primeira_captura_ate_hoje(self):
        app = self.open(ultima=datetime.combine(datetime.now(BRASILIA).date(), time(11, 57), BRASILIA))
        hoje, primeira = self.now.date(), (self.now - timedelta(days=10)).date()
        esperado = (primeira.isoformat(), hoje.isoformat())
        self.assertEqual(self.limites_do_calendario(app, 'galeria_periodo'), [esperado, esperado])
        self.assertTrue(any(c.value.startswith('Datas com capturas: ') for c in app.caption))
        self.assertFalse(next(b for b in app.button if b.label == 'Hoje').disabled)
        self.client.capture_bounds.assert_called()

    def test_galeria_com_dispositivo_parado(self):
        hoje = datetime.now(BRASILIA).date()
        ultima = datetime.combine(hoje - timedelta(days=2), time(17, 48), BRASILIA)
        app = self.open(ultima=ultima)
        dia = (hoje - timedelta(days=2))
        self.assertEqual(self.limites_do_calendario(app, 'galeria_periodo')[0][1], dia.isoformat())
        botoes = {b.label: b.disabled for b in app.button if b.key and b.key.startswith('galeria_periodo_atalho_')}
        self.assertEqual(botoes, {'Último dia com capturas': False, 'Última hora': True, 'Hoje': True, 'Ontem': True})
        # Padrão: o último dia com capturas, inteiro (em vez de "Hoje", que estaria vazio).
        inicio = ms(datetime.combine(dia, time(0, 0), BRASILIA))
        self.assertEqual(self.client.gallery_count.call_args.args, (inicio, ms(datetime.combine(dia, time(23, 59), BRASILIA)) + 59_999))
        self.assertEqual({m.label: m.value for m in app.metric}['Imagens no período'], '3')

    def test_hora_hhmm_vira_hh_mm_ao_aplicar(self):
        hoje = datetime.now(BRASILIA).date()
        app = self.open(ultima=datetime.combine(hoje, time(11, 57), BRASILIA))
        app.text_input(key='galeria_periodo_hi').set_value('1000')
        app.text_input(key='galeria_periodo_hf').set_value('1130')
        next(b for b in app.button if b.label == 'Aplicar').click().run()
        self.assertFalse(app.exception)
        self.assertEqual((app.text_input(key='galeria_periodo_hi').value, app.text_input(key='galeria_periodo_hf').value),
                         ('10:00', '11:30'))
        dez = ms(datetime.combine(hoje, time(10, 0), BRASILIA))
        self.assertEqual(self.client.gallery_count.call_args.args, (dez, dez + 90*60_000 + 59_999))

    def test_logs_vai_ate_hoje_mesmo_com_dispositivo_parado(self):
        # Pedido de 23/11: acessos e eventos não dependem de captura; na banca, os logins do dia antes de a Pi conectar.
        hoje = datetime.now(BRASILIA).date()
        ultima = datetime.combine(hoje - timedelta(days=2), time(17, 48), BRASILIA)
        primeira = (self.now_ref() - timedelta(days=10)).date().isoformat()
        app = self.open(ultima=ultima, pagina='Logs')
        chave = 'periodo_personalizado_Logs'
        self.assertEqual(self.limites_do_calendario(app, chave), [(primeira, hoje.isoformat())] * 2)
        botoes = {b.label: b.disabled for b in app.button if b.key and b.key.startswith(chave + '_atalho_')}
        self.assertEqual(botoes, {'Última hora': False, 'Hoje': False, 'Ontem': False})   # sem "Último dia com capturas"
        hoje_0h = ms(datetime.combine(hoje, time(0, 0), BRASILIA))
        self.assertEqual(self.client.events.call_args.args[0], hoje_0h)   # padrão: hoje 00:00 até agora
        self.assertTrue(any('até hoje: acessos e eventos não dependem de captura' in c.value for c in app.caption))
        next(b for b in app.button if b.label == 'Última hora').click().run()
        self.assertFalse(app.exception)
        self.assertEqual(self.client.events.call_args.args[0], ms(self.now) - 3600_000)
        # O Dashboard, no mesmo cenário, continua até o último dia com capturas.
        app = self.open(ultima=ultima, pagina='Dashboard')
        self.assertEqual(self.limites_do_calendario(app, 'periodo_personalizado_Dashboard')[0][1],
                         (hoje - timedelta(days=2)).isoformat())

    def now_ref(self):
        return datetime.combine(datetime.now(BRASILIA).date(), time(12, 0), BRASILIA)

    def test_logs_e_dashboard_usam_a_mesma_regra(self):
        hoje = datetime.now(BRASILIA).date()
        for pagina in ('Logs', 'Dashboard'):
            with self.subTest(pagina):
                app = self.open(ultima=datetime.combine(hoje, time(11, 57), BRASILIA), pagina=pagina)
                chave = 'periodo_personalizado_' + pagina
                primeira = (self.now - timedelta(days=10)).date().isoformat()
                self.assertEqual(self.limites_do_calendario(app, chave)[0], (primeira, hoje.isoformat()))
                app.text_input(key=chave+'_hi').set_value('930')
                next(b for b in app.button if b.label == 'Aplicar').click().run()
                self.assertTrue(any('Digite a hora completa' in e.value for e in app.error))
                app.text_input(key=chave+'_hi').set_value('0930')
                next(b for b in app.button if b.label == 'Aplicar').click().run()
                self.assertFalse(app.exception)
                self.assertEqual(app.text_input(key=chave+'_hi').value, '09:30')


if __name__ == '__main__':
    unittest.main()
