from pathlib import Path
import os
import unittest
from unittest.mock import patch
from streamlit.testing.v1 import AppTest
from services import test_results

ROOT = Path(__file__).resolve().parents[2]


class ReceivedResultsTests(unittest.TestCase):
    def test_files_and_default_pages_without_generated_levels(self):
        self.assertEqual(len(test_results.samples()), 5)
        for path in test_results.samples():
            self.assertEqual(len(test_results.parts(path)), 3)
            self.assertTrue(test_results.input_bytes(path).startswith(b'\x89PNG'))
        with patch.dict(os.environ, {'MONITORAMENTO_FONTE': '', 'MONITORAMENTO_API_URL': ''}):
            app = AppTest.from_file(str(ROOT/'app.py'), default_timeout=30).run()
            app.text_input[0].set_value('adm@demo.com')
            app.text_input[1].set_value('Adm@12345')
            app.button[0].click().run()
            self.assertFalse(app.exception)
            self.assertEqual(app.sidebar.selectbox[0].value, 'Testes IA recebidos')
            self.assertTrue(app.session_state['backend']._measurements.empty)
            self.assertTrue(any(m.value == '0.6987' for m in app.metric))
            app.sidebar.radio[0].set_value('Dashboard').run()
            self.assertFalse(app.exception)
            self.assertEqual(len(app.dataframe), 2)
            self.assertFalse(any('cm' in m.value for m in app.metric))
            app.sidebar.radio[0].set_value('Análise IA').run()
            self.assertFalse(app.exception)
            selector = next(s for s in app.selectbox if s.label == 'Imagem para processar')
            self.assertEqual(selector.value, 'predicao_1.png')
            self.assertEqual(len(selector.options), 6)
