import base64
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
from streamlit.testing.v1 import AppTest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from services import vision
from services.api_client import ApiClient
from ia.calibration import DEFAULT
sys.path.insert(0, str(ROOT/'backend'))
from server import create_server


class VisionTests(unittest.TestCase):
    def result(self):
        from PIL import Image
        from io import BytesIO
        buffer = BytesIO()
        Image.new('RGB', (256, 256), 'blue').save(buffer, format='PNG')
        image = base64.b64encode(buffer.getvalue()).decode()
        return dict(id='test', timestamp=datetime.now(timezone.utc).isoformat(),
                    image_base64=image, mask_base64=image, overlay_base64=image,
                    analysis=dict(valid=True, reason='', nivel_cm=50., inference_ms=10.,
                                  water_fraction=.5, waterline_px=128., surface_coverage=1., model_sha256='a'*64,
                                  calibration=dict(DEFAULT, enabled=True, pixels_per_cm=2, reference_y=228)))

    def test_register_and_display_through_real_api(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config = root/'config.json'
            config.write_text(json.dumps(dict(device_id='pi-001', interval_seconds=120, critical_level_cm=40,
                                             hysteresis_cm=10, scenario='normal', runtime_dir='runtime')))
            server = create_server(root/'received.sqlite3', 0, config)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                with patch.object(vision, 'ROOT', root), patch.dict(os.environ, {
                    'MONITORAMENTO_API_URL': f'http://127.0.0.1:{server.server_port}', 'MONITORAMENTO_FONTE': 'api',
                    'MONITORAMENTO_DEVICE_ID': 'pi-001', 'MONITORAMENTO_API_TOKEN_FILE': str(root/'control-token.txt')}):
                    app = AppTest.from_file(str(ROOT/'app.py'), default_timeout=30).run()
                    app.text_input[0].set_value('adm@demo.com')
                    app.text_input[1].set_value('Adm@12345')
                    app.button[0].click().run()
                    app.sidebar.radio[0].set_value('Análise IA').run()
                    app.session_state['ia_result'] = self.result()
                    app.run()
                    next(b for b in app.button if b.label == 'Registrar medição no histórico').click().run()
                    self.assertFalse(app.exception)
                    self.assertTrue(any('Medição registrada' in s.value for s in app.success))
                    app.sidebar.radio[0].set_value('Dashboard').run()
                    self.assertFalse(app.exception)
                    self.assertEqual(app.metric[0].value, '50.0 cm')
                    app.sidebar.radio[0].set_value('Home').run()
                    self.assertFalse(app.exception)
                    self.assertTrue(any(m.label == 'Tempo de inferência' for m in app.metric))
            finally:
                server.shutdown()
                thread.join()
                server.server_close()

    def test_offline_queue_persists_and_prevents_duplicate(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(vision, 'ROOT', Path(tmp)), patch.object(vision, 'synchronize', return_value=0):
            client = ApiClient('http://127.0.0.1:8010', 'test-device')
            settings = dict(critical_level_cm=40, hysteresis_cm=10)
            first = vision.queue_result(self.result(), client, settings)
            second = vision.queue_result(self.result(), client, settings)
            self.assertEqual(first['medicoes'], 1)
            self.assertEqual(second['medicoes'], 1)
            self.assertEqual(second['envios_pendentes'], 1)
            with self.assertRaises(ValueError):
                vision.flush(ApiClient('http://127.0.0.1:9999', 'test-device'))

    def test_analysis_ui_and_invalid_result(self):
        with patch.dict(os.environ, {'MONITORAMENTO_API_URL': ''}):
            app = AppTest.from_file(str(ROOT/'app.py'), default_timeout=30).run()
            app.text_input[0].set_value('adm@demo.com')
            app.text_input[1].set_value('Adm@12345')
            app.button[0].click().run()
            app.sidebar.radio[0].set_value('Análise IA').run()
            app.session_state['ia_result'] = self.result()
            app.run()
            self.assertFalse(app.exception)
            self.assertTrue(any(m.value == '50.0 cm' for m in app.metric))
            invalid = self.result()
            invalid['analysis'].update(valid=False, reason='Calibração ausente')
            app.session_state['ia_result'] = invalid
            app.run()
            self.assertFalse(app.exception)
            self.assertTrue(any('Calibração ausente' in w.value for w in app.warning))
            self.assertFalse(any(m.label == 'Nível estimado' for m in app.metric))

    def _ambiente_da_ia(self, ambiente):
        visto = {}
        def executar(cmd, **kw):
            visto.update(kw['env'])
            Path(cmd[cmd.index('--output')+1]).write_text('{}', encoding='utf-8')
            return vision.subprocess.CompletedProcess(cmd, 0, b'', b'')
        with patch.dict(os.environ, ambiente, clear=False):
            if 'IARAH_MODEL' not in ambiente:
                os.environ.pop('IARAH_MODEL', None)
            with patch('services.vision.subprocess.run', side_effect=executar):
                vision.analyze(b'imagem', dict(DEFAULT))
        return visto

    def test_analise_ia_usa_o_modelo_final_da_pi(self):
        modelo = Path(self._ambiente_da_ia({})['IARAH_MODEL'])
        self.assertEqual(modelo.name, 'unet_iarah_resnet_final.tflite')
        self.assertTrue(modelo.is_file())
        self.assertTrue(modelo.with_suffix('.json').is_file())

    def test_iarah_model_do_ambiente_prevalece(self):
        self.assertEqual(self._ambiente_da_ia({'IARAH_MODEL': 'outro.tflite'})['IARAH_MODEL'], 'outro.tflite')

    def test_quatro_camadas_e_zip_das_mascaras(self):
        import zipfile
        from io import BytesIO
        from PIL import Image
        import numpy as np
        from segmentation_media import COLORS
        from ui.vision import mascaras_zip
        mask = np.zeros((256, 256, 3), dtype=np.uint8)
        for index, color in enumerate(COLORS):
            mask[index*64:(index+1)*64] = color
        buffer = BytesIO()
        Image.fromarray(mask).save(buffer, format='PNG')
        result = self.result()
        result.update(mask_base64=base64.b64encode(buffer.getvalue()).decode(), source_name='captura 18-11.jpg')
        nome, conteudo = mascaras_zip(result)
        self.assertEqual(nome, 'captura_18-11_mascaras.zip')
        with zipfile.ZipFile(BytesIO(conteudo)) as pacote:
            self.assertEqual(sorted(pacote.namelist()), sorted(
                ['captura_18-11_mascara_todas_as_classes.png'] +
                [f'captura_18-11_mascara_{c}.png' for c in ('fundo', 'vegetacao', 'margem', 'agua')]))
            agua = np.asarray(Image.open(BytesIO(pacote.read('captura_18-11_mascara_agua.png'))).convert('RGB'))
            self.assertTrue((agua[192:] == COLORS[3]).all())
            self.assertTrue((agua[:192] == 0).all())
        with patch.dict(os.environ, {'MONITORAMENTO_API_URL': ''}):
            app = AppTest.from_file(str(ROOT/'app.py'), default_timeout=30).run()
            app.text_input[0].set_value('adm@demo.com')
            app.text_input[1].set_value('Adm@12345')
            app.button[0].click().run()
            app.sidebar.radio[0].set_value('Análise IA').run()
            self.assertFalse(any(s.label == 'Imagem para processar' for s in app.selectbox))
            app.session_state['ia_result'] = result
            app.run()
            self.assertFalse(app.exception)
            camadas = {m.label: m.value for m in app.metric if m.label in ('Fundo', 'Vegetação', 'Margem', 'Água')}
            self.assertEqual(camadas, {'Fundo': '25.0%', 'Vegetação': '25.0%', 'Margem': '25.0%', 'Água': '25.0%'})
            self.assertTrue(any(b.proto.label.startswith('Baixar máscaras') for b in app.get('download_button')))


class OrigemCalibracaoTests(unittest.TestCase):
    """Item 20: a tela diz de onde vêm os valores de calibração; o cálculo não muda."""
    def test_calibracao_confirmada_do_dispositivo(self):
        from ui.vision import origem_calibracao
        salva = dict(DEFAULT, enabled=True, pixels_per_cm=3.1, reference_y=200.0)
        valores, tipo, texto = origem_calibracao(dict(calibration=salva, revision='abcdef123456'), 'pi-campo-01')
        self.assertEqual((valores, tipo), (salva, 'confirmada'))
        self.assertIn('pi-campo-01', texto)
        self.assertIn('abcdef12', texto)

    def test_calibracao_salva_nao_confirmada(self):
        from ui.vision import origem_calibracao
        salva = dict(DEFAULT, enabled=False, roi=[100, 120, 180, 230])
        valores, tipo, texto = origem_calibracao(dict(calibration=salva, revision='r1'), 'pi-campo-01')
        self.assertEqual((valores, tipo), (salva, 'nao_confirmada'))
        self.assertIn('não confirmada', texto)

    def test_padrao_ou_ausente_sao_valores_de_teste(self):
        from ui.vision import origem_calibracao
        # Caso do pi-campo-01 hoje: calibração desligada com os valores padrão.
        for settings, device in ((dict(calibration=dict(DEFAULT), revision='r1'), 'pi-campo-01'),
                                 (dict(revision='r1'), 'pi-campo-01'),
                                 (dict(calibration=dict(DEFAULT, roi=[1, 2])), 'pi-campo-01'),   # inválida
                                 (dict(calibration=dict(DEFAULT, enabled=True, pixels_per_cm=9.0)), None)):
            valores, tipo, texto = origem_calibracao(settings, device)
            self.assertEqual((valores, tipo), (DEFAULT, 'teste'))
            self.assertIn('valores padrão de teste', texto)

    def test_tela_avisa_que_sao_valores_de_teste_e_nao_salva(self):
        with patch.dict(os.environ, {'MONITORAMENTO_API_URL': ''}):
            app = AppTest.from_file(str(ROOT/'app.py'), default_timeout=30).run()
            app.text_input[0].set_value('adm@demo.com')
            app.text_input[1].set_value('Adm@12345')
            app.button[0].click().run()
            app.sidebar.radio[0].set_value('Análise IA').run()
            self.assertFalse(app.exception)
            avisos = ' '.join(w.value for w in app.warning)
            self.assertIn('valores padrão de teste', avisos)
            self.assertIn('não mudam a Raspberry', avisos)
            self.assertTrue(any(e.label == 'Calibração usada nesta análise (teste)' for e in app.expander))

