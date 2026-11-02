from pathlib import Path
import unittest
from unittest.mock import patch
from streamlit.testing.v1 import AppTest
APP=Path(__file__).resolve().parents[1]/"app.py"

def button(app,label):return next(b for b in app.button if b.label==label)
def login(app,email="adm@demo.com",password="Adm@12345"):
    app.text_input[0].set_value(email)
    app.text_input[1].set_value(password)
    button(app,"Login").click().run()
    return app

class AppTests(unittest.TestCase):
    def new(self):return AppTest.from_file(str(APP),default_timeout=30).run()

    def test_login_timeout_is_visible_and_logout_restores_layout(self):
        app = self.new()
        def login_style():
            return any('stSidebarCollapsedControl' in item.proto.body for item in app.get('html'))
        self.assertTrue(login_style())
        with patch('services.login_attempt.authenticate', side_effect=TimeoutError('Prazo de login excedido')):
            login(app)
        self.assertEqual(app.error[0].value, 'Prazo de login excedido')
        self.assertFalse(app.session_state['authenticated'])
        login(app)
        self.assertFalse(login_style())
        button(app, 'Sair').click().run()
        self.assertTrue(login_style())
        self.assertFalse(app.sidebar.radio)

    def test_login_and_all_pages(self):
        app=self.new()
        self.assertFalse(app.sidebar.radio)
        login(app,password="wrong")
        self.assertEqual(app.error[0].value,"Acesso não permitido")
        login(app)
        self.assertEqual(len(app.sidebar.radio[0].options),8)
        for page in app.sidebar.radio[0].options:
            app.sidebar.radio[0].set_value(page).run()
            self.assertFalse(app.exception,page)
        button(app,"Sair").click().run()
        self.assertFalse(app.sidebar.radio)
        self.assertFalse(app.session_state["authenticated"])

    def test_visitor(self):
        app=login(self.new(),"visitante@demo.com","Visita@12345")
        self.assertEqual(len(app.sidebar.radio[0].options),5)
        for page in app.sidebar.radio[0].options:
            app.sidebar.radio[0].set_value(page).run()
            self.assertFalse(app.exception)

    def test_settings_dashboard_and_users(self):
        app=login(self.new())
        app.sidebar.radio[0].set_value("Configuração").run()
        next(n for n in app.number_input if n.label.startswith('Pixels por centímetro')).set_value(2.0)
        button(app,"Salvar calibração").click().run()
        self.assertTrue(app.success)
        self.assertEqual(app.session_state['local_ia_calibration']['pixels_per_cm'], 2.0)
        app.sidebar.radio[0].set_value("Dashboard").run()
        self.assertFalse(app.exception)
        self.assertTrue(app.get("vega_lite_chart"))
        self.assertTrue(app.get("download_button"))
        app.sidebar.radio[0].set_value("Recursos").run()
        app.text_input[0].set_value("Novo")
        app.text_input[1].set_value("novo@example.com")
        app.text_input[2].set_value("Senha1234")
        button(app,"Adicionar usuário").click().run()
        self.assertTrue(app.success)
        b,t=app.session_state["backend"],app.session_state["token"]
        uid=next(u["uid"] for u in b.list_users(t) if u["email"]=="novo@example.com")
        next(w for w in app.selectbox if w.label=='Usuário a remover').set_value(uid)
        button(app,"Remover usuário").click().run()
        self.assertTrue(app.error)
        app.checkbox[0].check()
        button(app,"Remover usuário").click().run()
        self.assertTrue(app.success)
        self.assertNotIn(uid,[u["uid"] for u in b.list_users(t)])
        self.assertFalse(app.exception)
