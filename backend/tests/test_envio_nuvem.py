"""B4 na Pi, sem rede: escolha do modo, credencial (permissão 600, sem senha) e isolamento do coletor.
O fluxo completo contra a API está em api/tests/test_envio_pi.py (roda na .venv-api)."""
import base64
import json
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT/'backend'))
import envio_nuvem
from firebase_sync import sync_mode


class ModoTests(unittest.TestCase):
    def test_padrao_e_o_modo_direto_e_valor_desconhecido_impede_o_inicio(self):
        with tempfile.TemporaryDirectory() as tmp:
            config = Path(tmp)/'config.json'
            config.write_text(json.dumps(dict(device_id='pi-001')))
            self.assertEqual(sync_mode(config), 'firebase_direto')
            config.write_text(json.dumps(dict(device_id='pi-001', sync_mode='cloud_run')))
            self.assertEqual(sync_mode(config), 'cloud_run')
            config.write_text(json.dumps(dict(device_id='pi-001', sync_mode='nuvem')))
            with self.assertRaises(SystemExit):
                sync_mode(config)


class CredencialTests(unittest.TestCase):
    def dados(self):
        return dict(api_url='https://x.run.app', api_key='k', device_id='pi-teste-nuvem', project_id='iarah-c569a', refresh_token='r')

    def test_grava_sem_senha_e_recusa_permissao_aberta(self):
        with tempfile.TemporaryDirectory() as tmp:
            caminho = Path(tmp)/'runtime/dispositivo-nuvem.json'
            envio_nuvem.gravar_credencial(caminho, self.dados())
            self.assertNotIn('senha', caminho.read_text())
            self.assertNotIn('password', caminho.read_text())
            posix = types.SimpleNamespace(name='posix')
            with patch.object(envio_nuvem, 'os', posix), patch.object(Path, 'stat', return_value=types.SimpleNamespace(st_mode=0o100644)):
                with self.assertRaises(PermissionError):
                    envio_nuvem.carregar_credencial(caminho)
            with patch.object(envio_nuvem, 'os', posix), patch.object(Path, 'stat', return_value=types.SimpleNamespace(st_mode=0o100600)):
                self.assertEqual(envio_nuvem.carregar_credencial(caminho)['device_id'], 'pi-teste-nuvem')
            caminho.write_text(json.dumps(dict(self.dados(), refresh_token='')))
            with self.assertRaises(ValueError):
                envio_nuvem.carregar_credencial(caminho)

    def test_sem_credencial_o_modo_nuvem_nao_inicia(self):
        with self.assertRaises(FileNotFoundError):
            envio_nuvem.carregar_credencial(Path(tempfile.gettempdir())/'nao-existe-dispositivo.json')

    def test_script_da_credencial_le_a_claim_do_token(self):
        sys.path.insert(0, str(ROOT/'deploy/nuvem'))
        from credencial_dispositivo import claims_do_token
        carga = base64.urlsafe_b64encode(json.dumps(dict(dispositivo='pi-001')).encode()).decode().rstrip('=')
        self.assertEqual(claims_do_token(f'cabecalho.{carga}.assinatura')['dispositivo'], 'pi-001')


class ColetorIntocadoTests(unittest.TestCase):
    def test_envio_nao_importa_nem_agenda_o_coletor(self):
        """O envio roda só no enchentes-firebase: não importa raspberry/ (agenda de 120 s, captura, heartbeat)."""
        fonte = (ROOT/'backend/envio_nuvem.py').read_text(encoding='utf-8')
        for proibido in ('raspberry', 'scheduler', 'vision_source', 'import main'):
            self.assertNotIn(proibido, fonte.replace('raspberry/config.json', '').replace('Raspberry', ''))


if __name__ == '__main__':
    unittest.main()
