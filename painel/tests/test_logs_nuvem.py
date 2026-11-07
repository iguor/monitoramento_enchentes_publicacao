"""B1 do painel: Logs (Alertas, Acessos, Eventos) por período, exportações com latência, login
recusando contas de dispositivo e imagens a partir do original no bucket (imagem_url gs://)."""
import base64
from datetime import datetime, timezone
import os
from pathlib import Path
import time
import unittest
from unittest.mock import Mock, patch

import pandas as pd
from firebase_admin import auth
from streamlit.testing.v1 import AppTest

from services.firebase_backend import FirebaseBackend, PUSH_CHARS, push_prefix
from services.firebase_client import FirebaseClient
from services.mock_backend import MockBackend

ROOT = Path(__file__).resolve().parents[2]
AGORA_MS = int(time.time()*1000)


class PushKeyTests(unittest.TestCase):
    def test_prefix_ordena_como_o_horario(self):
        momentos = [0, 1, 63, 64, 1_700_000_000_000, 1_793_870_000_000, 1_793_870_000_001, 1_793_956_400_000]
        prefixos = [push_prefix(ms) for ms in momentos]
        self.assertEqual(prefixos, sorted(prefixos))
        self.assertTrue(all(len(p) == 8 for p in prefixos))
        # Decodifica de volta: base 64 com o alfabeto do Firebase, dígito mais significativo primeiro.
        valor = 0
        for char in push_prefix(1_793_870_000_000):
            valor = valor*64 + PUSH_CHARS.index(char)
        self.assertEqual(valor, 1_793_870_000_000)


def firebase_backend(claims=None):
    backend = FirebaseBackend.__new__(FirebaseBackend)
    backend.app = 'app'
    backend.auth = Mock()
    for name in ('InvalidIdTokenError', 'ExpiredIdTokenError', 'RevokedIdTokenError', 'UserDisabledError'):
        setattr(backend.auth, name, getattr(auth, name))
    backend.auth.verify_id_token.return_value = claims or dict(uid='u', email='u@example.com')
    backend.db = Mock()
    backend.sessions = {'s': dict(id_token='t', refresh_token='r', expires=time.time()+3600)}
    return backend


def registros(backend):
    return [c.args[0] for c in backend.db.reference.return_value.push.call_args_list]


class LoginDispositivoTests(unittest.TestCase):
    def setUp(self):
        from services.firebase_backend import LimiteRecusas
        patcher = patch.object(FirebaseBackend, 'recusas', LimiteRecusas())
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_conta_de_dispositivo_nao_entra_no_painel(self):
        backend = firebase_backend(dict(uid='pi', email='pi-001@iarah', dispositivo='pi-001'))
        with self.assertRaises(PermissionError):
            backend.current_user('s')
        self.assertNotIn('s', backend.sessions)
        backend._rest = Mock(return_value=dict(idToken='t', refreshToken='r', expiresIn='3600'))
        self.assertIsNone(backend.authenticate('pi-001@iarah.dispositivo', 'senha'))
        feitos = registros(backend)
        self.assertEqual([r['evento'] for r in feitos], ['Login recusado'])   # nunca "Login permitido"
        self.assertEqual(feitos[0]['motivo'], 'conta_dispositivo')
        self.assertEqual(feitos[0]['email'], 'pi***@iarah.dispositivo')

    def test_usuario_comum_continua_entrando(self):
        self.assertEqual(firebase_backend().current_user('s')['role'], 'Visitante')


class LoginRecusadoTests(unittest.TestCase):
    """Recusas em logs/acessos: motivo e e-mail truncado, nunca a senha; até 30 por hora."""
    SENHA = 'Senha-Secreta-123'

    def setUp(self):
        from services.firebase_backend import LimiteRecusas
        self.relogio = [1_000.0]
        patcher = patch.object(FirebaseBackend, 'recusas', LimiteRecusas(relogio=lambda: self.relogio[0]))
        patcher.start()
        self.addCleanup(patcher.stop)

    @staticmethod
    def recusa_rest(codigo):
        import io
        import json
        from urllib.error import HTTPError
        corpo = io.BytesIO(json.dumps(dict(error=dict(message=codigo))).encode())
        return HTTPError('https://identitytoolkit', 400, 'Bad Request', {}, corpo)

    def backend_rest(self):
        backend = firebase_backend()
        backend.settings = Mock(web_api_key='k')
        return backend

    def test_motivos_do_firebase_auth(self):
        backend = self.backend_rest()
        casos = [('INVALID_LOGIN_CREDENTIALS', 'credenciais_invalidas'), ('EMAIL_NOT_FOUND', 'credenciais_invalidas'),
                 ('USER_DISABLED', 'conta_desativada'),
                 ('TOO_MANY_ATTEMPTS_TRY_LATER : Access to this account has been temporarily disabled', 'muitas_tentativas')]
        for codigo, motivo in casos:
            with patch('services.firebase_backend.urlopen', side_effect=self.recusa_rest(codigo)):
                self.assertIsNone(backend.authenticate('igor@example.com', self.SENHA))
            self.assertEqual(registros(backend)[-1]['motivo'], motivo, codigo)
        self.assertEqual({r['email'] for r in registros(backend)}, {'ig***@example.com'})

    def test_conta_desativada_na_verificacao_do_token(self):
        backend = firebase_backend()
        backend.auth.verify_id_token.side_effect = auth.UserDisabledError('desativada')
        backend._rest = Mock(return_value=dict(idToken='t', refreshToken='r', expiresIn='3600'))
        self.assertIsNone(backend.authenticate('igor@example.com', self.SENHA))
        self.assertEqual(registros(backend)[-1]['motivo'], 'conta_desativada')

    def test_senha_nunca_aparece_em_registro_nem_em_log(self):
        import json
        import logging
        backend = self.backend_rest()
        with self.assertLogs(level='DEBUG') as saida, \
                patch('services.firebase_backend.urlopen', side_effect=self.recusa_rest('INVALID_PASSWORD')):
            logging.getLogger().debug('marcador')
            backend.authenticate('igor@example.com', self.SENHA)
        texto = json.dumps(registros(backend)) + '\n'.join(saida.output)
        self.assertNotIn(self.SENHA, texto)
        self.assertNotIn('igor@', texto)

    def test_email_truncado(self):
        from services.firebase_backend import mascarar_email
        self.assertEqual(mascarar_email('  Igor2014.IO@Gmail.com '), 'ig***@gmail.com')
        self.assertEqual(mascarar_email('a@b.c'), 'a***@b.c')
        for invalido in ('', 'sem-arroba', '@dominio.com', 'a@b@c', 'tem espaço@x.com', None):
            self.assertEqual(mascarar_email(invalido), '(inválido)', invalido)
        self.assertLessEqual(len(mascarar_email('ab@' + 'x'*200 + '.com')), 80)

    def test_limite_de_30_por_hora_com_um_aviso(self):
        backend = firebase_backend()
        backend._rest = Mock(side_effect=PermissionError('x'))
        for _ in range(40):
            backend.authenticate('igor@example.com', self.SENHA)
        eventos = [r['evento'] for r in registros(backend)]
        self.assertEqual(eventos.count('Login recusado'), 30)
        self.assertEqual(eventos[-1], 'Limite de registros de recusa atingido')
        self.assertEqual(len(eventos), 31)
        self.relogio[0] += 3600   # hora seguinte: volta a registrar
        backend.authenticate('igor@example.com', self.SENHA)
        self.assertEqual(registros(backend)[-1]['evento'], 'Login recusado')

    def test_falha_ao_gravar_nao_muda_o_resultado(self):
        backend = firebase_backend()
        backend._rest = Mock(side_effect=PermissionError('x'))
        backend.db.reference.return_value.push.side_effect = ConnectionError('rtdb fora')
        self.assertIsNone(backend.authenticate('igor@example.com', self.SENHA))
        backend._rest = Mock(return_value=dict(idToken='t', refreshToken='r', expiresIn='3600'))
        self.assertEqual(backend.authenticate('u@example.com', 'ok')['user']['role'], 'Visitante')

    def test_login_permitido_continua_igual(self):
        backend = firebase_backend()
        backend._rest = Mock(return_value=dict(idToken='t', refreshToken='r', expiresIn='3600'))
        self.assertIsNotNone(backend.authenticate('u@example.com', 'ok'))
        feitos = registros(backend)
        self.assertEqual(feitos, [dict(email='u@example.com', evento='Login permitido', timestamp=feitos[0]['timestamp'])])


class AcessosPorPeriodoTests(unittest.TestCase):
    def test_consulta_por_chave_limitada_ao_periodo(self):
        backend = firebase_backend()
        query = backend.db.reference.return_value.order_by_key.return_value
        query.start_at.return_value.end_at.return_value.limit_to_last.return_value.get.return_value = {
            'k1': dict(timestamp='2026-11-05T10:00:00+00:00', email='a@x', evento='Login permitido')}
        frame = backend.logs('s', 'acessos', 1_793_870_000_000, 1_793_880_000_000)
        query.start_at.assert_called_with(push_prefix(1_793_870_000_000))
        query.start_at.return_value.end_at.assert_called_with(push_prefix(1_793_880_000_000)+'z'*12)
        self.assertEqual(list(frame.email), ['a@x'])
        query.limit_to_last.assert_not_called()  # sem período: comportamento antigo (100 últimos)
        query.limit_to_last.return_value.get.return_value = {}
        backend.logs('s', 'acessos')
        query.limit_to_last.assert_called_with(100)


def firebase_client(data, bucket=None):
    """FirebaseClient sem rede: reference(path).get() lê de `data`; consultas devolvem `data[path]`."""
    client = FirebaseClient.__new__(FirebaseClient)
    backend = Mock()
    backend.settings.project_id = 'p'

    def reference(path, app=None):
        ref = Mock()
        ref.get.return_value = data.get(path)
        chain = ref.order_by_child.return_value.start_at.return_value.end_at.return_value.limit_to_last.return_value
        chain.get.return_value = data.get(path)
        return ref
    backend.db.reference.side_effect = reference
    client.backend, client.token, client.device, client.endpoint = backend, 't', 'pi-001', 'firebase://p'
    client.publisher = Mock(bucket=bucket)
    return client


class Bucket:
    name = 'iarah-c569a.firebasestorage.app'

    def __init__(self, objetos):
        self.objetos, self.lidos = objetos, []

    def blob(self, nome):
        self.lidos.append(nome)
        conteudo = self.objetos.get(nome)
        def baixar(timeout=None, retry=None):
            if conteudo is None:
                raise FileNotFoundError(nome)
            return conteudo
        return Mock(download_as_bytes=baixar)


ORIGINAL = 'originais/pi-001/2026-11-05/m1.jpg'
URL = f'gs://{Bucket.name}/{ORIGINAL}'
JPEG = b'\xff\xd8\xff' + b'1'*100


class ImagensDoBucketTests(unittest.TestCase):
    def test_alertas_e_eventos_por_periodo_do_mais_novo(self):
        client = firebase_client({'eventos/pi-001': {'e1': dict(timestamp_ms=1, tipo='camera_falha'), 'e2': dict(timestamp_ms=2, tipo='camera_recuperada')}})
        self.assertEqual([e['id'] for e in client.events(0, 10)], ['e2', 'e1'])
        self.assertEqual(client.alerts(0, 10), [])

    def test_original_so_sob_demanda_e_em_cache_por_id(self):
        from services.cache import ImageCache
        bucket = Bucket({ORIGINAL: JPEG})
        client = firebase_client({'medicoes/pi-001/m1/imagem_url': URL,
                                  'previews/pi-001/m1/image_base64': base64.b64encode(b'previa').decode()}, bucket)
        self.assertEqual(client.image('m1'), b'previa')   # atualização de 10 s: só a prévia
        self.assertEqual(bucket.lidos, [])
        with patch('services.cache.ORIGINAIS', ImageCache(max_entries=8, max_bytes=8_000_000)):
            self.assertEqual(client.original('m1'), JPEG)
            self.assertEqual(client.original('m1'), JPEG)  # segunda vez: cache, sem novo download
        self.assertEqual(bucket.lidos, [ORIGINAL])

    def test_mascara_vem_da_previa_e_sem_original_cai_na_previa(self):
        mascara = b'\x89PNG\r\n\x1a\nmask'
        client = firebase_client({'previews/pi-001/m1/mask_base64': base64.b64encode(mascara).decode(),
                                  'previews/pi-001/m1/image_base64': base64.b64encode(JPEG).decode()}, Bucket({}))
        self.assertEqual(client.mask('m1'), mascara)
        self.assertEqual(client.image('m1'), JPEG)  # medição sem imagem_url: prévia

    def test_so_le_objetos_deste_bucket_e_dispositivo(self):
        bucket = Bucket({ORIGINAL: JPEG})
        client = firebase_client({}, bucket)
        for url in (f'gs://outro-bucket/{ORIGINAL}', f'gs://{Bucket.name}/originais/pi-002/x.jpg',
                    f'gs://{Bucket.name}/originais/pi-001/../pi-002/x.jpg', 'https://exemplo/x.jpg', None):
            self.assertIsNone(client._original(url), url)
        self.assertEqual(bucket.lidos, [])
        grande = firebase_client({}, Bucket({ORIGINAL: b'\xff\xd8\xff' + b'0'*1_000_001}))
        with self.assertRaises(OSError):
            grande._original(URL)

    def test_analise_sem_previa_nao_baixa_o_original_sozinha(self):
        from services.cache import ImageCache
        bucket = Bucket({ORIGINAL: JPEG})
        client = firebase_client({'analises/pi-001/m1': dict(id='m1', images_location='rtdb_preview', imagem_url=URL),
                                  'analises/pi-001/m1/imagem_url': URL}, bucket)
        with patch('services.cache.IMAGES', Mock(get=Mock(return_value=None))),                 patch('analysis_store.result', side_effect=OSError('sem cópia local')):
            with self.assertRaises(OSError):
                client.analysis_image('m1', 'image_base64')
        self.assertEqual(bucket.lidos, [])
        with patch('services.cache.ORIGINAIS', ImageCache(max_entries=8, max_bytes=8_000_000)):
            self.assertEqual(client.original('m1'), JPEG)   # pelo botão: imagem_url da análise

    def test_botao_mostra_o_original_so_depois_do_clique(self):
        script = """
import streamlit as st
from unittest.mock import Mock
from ui.cloud_analyses import original_button
client = Mock(originals_available=True)
client.original.return_value = open(%r, 'rb').read()
st.session_state['chamadas'] = client.original
original_button(client, 'm1')
"""
        imagem = Path(os.environ.get('TEMP', '.'))/'iarah_teste_original.png'
        from PIL import Image
        Image.new('RGB', (4, 4)).save(imagem)
        app = AppTest.from_string(script % str(imagem)).run()
        self.assertEqual([b.label for b in app.button], ['Ver imagem original'])
        app.session_state['chamadas'].assert_not_called()
        app.button[0].click().run()
        self.assertIn('m1', app.session_state['originais_abertos'])
        self.assertEqual(app.session_state['chamadas'].call_count, 1)
        app.run()   # próxima atualização: sem botão, imagem continua (o cliente devolve do cache por id)
        self.assertEqual(len(app.button), 0)


class LimiteColetorTests(unittest.TestCase):
    """B4: heartbeat a cada 60 s no modo cloud_run; o painel considera o coletor conectado até 150 s."""
    def test_conectado_ate_150_s(self):
        from datetime import timedelta
        for idade, ativo in ((14, True), (100, True), (149, True), (160, False)):
            recebido = (datetime.now(timezone.utc) - timedelta(seconds=idade)).isoformat()
            client = firebase_client({'dispositivos/pi-001': dict(device_id='pi-001', received_at=recebido)})
            relatorio = client.heartbeat()
            self.assertEqual(relatorio['active'], ativo, idade)
            self.assertEqual(relatorio['limite_s'], 150)


class ExportacaoTests(unittest.TestCase):
    def test_dashboard_com_id_qualidade_chegada_e_latencia(self):
        from ui.cloud_analyses import export_frame
        frame = pd.DataFrame([dict(id='a1', timestamp=pd.Timestamp(1_793_870_000_000, unit='ms', tz='UTC'), timestamp_ms=1_793_870_000_000,
                                   source_name='C270', water_fraction=.07, inference_ms=6000.0, calibrated=False, reason='',
                                   model_sha256='a'*64, quality=dict(imagem_inadequada=True, motivo='escura'),
                                   recebido_em_ms=1_793_870_014_500),
                              dict(id='a0', timestamp=pd.Timestamp(1_793_869_880_000, unit='ms', tz='UTC'), timestamp_ms=1_793_869_880_000,
                                   source_name='C270', water_fraction=.07, inference_ms=6000.0, calibrated=False, reason='',
                                   model_sha256='a'*64, quality=None)])
        frame['Água (%)'] = frame.water_fraction*100
        out = export_frame(frame)
        self.assertEqual(list(out.columns[:2]), ['id', 'timestamp'])
        for coluna in ('imagem_inadequada', 'motivo_qualidade', 'recebido_em', 'latencia_s'):
            self.assertIn(coluna, out)
        primeira = out.iloc[0]
        self.assertEqual((primeira.imagem_inadequada, primeira.motivo_qualidade, primeira.latencia_s), (True, 'escura', 14.5))
        self.assertTrue(pd.isna(out.iloc[1].latencia_s))  # envio direto: sem hora de chegada


def app_logs(client):
    with patch.dict(os.environ, {'MONITORAMENTO_AUTH': 'firebase', 'MONITORAMENTO_FONTE': 'firebase'}), \
            patch('services.firebase_backend.FirebaseBackend', return_value=MockBackend(generate_data=False)), \
            patch('services.firebase_client.FirebaseClient', return_value=client):
        app = AppTest.from_file(str(ROOT/'app.py'), default_timeout=30).run()
        app.text_input[0].set_value('adm@demo.com')
        app.text_input[1].set_value('Adm@12345')
        app.button[0].click().run()
        app.sidebar.radio[0].set_value('Logs').run()
        return app


class PaginaLogsTests(unittest.TestCase):
    def cliente(self):
        client = Mock(endpoint='firebase://unit', device='pi-001')
        client.heartbeat.return_value = {'heartbeat': None, 'active': False}
        client.summary.return_value = None
        client.alerts.return_value = [dict(id='m2', id_medicao='m2', timestamp_ms=AGORA_MS-3_600_000, nivel_cm=52.0,
                                           mensagem='Nível crítico atingido', notificacao_status='nao_configurada')]
        client.events.return_value = [dict(id='e1', timestamp_ms=AGORA_MS-60_000, tipo='camera_falha', severidade='erro',
                                           mensagem='câmera não encontrada', origem='pi', detalhes=dict(falhas=3))]
        return client

    def test_tres_abas_sem_analises_e_com_csv(self):
        client = self.cliente()
        app = app_logs(client)
        self.assertFalse(app.exception)
        self.assertEqual([t.label for t in app.tabs], ['Alertas', 'Acessos ao painel', 'Eventos do sistema'])
        client.analyses.assert_not_called()   # a aba de análises saiu (repetia o Dashboard)
        client.readings.assert_not_called()
        client.alerts.assert_called_once()
        inicio, fim = client.alerts.call_args.args
        self.assertAlmostEqual(fim - inicio, 24*3600*1000, delta=1000)   # período padrão da tela: 24 h
        botoes = [b for b in app.get('download_button')]
        self.assertEqual(len(botoes), 3)   # alertas, acessos (o login acabou de ser registrado) e eventos
        self.assertEqual([b.proto.label for b in botoes],
                         ['Exportar alertas (CSV)', 'Exportar acessos (CSV)', 'Exportar eventos (CSV)'])
        self.assertIn('camera_falha', str(app.tabs[2].dataframe[0].value.to_dict()))

    def test_nome_do_csv_leva_o_periodo_em_brasilia(self):
        from ui.logs import _sufixo
        # 05/11/2026 09:13 UTC = 06:13 em Brasília.
        self.assertEqual(_sufixo(1_793_870_000_000, 1_793_870_000_000 + 3_600_000), '20261105-0613_20261105-0713')

    def test_redesenho_nao_consulta_de_novo_dentro_de_um_minuto(self):
        client = self.cliente()
        app = app_logs(client)
        app.run()
        app.run()
        self.assertEqual(client.alerts.call_count, 1)
        self.assertEqual(client.events.call_count, 1)

    def test_aba_com_falha_nao_derruba_as_outras(self):
        client = self.cliente()
        client.events.side_effect = ConnectionError('Index not defined')   # índice ainda não publicado
        app = app_logs(client)
        self.assertFalse(app.exception)
        self.assertFalse(app.error)
        self.assertTrue(any('Não foi possível consultar os eventos' in w.value for w in app.warning))
        self.assertEqual(len(app.get('download_button')), 2)   # alertas e acessos continuam

    def test_periodo_vazio(self):
        client = self.cliente()
        client.alerts.return_value = []
        client.events.return_value = []
        app = app_logs(client)
        mensagens = [i.value for i in app.info]
        self.assertTrue(any('Nenhum alerta neste período' in m for m in mensagens))
        self.assertTrue(any('Nenhum evento neste período' in m for m in mensagens))
