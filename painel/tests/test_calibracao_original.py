"""Item 3 (23/11/2026): calibração marcada na foto original e convertida para o plano 256 × 256."""
import ast
from dataclasses import replace
from datetime import datetime, time
from io import BytesIO
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch
from PIL import Image
from streamlit.testing.v1 import AppTest
from services.mock_backend import MockBackend

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from ia.calibration import DEFAULT, validate
from services import calibracao_original
from services.calibracao_original import MarcacaoOriginal, converter, de_calibracao, desenhar
from ui.periodo import BRASILIA

# Régua de 100 cm na vertical: 230 px na foto original de 1280 × 960 (2,3 px/cm = 23 px em 10 cm).
CAMPO = MarcacaoOriginal(largura=1280, altura=960, marca_a=(640, 800), marca_b=(640, 570), distancia_cm=100,
                         referencia_y=900, nivel_referencia_cm=50, roi=(321, 50, 959, 951), min_confidence=.6, enabled=True)


def jpeg(tamanho=(1280, 960)):
    buffer = BytesIO()
    Image.new('RGB', tamanho, (90, 110, 130)).save(buffer, format='JPEG', quality=90)
    return buffer.getvalue()


class ConversaoTests(unittest.TestCase):
    def test_converte_para_o_plano_256(self):
        r = converter(CAMPO)
        c = r['calibracao']
        self.assertAlmostEqual(c['pixels_per_cm'], 230*256/960/100)        # 0,6133
        self.assertAlmostEqual(c['reference_y'], 900.5*256/960 - .5)        # 239,633 (centro de pixel)
        self.assertEqual(c['roi'], [64, 13, 192, 254])   # 64,2→64 (baixo); 13,3→13; 191,8→192 (cima); 253,6→254
        self.assertEqual((c['reference_level_cm'], c['min_confidence'], c['enabled']), (50.0, .6, True))
        self.assertEqual(r['plano']['roi'][0], 321*256/1280)
        self.assertEqual(validate(c), c)                  # mesmo contrato gravado hoje
        self.assertEqual(set(c), set(DEFAULT))
        self.assertEqual(r['avisos'], [])

    def test_resolucao_23_px_passa_e_22_falha(self):
        self.assertEqual(converter(CAMPO)['resolucao']['px_em_10_cm'], 23)
        self.assertTrue(converter(CAMPO)['resolucao']['aprovado'])
        r = converter(replace(CAMPO, marca_b=(640, 580)))   # 220 px em 100 cm: 22 px em 10 cm
        self.assertAlmostEqual(r['resolucao']['px_em_10_cm'], 22)
        self.assertFalse(r['resolucao']['aprovado'])

    def test_outra_resolucao_mesmo_plano(self):
        metade = MarcacaoOriginal(640, 480, (320, 400), (320, 285), 100, 450, 50, (160.5, 25, 479.5, 475.5), .6, True)
        self.assertEqual(converter(metade)['calibracao']['roi'], converter(CAMPO)['calibracao']['roi'])
        self.assertAlmostEqual(converter(metade)['calibracao']['pixels_per_cm'], converter(CAMPO)['calibracao']['pixels_per_cm'])
        self.assertFalse(converter(metade)['resolucao']['aprovado'])   # 11,5 px em 10 cm na foto menor

    def test_erros_claros(self):
        casos = [(replace(CAMPO, referencia_y=959), 'entre 1.375 e 957.625'),
                 (replace(CAMPO, referencia_y=1), 'entre 1.375 e 957.625'),
                 (replace(CAMPO, roi=(600, 50, 630, 951)), 'ROI pequena demais'),
                 (replace(CAMPO, roi=(700, 50, 600, 951)), 'ROI inválida'),
                 (replace(CAMPO, roi=(0, 0, 1281, 960)), 'ROI inválida'),
                 (replace(CAMPO, marca_b=(700, 800)), 'mesma altura'),
                 (replace(CAMPO, distancia_cm=0), 'maior que zero'),
                 (replace(CAMPO, marca_a=(640, 961)), 'Marca A fora da foto'),
                 (replace(CAMPO, largura=200), 'pelo menos 256')]
        for marcacao, texto in casos:
            with self.subTest(texto), self.assertRaisesRegex(ValueError, texto):
                converter(marcacao)
        self.assertAlmostEqual(converter(replace(CAMPO, referencia_y=957.625))['calibracao']['reference_y'], 255)
        self.assertAlmostEqual(converter(replace(CAMPO, referencia_y=1.375))['calibracao']['reference_y'], 0)

    def test_linha_de_referencia_igual_ao_resize_pixels(self):
        """Ponto de referência: onde a linha Y da foto cai no plano que o modelo recebe (ia.inference.resize_pixels).
        Numa rampa vertical (valor = índice da linha da foto) a bilinear é exata: cada linha j do plano guarda a
        posição da foto que amostrou, e a posição de Y no plano sai por interpolação."""
        import numpy as np
        from ia.inference import resize_pixels
        for largura, altura, y in ((1280, 960, 900), (1280, 960, 37), (1280, 960, 480.5), (640, 480, 300.25)):
            rampa = np.repeat(np.arange(altura, dtype=np.float32)[:, None, None], 4, axis=1).repeat(3, axis=2)
            perfil = resize_pixels(rampa)[:, 0, 0].astype(float)
            j = int(np.searchsorted(perfil, y)) - 1
            no_plano = j + (y - perfil[j]) / (perfil[j+1] - perfil[j])
            marcacao = MarcacaoOriginal(largura, altura, (10, altura - 1), (10, 0), 100, y, 0, (0, 0, largura, altura))
            with self.subTest(altura=altura, y=y):
                self.assertAlmostEqual(converter(marcacao)['calibracao']['reference_y'], no_plano, places=4)
                # a fórmula anterior (Y x 256 / altura) errava 0,5 x (1 - 256/altura): 0,37 px do plano em 960, 0,23 em 480
                self.assertAlmostEqual(y*256/altura - no_plano, .5*(1 - 256/altura), places=4)

    def test_roi_pelas_bordas_cobre_a_area_marcada(self):
        # O pixel j do plano cobre as bordas [j, j+1) x largura/256 da foto (e é amostrado no centro dessa faixa).
        x1, y1, x2, y2 = converter(CAMPO)['calibracao']['roi']
        X1, Y1, X2, Y2 = CAMPO.roi
        self.assertTrue(x1*1280/256 <= X1 < (x1+1)*1280/256 and (x2-1)*1280/256 < X2 <= x2*1280/256)
        self.assertTrue(y1*960/256 <= Y1 < (y1+1)*960/256 and (y2-1)*960/256 < Y2 <= y2*960/256)

    def test_avisos_de_inclinacao_e_referencia_fora_da_roi(self):
        r = converter(replace(CAMPO, marca_b=(700, 570), referencia_y=30))
        self.assertTrue(any('inclinadas' in a for a in r['avisos']))
        self.assertTrue(any('fora da ROI' in a for a in r['avisos']))

    def test_pre_preenchimento_reproduz_a_calibracao_atual(self):
        atual = converter(CAMPO)['calibracao']
        volta = converter(de_calibracao(atual, 1280, 960))['calibracao']
        self.assertAlmostEqual(volta['reference_y'], atual['reference_y'])
        self.assertAlmostEqual(volta['pixels_per_cm'], atual['pixels_per_cm'], places=2)
        self.assertEqual(volta['roi'], atual['roi'])
        self.assertEqual(converter(de_calibracao(None, 1280, 960))['calibracao']['roi'], DEFAULT['roi'])

    def test_desenho_sobre_o_original_e_no_plano(self):
        imagem = Image.new('RGB', (1280, 960), (0, 0, 0))
        original, plano = desenhar(imagem, CAMPO, converter(CAMPO)['calibracao'])
        self.assertEqual((original.size, plano.size), ((1280, 960), (256, 256)))
        self.assertEqual(original.getpixel((100, 900)), (255, 255, 255))   # linha de referência
        self.assertEqual(original.getpixel((321, 500)), (255, 255, 0))     # borda da ROI
        self.assertEqual(plano.getpixel((10, 240)), (255, 255, 255))
        self.assertEqual(imagem.getpixel((100, 900)), (0, 0, 0))           # a imagem recebida não muda

    def test_modulo_sem_streamlit(self):
        arvore = ast.parse(Path(calibracao_original.__file__).read_text(encoding='utf-8'))
        modulos = {a.name.split('.')[0] for n in ast.walk(arvore) if isinstance(n, ast.Import) for a in n.names}
        modulos |= {n.module.split('.')[0] for n in ast.walk(arvore) if isinstance(n, ast.ImportFrom) and n.module}
        self.assertNotIn('streamlit', modulos)
        self.assertLessEqual(modulos, {'dataclasses', 'math', 'sys', 'pathlib', 'ia', 'PIL'})


class TelaTests(unittest.TestCase):
    """Configuração → Calibração (AppTest) com cliente simulado: nada é gravado no Firebase."""
    def open(self, email='adm@demo.com', password='Adm@12345', bucket=True, calibracao_id=None):
        now = datetime.combine(datetime.now(BRASILIA).date(), time(12, 0), BRASILIA)
        clock = patch('ui.periodo.agora', return_value=now)
        clock.start()
        self.addCleanup(clock.stop)
        settings = dict(device_id='pi-campo-01', interval_seconds=120, critical_level_cm=270, hysteresis_cm=10,
                        revision='r1', calibration=dict(DEFAULT))
        client = Mock(endpoint='firebase://unit', device='pi-campo-01', originals_available=bucket)
        client.configuration.return_value = settings
        client.heartbeat.return_value = dict(heartbeat=None, active=False)
        client.summary.return_value = dict(ultima=dict(id='ult01', acquisition='camera', timestamp_ms=1))
        client.original.return_value = jpeg()
        client.analysis_image.return_value = jpeg((64, 48))   # Home desenhada no login
        client.save_configuration.side_effect = lambda rev, i, l, cal: dict(settings, revision='r2', calibration=cal)
        del client.send_test_alert   # sem o bloco de alertas por e-mail
        self.client = client
        env = {'MONITORAMENTO_AUTH': 'firebase', 'MONITORAMENTO_FONTE': 'firebase'}
        for item in (patch.dict(os.environ, env), patch('services.firebase_backend.FirebaseBackend', return_value=MockBackend(generate_data=False)),
                     patch('services.firebase_client.FirebaseClient', return_value=client)):
            item.start()
            self.addCleanup(item.stop)
        app = AppTest.from_file(str(ROOT/'app.py'), default_timeout=30).run()
        app.text_input[0].set_value(email)
        app.text_input[1].set_value(password)
        app.button[0].click().run()
        if calibracao_id:   # como o botão "Usar na calibração" da Galeria
            app.session_state['calibracao_id'] = calibracao_id
        app.sidebar.radio[0].set_value('Configuração').run()
        self.assertFalse(app.exception)
        return app

    def botao(self, app, rotulo):
        return next(b for b in app.button if b.label == rotulo)

    def modo_original(self, app):
        app.radio(key='calibracao_modo').set_value('Sobre a foto original').run()
        self.assertFalse(app.exception)
        return app

    def test_avisos_e_original_so_no_clique(self):
        app = self.modo_original(self.open())
        self.assertTrue(any('enquadramento da captura escolhida' in w.value for w in app.warning))
        self.assertTrue(any('quando for religada' in i.value for i in app.info))
        self.client.original.assert_not_called()
        self.botao(app, 'Carregar original').click().run()
        self.assertFalse(app.exception)
        self.client.original.assert_called_once_with('ult01')
        self.assertTrue(any('1280 × 960 px (lida da própria imagem)' in c.value for c in app.caption))
        self.client.save_configuration.assert_not_called()

    def test_converte_desenha_e_salva_no_mesmo_formato(self):
        app = self.modo_original(self.open())
        self.botao(app, 'Carregar original').click().run()
        chave = 'calori_ult01_'
        valores = dict(ax=640, ay=800, bx=640, by=570, dist=100, ref=900, nivel=50, x1=321, y1=50, x2=959, y2=951, conf=.6)
        for k, v in valores.items():
            app.number_input(key=chave+k).set_value(v)
        app.checkbox(key=chave+'enabled').check()
        self.botao(app, 'Converter e desenhar').click().run()
        self.assertFalse(app.exception)
        self.assertTrue(any('23.0 px' in s.value and 'Aprovado' in s.value for s in app.success))
        tabela = app.table[0].value
        self.assertIn('Plano 256 × 256 (gravado)', tabela.columns)
        self.assertEqual(tabela.loc['ROI (X1, Y1, X2, Y2)'].iloc[1].split('  ')[0], '64, 13, 192, 254')
        self.assertGreaterEqual(len(app.get('image')), 1)
        self.client.save_configuration.assert_not_called()   # só converter não grava
        self.botao(app, 'Salvar calibração no coletor').click().run()
        self.assertFalse(app.exception)
        revisao, intervalo, limite, cal = self.client.save_configuration.call_args.args
        self.assertEqual((revisao, intervalo, limite), ('r1', 120, 270))
        self.assertEqual(cal, validate(cal))
        self.assertEqual((cal['roi'], cal['enabled']), ([64, 13, 192, 254], True))
        self.assertAlmostEqual(cal['reference_y'], 900.5*256/960 - .5)
        self.assertTrue(any('Calibração salva no formato do plano 256 × 256' in s.value for s in app.success))

    def test_valor_invalido_nao_salva(self):
        app = self.modo_original(self.open())
        self.botao(app, 'Carregar original').click().run()
        app.number_input(key='calori_ult01_ref').set_value(959)   # acima de 957,625: fora do plano
        self.botao(app, 'Converter e desenhar').click().run()
        self.assertTrue(any('Nada foi salvo' in e.value for e in app.error))
        self.assertFalse(any(b.label == 'Salvar calibração no coletor' for b in app.button))

    def test_id_vindo_da_galeria(self):
        app = self.open(calibracao_id='gal07')
        self.assertEqual(app.radio(key='calibracao_modo').value, 'Sobre a foto original')
        self.assertEqual(app.radio(key='calibracao_origem').value, 'Id da Galeria')
        self.assertEqual(app.text_input(key='calibracao_id_digitado').value, 'gal07')
        self.botao(app, 'Carregar original').click().run()
        self.client.original.assert_called_once_with('gal07')

    def test_sem_bucket(self):
        app = self.modo_original(self.open(bucket=False))
        self.assertTrue(any('Originais não configurados' in i.value for i in app.info))
        self.assertFalse(any(b.label == 'Carregar original' for b in app.button))

    def test_botao_da_galeria_guarda_o_id(self):
        script = """
import streamlit as st
from ui.calibracao import usar_na_calibracao
usar_na_calibracao(dict(id='gal07'))
"""
        app = AppTest.from_string(script).run()
        app.button[0].click().run()
        self.assertEqual(app.session_state['calibracao_id'], 'gal07')
        self.assertTrue(any('Configuração' in c.value for c in app.caption))


if __name__ == '__main__':
    unittest.main()
