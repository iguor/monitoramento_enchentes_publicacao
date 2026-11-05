import os
from pathlib import Path
import unittest
from unittest.mock import Mock,patch
from streamlit.testing.v1 import AppTest
from services.prototype_backend import PrototypeBackend,CloudReader
from services.firebase_client import FirebaseClient
from test_cloud_analyses import sample
import base64

ROOT=Path(__file__).resolve().parents[2]


class PrototypePortTests(unittest.TestCase):
    def test_generic_login_is_admin_and_logout_revokes_access(self):
        backend=PrototypeBackend()
        self.assertIsNone(backend.authenticate('prototipo@iarah.local','wrong'))
        session=backend.authenticate('prototipo@iarah.local','Iarah@2026')
        self.assertEqual(session['user']['role'],'ADM')
        self.assertEqual(backend._admin(session['token'])['auth_provider'],'prototype')
        gateway=CloudReader.__new__(CloudReader);gateway.backend=backend
        self.assertEqual(gateway._admin(session['token'])['role'],'ADM')
        backend.logout(session['token'])
        with self.assertRaises(PermissionError):backend.current_user(session['token'])

    def test_cloud_home_without_pi_and_masks_for_all_classes(self):
        result=sample()
        record=dict(id=result['id'],timestamp=result['timestamp'],source_name='teste.png',processing_site='raspberry',
                    acquisition='images',water_fraction=.25,inference_ms=500,calibrated=False,model_sha256='a'*64,reason='Sem calibração')
        client=Mock(endpoint='firebase://unit',device='pi-001')
        client.heartbeat.return_value={'heartbeat':None,'active':False}
        client.readings.return_value={'readings':[]}
        client.analyses.return_value=[record]
        client.analysis_image.return_value=base64.b64decode(result['image_base64'])
        client.summary.return_value=dict(ultima=dict(record,timestamp_ms=1_762_000_000_000),previews={record['id']:1_762_000_000_000})
        with patch('services.prototype_backend.CloudReader'),patch('services.firebase_client.FirebaseClient',return_value=client),patch.dict(os.environ,{'MONITORAMENTO_AUTH':'prototype','MONITORAMENTO_FONTE':'firebase'}):
            app=AppTest.from_file(str(ROOT/'cloud_app.py'),default_timeout=30).run()
            self.assertFalse(app.sidebar.radio)
            app.text_input[0].set_value('prototipo@iarah.local');app.text_input[1].set_value('Iarah@2026')
            app.button[0].click().run()
            self.assertFalse(app.exception)
            self.assertEqual(len(app.sidebar.radio[0].options),8)
            # A Home atual mostra as máscaras por classe somente após ativar este seletor.
            app.toggle(key='home_layers').set_value(True).run()
            self.assertFalse(app.exception)
            self.assertTrue(any(title.value=='Máscara de cada camada detectada' for title in app.subheader))
            self.assertEqual({item.label for item in app.metric}&{'Fundo','Vegetação','Margem','Água'},{'Fundo','Vegetação','Margem','Água'})
            self.assertTrue(any(item.value=='Aguardando calibração' for item in app.metric))

    def test_remote_preview_requires_session_but_no_local_file(self):
        client=FirebaseClient.__new__(FirebaseClient)
        client.device='pi-001';client.token='session';client.backend=Mock()
        encoded=sample()['mask_base64']
        client.backend.db.reference.return_value.get.return_value=encoded  # previews/{device}/{id}/mask_base64
        self.assertEqual(client.analysis_image('sample','mask_base64'),base64.b64decode(encoded))
        client.backend.current_user.assert_called_with('session')
        client.backend.db.reference.assert_called_with('previews/pi-001/sample/mask_base64',app=client.backend.app)
        client.backend.current_user.side_effect=PermissionError('closed')
        with self.assertRaises(PermissionError):client.analysis_image('sample','mask_base64')

    def remote(self,role='ADM'):
        backend=Mock()
        user=dict(uid='firebase-user',email='igor2014.io@gmail.com',name='Igor',role=role)
        backend.authenticate.return_value=dict(token='real-session',user=user)
        backend.current_user.return_value=user
        backend._list_users.return_value=[user]
        return backend

    def test_firebase_email_login_uses_firebase_and_verified_profile(self):
        remote=self.remote('Visitante')
        with patch('services.firebase_backend.FirebaseBackend',return_value=remote):
            backend=PrototypeBackend()
            session=backend.authenticate('igor2014.io@gmail.com','test-password')
            remote.authenticate.assert_called_once_with('igor2014.io@gmail.com','test-password')
            self.assertEqual(backend.current_user(session['token'])['role'],'Visitante')
            with self.assertRaises(PermissionError):backend.list_users(session['token'])
            remote._list_users.assert_not_called()
            backend.logout(session['token'])
            remote.logout.assert_called_once_with('real-session')
            with self.assertRaises(PermissionError):backend.current_user(session['token'])

    def test_no_fallback_for_wrong_firebase_password_or_offline(self):
        remote=self.remote();remote.authenticate.return_value=None
        with patch('services.firebase_backend.FirebaseBackend',return_value=remote):
            backend=PrototypeBackend()
            self.assertIsNone(backend.authenticate('igor2014.io@gmail.com','wrong'))
            self.assertFalse(backend._remote_sessions)
            remote.authenticate.side_effect=ConnectionError('offline')
            with self.assertRaises(ConnectionError):backend.authenticate('igor2014.io@gmail.com','wrong')
            generic=backend.authenticate('prototipo@iarah.local','Iarah@2026')
            self.assertEqual(generic['user']['role'],'ADM')

    def test_generic_admin_uses_real_user_management_service(self):
        remote=self.remote()
        with patch('services.firebase_backend.FirebaseBackend',return_value=remote):
            backend=PrototypeBackend()
            session=backend.authenticate('prototipo@iarah.local','Iarah@2026')
            token=session['token']
            self.assertEqual(backend.list_users(token),remote._list_users.return_value)
            backend.add_user(token,'New','new@example.com','password123','Visitante')
            remote._add_user.assert_called_once_with(backend.current_user(token),'New','new@example.com','password123','Visitante')
            backend.delete_user(token,'visitor-id')
            remote._delete_user.assert_called_once_with(backend.current_user(token),'visitor-id')
            backend.logout(token)
            with self.assertRaises(PermissionError):backend.add_user(token,'New','new@example.com','password123','Visitante')

    def test_both_logins_have_admin_pages_on_raspberry_and_resources_are_firebase(self):
        remote=self.remote()
        client=Mock(endpoint='http://127.0.0.1:8000',device='pi-001')
        client.heartbeat.return_value={'heartbeat':None,'active':False}
        client.readings.return_value={'readings':[]}
        client.analyses.return_value=[]
        client.configuration.return_value=dict(device_id='pi-001',interval_seconds=120,critical_level_cm=270,hysteresis_cm=10,revision='v1')
        with patch('services.firebase_backend.FirebaseBackend',return_value=remote),patch('services.api_client.ApiClient',return_value=client),patch.dict(os.environ,{'MONITORAMENTO_AUTH':'prototype','MONITORAMENTO_FONTE':'api','MONITORAMENTO_API_URL':client.endpoint,'MONITORAMENTO_DEPLOYMENT':''}):
            app=AppTest.from_file(str(ROOT/'app.py'),default_timeout=30).run()
            for email,password in (('prototipo@iarah.local','Iarah@2026'),('igor2014.io@gmail.com','test-password')):
                app.text_input[0].set_value(email);app.text_input[1].set_value(password)
                app.button[0].click().run()
                self.assertFalse(app.exception)
                self.assertEqual(app.session_state['role'],'ADM')
                self.assertEqual(len(app.sidebar.radio[0].options),8)
                app.sidebar.radio[0].set_value('Configuração').run()
                self.assertFalse(app.exception)
                self.assertTrue(any(button.label=='Salvar no coletor' for button in app.button))
                app.sidebar.radio[0].set_value('Recursos').run()
                self.assertFalse(app.exception)
                self.assertEqual(app.dataframe[0].value.iloc[0]['E-mail'],'igor2014.io@gmail.com')
                next(button for button in app.button if button.label=='Sair').click().run()
                self.assertFalse(app.sidebar.radio)
