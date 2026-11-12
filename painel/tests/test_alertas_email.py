"""Painel: destinatários dos alertas por e-mail, botão de alerta de teste (só ADM), aba Alertas com o status
da notificação."""
from io import BytesIO
import json
import os
from pathlib import Path
import time
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError

from streamlit.testing.v1 import AppTest

ROOT = Path(__file__).resolve().parents[2]
import sys  # noqa: E402
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from services.firebase_client import FirebaseClient  # noqa: E402
from services.mock_backend import MockBackend  # noqa: E402

AGORA_MS = int(time.time()*1000)
API = 'https://iarah-api-360690149176.us-central1.run.app'


def cliente_firebase(no_config):
    client = FirebaseClient.__new__(FirebaseClient)
    backend = Mock()
    backend._admin.return_value = dict(email='adm@example.com', role='ADM')
    backend.id_token.return_value = 'id-token-do-adm'
    ref = Mock()

    def transacao(funcao):
        no_config['valor'] = funcao(no_config.get('valor'))
        return no_config['valor']
    ref.transaction.side_effect = transacao
    ref.get.side_effect = lambda: (no_config.get('valor') or {}).get('notificacao_email')
    backend.db.reference.return_value = ref
    client.backend, client.token, client.device, client.endpoint = backend, 't', 'pi-001', 'firebase://p'
    return client


class DestinatariosTests(unittest.TestCase):
    def test_salva_lista_validada_sem_mudar_a_revisao(self):
        no = {'valor': dict(device_id='pi-001', revision='rev-7', interval_seconds=120)}
        client = cliente_firebase(no)
        valor = client.save_notification_recipients('Defesa@Example.com\nigor@example.com, defesa@example.com')
        self.assertEqual(valor['destinatarios'], ['defesa@example.com', 'igor@example.com'])
        self.assertEqual(no['valor']['revision'], 'rev-7')            # a Pi não reaplica a configuração
        self.assertEqual(no['valor']['interval_seconds'], 120)
        self.assertEqual(client.notification_settings()['destinatarios'], ['defesa@example.com', 'igor@example.com'])

    def test_recusa_email_invalido_e_configuracao_ausente(self):
        client = cliente_firebase({'valor': dict(revision='r')})
        with self.assertRaises(ValueError):
            client.save_notification_recipients('nao-e-email')
        with self.assertRaises(ValueError):
            cliente_firebase({}).save_notification_recipients('a@example.com')


class AlertaTesteClienteTests(unittest.TestCase):
    def test_exige_url_do_cloud_run(self):
        client = cliente_firebase({})
        for url in ('', 'http://x.run.app', 'https://exemplo.com'):
            with patch.dict(os.environ, {'IARAH_API_URL': url}), self.assertRaises(ValueError):
                client.send_test_alert()

    def test_chama_a_api_com_o_token_do_adm(self):
        client = cliente_firebase({})
        resposta = BytesIO(json.dumps(dict(id='teste-1', notificacao_status='enviada', latencia_ms=2300, destinatarios=2)).encode())
        resposta.__enter__ = lambda s=resposta: s
        resposta.__exit__ = lambda *a: False
        with patch.dict(os.environ, {'IARAH_API_URL': API}), patch('urllib.request.urlopen', return_value=resposta) as abrir:
            self.assertEqual(client.send_test_alert()['notificacao_status'], 'enviada')
        pedido = abrir.call_args.args[0]
        self.assertEqual(pedido.full_url, API + '/v1/alertas/teste')
        self.assertEqual(pedido.get_header('Authorization'), 'Bearer id-token-do-adm')
        self.assertEqual(json.loads(pedido.data), {'device_id': 'pi-001'})

    def test_erros_da_api_viram_mensagem(self):
        client = cliente_firebase({})
        for codigo, trecho in ((429, '1 minuto'), (403, 'ADM'), (503, 'não configurado')):
            erro = HTTPError(API, codigo, 'x', {}, BytesIO(b'{}'))
            with patch.dict(os.environ, {'IARAH_API_URL': API}), patch('urllib.request.urlopen', side_effect=erro):
                with self.assertRaises(ValueError) as ctx:
                    client.send_test_alert()
                self.assertIn(trecho, str(ctx.exception))


def app_firebase(teste, client, pagina, usuario=('adm@demo.com', 'Adm@12345')):
    """Os patches ficam ativos até o fim do teste: os cliques seguintes também redesenham com o cliente falso."""
    for alvo in (patch.dict(os.environ, {'MONITORAMENTO_AUTH': 'firebase', 'MONITORAMENTO_FONTE': 'firebase'}),
                 patch('services.firebase_backend.FirebaseBackend', return_value=MockBackend(generate_data=False)),
                 patch('services.firebase_client.FirebaseClient', return_value=client)):
        alvo.start()
        teste.addCleanup(alvo.stop)
    app = AppTest.from_file(str(ROOT/'app.py'), default_timeout=30).run()
    app.text_input[0].set_value(usuario[0])
    app.text_input[1].set_value(usuario[1])
    app.button[0].click().run()
    if pagina:
        app.sidebar.radio[0].set_value(pagina).run()
    return app


def cliente_mock(heartbeat=None):
    client = Mock(endpoint='firebase://unit', device='pi-001')
    client.heartbeat.return_value = {'heartbeat': heartbeat, 'active': heartbeat is not None,
                                     'received_at': '2026-11-11T02:00:00+00:00', 'limite_s': 150}
    client.summary.return_value = None
    client.configuration.return_value = dict(device_id='pi-001', interval_seconds=120, critical_level_cm=50.0,
                                             hysteresis_cm=5.0, revision='rev-1', calibration=None, source_mode='camera')
    client.notification_settings.return_value = dict(destinatarios=['defesa@example.com'], atualizado_em='')
    client.save_notification_recipients.return_value = dict(destinatarios=['a@example.com', 'b@example.com'])
    client.send_test_alert.return_value = dict(id='teste-1', notificacao_status='enviada', latencia_ms=2300, destinatarios=1)
    return client


class TelaConfiguracaoTests(unittest.TestCase):
    def test_destinatarios_e_alerta_de_teste(self):
        client = cliente_mock()
        app = app_firebase(self, client, 'Configuração')
        self.assertFalse(app.exception)
        self.assertIn('Alertas por e-mail', [e.label for e in app.expander])
        self.assertEqual(app.text_area[0].value, 'defesa@example.com')
        app.text_area[0].set_value('a@example.com\nb@example.com')
        next(b for b in app.button if b.label == 'Salvar destinatários').click().run()
        client.save_notification_recipients.assert_called_once_with('a@example.com\nb@example.com')
        self.assertTrue(any('2 destinatário(s) salvo(s)' in s.value for s in app.success))
        next(b for b in app.button if b.label == 'Enviar alerta de teste').click().run()
        self.assertFalse(app.exception)
        client.send_test_alert.assert_called_once()
        self.assertTrue(any('em 2.3 s' in s.value for s in app.success))

    def test_visitante_nao_ve_configuracao(self):
        client = cliente_mock()
        app = app_firebase(self, client, None, usuario=('visitante@demo.com', 'Visita@12345'))
        self.assertNotIn('Configuração', app.sidebar.radio[0].options)
        client.send_test_alert.assert_not_called()


class LogsAlertasTests(unittest.TestCase):
    def test_coluna_de_notificacao_tipo_e_latencia(self):
        client = cliente_mock()
        client.alerts.return_value = [
            dict(id='teste-1', teste=True, timestamp_ms=AGORA_MS-60_000, mensagem='Alerta de teste enviado pelo painel',
                 notificacao_status='enviada', notificacao_latencia_ms=2300),
            dict(id='m2', id_medicao='m2', timestamp_ms=AGORA_MS-3_600_000, nivel_cm=52.0, mensagem='Nível crítico atingido',
                 notificacao_status='pendente', notificacao_erro='OSError', normalizacao_status='enviada')]
        client.events.return_value = []
        app = app_firebase(self, client, 'Logs')
        self.assertFalse(app.exception)
        tabela = app.dataframe[0].value
        self.assertEqual(list(tabela['Tipo']), ['Teste', 'Nível'])
        self.assertEqual(list(tabela['Notificação']), ['enviada', 'reenvio pendente'])
        self.assertEqual(tabela['Latência do e-mail (s)'].iloc[0], 2.3)
        self.assertEqual(tabela['Erro do envio'].iloc[1], 'OSError')
        self.assertEqual(tabela['Aviso de normalização'].iloc[1], 'enviada')


if __name__ == '__main__':
    unittest.main()
