from pathlib import Path
import unittest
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

    def test_login_and_all_pages(self):
        app=self.new()
        self.assertFalse(app.sidebar.radio)
        login(app,password="wrong")
        self.assertEqual(app.error[0].value,"Acesso não permitido")
        login(app)
        self.assertEqual(len(app.sidebar.radio[0].options),7)
        for page in app.sidebar.radio[0].options:
            app.sidebar.radio[0].set_value(page).run()
            self.assertFalse(app.exception,page)
        button(app,"Sair").click().run()
        self.assertFalse(app.sidebar.radio)
        self.assertFalse(app.session_state["authenticated"])

    def test_visitor(self):
        app=login(self.new(),"visitante@demo.com","Visita@12345")
        self.assertEqual(len(app.sidebar.radio[0].options),4)
        for page in app.sidebar.radio[0].options:
            app.sidebar.radio[0].set_value(page).run()
            self.assertFalse(app.exception)

    def test_settings_dashboard_and_users(self):
        app=login(self.new())
        app.sidebar.radio[0].set_value("Configuração").run()
        app.number_input[0].set_value(250.0)
        app.number_input[1].set_value(310.0)
        button(app,"Salvar configuração").click().run()
        self.assertTrue(app.success)
        app.sidebar.radio[0].set_value("Dashboard").run()
        self.assertEqual(app.metric[2].value,"310.0 cm")
        app.selectbox[0].set_value("Últimos 7 dias").run()
        self.assertFalse(app.exception)
        self.assertTrue(app.get("vega_lite_chart"))
        self.assertTrue(app.get("download_button"))
        button(app,"Atualizar dados").click().run()
        self.assertTrue(app.success)
        app.sidebar.radio[0].set_value("Recursos").run()
        app.text_input[0].set_value("Novo")
        app.text_input[1].set_value("novo@example.com")
        app.text_input[2].set_value("Senha1234")
        button(app,"Adicionar usuário").click().run()
        self.assertTrue(app.success)
        b,t=app.session_state["backend"],app.session_state["token"]
        uid=next(u["uid"] for u in b.list_users(t) if u["email"]=="novo@example.com")
        app.selectbox[1].set_value(uid)
        button(app,"Remover usuário").click().run()
        self.assertTrue(app.error)
        app.checkbox[0].check()
        button(app,"Remover usuário").click().run()
        self.assertTrue(app.success)
        self.assertNotIn(uid,[u["uid"] for u in b.list_users(t)])
        self.assertFalse(app.exception)
