import time
import os
from pathlib import Path
import unittest
from unittest.mock import Mock, patch
from types import SimpleNamespace
from services.firebase_backend import FirebaseBackend
from firebase_admin import auth
from streamlit.testing.v1 import AppTest


class FirebaseAuthTests(unittest.TestCase):
    def backend(self, admin=False):
        backend = FirebaseBackend.__new__(FirebaseBackend)
        backend.app='app'
        backend.auth = Mock()
        for name in ('InvalidIdTokenError','ExpiredIdTokenError','RevokedIdTokenError','UserDisabledError'):
            setattr(backend.auth,name,getattr(auth,name))
        backend.auth.verify_id_token.return_value = dict(uid='user',email='user@example.com',admin=admin)
        backend.db=Mock()
        backend.sessions={'session':dict(id_token='id-token',refresh_token='refresh',expires=time.time()+3600)}
        return backend

    def test_verified_claims_and_visitor_restriction(self):
        backend=self.backend()
        self.assertEqual(backend.current_user('session')['role'],'Visitante')
        backend.auth.verify_id_token.assert_called_with('id-token', app='app', check_revoked=True)
        with self.assertRaises(PermissionError):
            backend.add_user('session','Name','new@example.com','password123','ADM')
        backend.auth.create_user.assert_not_called()

    def test_refresh_and_logout_discard_tokens(self):
        backend=self.backend(admin=True)
        backend.sessions['session']['expires']=0
        backend._rest=Mock(return_value=dict(id_token='new-token',refresh_token='new-refresh',expires_in='3600'))
        self.assertEqual(backend.current_user('session')['role'],'ADM')
        backend.auth.verify_id_token.assert_called_with('new-token',app='app',check_revoked=True)
        backend.logout('session')
        self.assertEqual(backend.sessions,{})

    def test_invalid_and_revoked_sessions_are_denied(self):
        backend=self.backend()
        backend._rest=Mock(side_effect=PermissionError('wrong password'))
        self.assertIsNone(backend.authenticate('user@example.com','wrong'))
        backend.auth.verify_id_token.side_effect=auth.RevokedIdTokenError('revoked')
        with self.assertRaises(PermissionError):
            backend.current_user('session')
        self.assertNotIn('session',backend.sessions)

    def test_network_error_does_not_grant_access(self):
        backend=self.backend()
        backend._rest=Mock(side_effect=ConnectionError('offline'))
        with self.assertRaises(ConnectionError):
            backend.authenticate('user@example.com','password')
        self.assertEqual(set(backend.sessions),{'session'})

    def test_firebase_login_routes_to_cloud_and_keeps_visitor_permissions(self):
        backend=self.backend()
        backend.sessions={}
        backend._rest=Mock(return_value=dict(idToken='firebase-id',refreshToken='refresh',expiresIn='3600'))
        client=Mock()
        client.endpoint='firebase://iarah-c569a'
        client.device='pi-001'
        client.heartbeat.return_value=dict(heartbeat=None,active=False)
        client.readings.return_value=dict(readings=[],truncated=False)
        client.analyses.return_value=[]
        root=Path(__file__).resolve().parents[2]
        with patch.dict(os.environ, {'MONITORAMENTO_AUTH':'firebase','MONITORAMENTO_FONTE':'firebase'}), patch('services.firebase_backend.FirebaseBackend',return_value=backend), patch('services.firebase_client.FirebaseClient',return_value=client), patch('services.mock_backend.MockBackend') as local:
            app=AppTest.from_file(str(root/'app.py'),default_timeout=30).run()
            app.text_input[0].set_value('user@example.com')
            app.text_input[1].set_value('password123')
            app.button[0].click().run()
            self.assertFalse(app.exception)
            self.assertEqual(len(app.sidebar.selectbox),0)
            self.assertEqual(app.session_state['data_source'],'Firebase')
            self.assertEqual(len(app.sidebar.radio[0].options),5)
            client.summary.assert_called()  # Home do Firebase lê só o resumo leve
            client.analyses.assert_not_called()
            local.assert_not_called()

    def test_unavailable_firebase_login_never_falls_back_to_local(self):
        backend=self.backend()
        backend._rest=Mock(side_effect=ConnectionError('offline'))
        root=Path(__file__).resolve().parents[2]
        with patch.dict(os.environ, {'MONITORAMENTO_AUTH':'firebase'}), patch('services.firebase_backend.FirebaseBackend',return_value=backend), patch('services.mock_backend.MockBackend') as local:
            app=AppTest.from_file(str(root/'app.py'),default_timeout=30).run()
            app.text_input[0].set_value('user@example.com')
            app.text_input[1].set_value('password123')
            app.button[0].click().run()
            self.assertFalse(app.exception)
            self.assertFalse(app.sidebar.radio)
            self.assertTrue(app.error)
            local.assert_not_called()
