from pathlib import Path
import unittest

from streamlit.testing.v1 import AppTest

APP = Path(__file__).resolve().parents[1] / "app.py"


def button(app, label):
    return next(b for b in app.button if b.label == label)


class AppTests(unittest.TestCase):
    def test_direct_home_and_all_pages(self):
        app = AppTest.from_file(str(APP), default_timeout=30).run()
        self.assertFalse(app.exception)
        self.assertEqual(app.sidebar.radio[0].value, "Home")
        self.assertEqual(len(app.sidebar.radio[0].options), 6)
        self.assertFalse(app.text_input)
        self.assertNotIn("Login", [b.label for b in app.button])
        self.assertNotIn("Sair", [b.label for b in app.button])
        token = app.session_state["local_token"]
        for page in app.sidebar.radio[0].options:
            app.sidebar.radio[0].set_value(page).run()
            self.assertFalse(app.exception, page)
        self.assertEqual(token, app.session_state["local_token"])

    def test_invalid_session_recovers(self):
        app = AppTest.from_file(str(APP), default_timeout=30).run()
        app.session_state["local_token"] = "expired"
        app.run()
        self.assertFalse(app.exception)
        self.assertNotEqual(app.session_state["local_token"], "expired")
        self.assertEqual(app.sidebar.radio[0].value, "Home")

    def test_read_only_pages_and_dashboard(self):
        app=AppTest.from_file(str(APP),default_timeout=30).run()
        app.sidebar.radio[0].set_value("Configuração").run()
        self.assertTrue(all(i.disabled for i in app.number_input))
        self.assertTrue(button(app,"Salvar configuração").disabled)
        app.sidebar.radio[0].set_value("Recursos").run()
        self.assertTrue(button(app,"Adicionar usuário").disabled)
        self.assertTrue(button(app,"Remover usuário").disabled)
        app.sidebar.radio[0].set_value("Dashboard").run()
        self.assertEqual(app.selectbox[0].value,"Últimas 24 horas")
        self.assertNotIn("Atualizar dados",[b.label for b in app.button])
        self.assertTrue(app.selectbox[0].disabled)
        self.assertTrue(button(app,"Exportar medições (CSV)").disabled)
        self.assertFalse(app.get("arrow_vega_lite_chart"))
        self.assertFalse(app.get("download_button"))
        self.assertFalse(app.exception)
