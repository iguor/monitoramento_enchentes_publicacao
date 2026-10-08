import unittest
from datetime import timedelta
from unittest.mock import patch
from pandas.testing import assert_frame_equal
from services.mock_backend import MockBackend
from ui.components import csv_bytes

class BackendTests(unittest.TestCase):
    def setUp(self):
        self.b=MockBackend()
        self.a=self.b.authenticate("adm@demo.com","Adm@12345")["token"]
        self.v=self.b.authenticate("visitante@demo.com","Visita@12345")["token"]

    def test_auth_permissions_logout(self):
        self.assertIsNone(self.b.authenticate("adm@demo.com","wrong"))
        self.assertIsNone(self.b.authenticate("unknown@test.com","12345678"))
        for fn in [lambda:self.b.save_settings(self.v,100,300),lambda:self.b.list_users(self.v),lambda:self.b.add_user(self.v,"A","a@test.com","12345678","ADM"),lambda:self.b.delete_user(self.v,"x")]:
            with self.assertRaises(PermissionError):fn()
        self.b.logout(self.a)
        with self.assertRaises(PermissionError):self.b.measurements(self.a)

    def test_accounts_and_validation(self):
        uid=self.b.add_user(self.a,"Teste","teste@example.com","Senha1234","Visitante")
        t=self.b.authenticate("teste@example.com","Senha1234")["token"]
        with self.assertRaises(ValueError):self.b.add_user(self.a,"Teste","teste@example.com","Senha1234","Visitante")
        with self.assertRaises(ValueError):self.b.add_user(self.a,"Teste","invalid","short","ADM")
        with self.assertRaises(ValueError):self.b.delete_user(self.a,self.b.current_user(self.a)["uid"])
        self.b.delete_user(self.a,uid)
        with self.assertRaises(PermissionError):self.b.current_user(t)
        self.assertIsNone(self.b.authenticate("teste@example.com","Senha1234"))

    def test_settings_refresh_filter_export(self):
        before=self.b.logs(self.a,"alertas")
        self.b.save_settings(self.a,250,310)
        self.assertEqual(self.b.settings(self.v)["critical_level_cm"],310)
        assert_frame_equal(before,self.b.logs(self.a,"alertas"))
        for bad in [0,-1,float("nan"),float("inf")]:
            with self.assertRaises(ValueError):self.b.save_settings(self.a,bad,310)
        self.assertGreater(len(self.b.measurements(self.v,168)),len(self.b.measurements(self.v,6)))
        old=self.b.recent_images(self.a)[0]["timestamp"]
        with patch("services.mock_backend.utcnow",return_value=old.to_pydatetime()+timedelta(minutes=4)):
            self.assertEqual(self.b.refresh(self.v),2)
            self.assertGreater(self.b.recent_images(self.a)[0]["timestamp"],old)
            frame=self.b.measurements(self.v,24)
            self.assertIn("nivel_cm",csv_bytes(frame).decode("utf-8-sig"))
            self.assertEqual(len(csv_bytes(frame).decode("utf-8-sig").splitlines()),len(frame)+1)
