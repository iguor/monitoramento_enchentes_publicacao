import json
from pathlib import Path,PurePosixPath
import tempfile
import unittest
from raspberry_setup import unit,configure
from package_raspberry import include,ROOT
import configparser
import subprocess
from unittest.mock import patch,Mock
from raspberry_setup import install_services


class RaspberrySetupTests(unittest.TestCase):
    def test_systemd_path_values_are_absolute_without_literal_quotes(self):
        root=PurePosixPath('/home/igornathan/monitoramento_enchentes')
        for name in ('api','coletor','painel','firebase'):
            parsed=configparser.ConfigParser(interpolation=None,strict=False)
            parsed.read_string(unit(name,'igornathan',root))
            self.assertEqual(parsed['Service']['WorkingDirectory'],str(root))
            self.assertEqual(parsed['Service']['EnvironmentFile'],str(root/'runtime/raspberry.env'))

    def test_native_verification_failure_prevents_install_and_service_stop(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch('raspberry_setup.run',side_effect=subprocess.CalledProcessError(1,'systemd-analyze')) as run,patch('raspberry_setup.subprocess.run') as state:
                with self.assertRaises(subprocess.CalledProcessError):
                    install_services(Path(tmp),'igornathan',True,True)
                self.assertEqual(run.call_count,1)
                self.assertEqual(run.call_args.args[:2],('systemd-analyze','verify'))
                state.assert_not_called()

    def test_inactive_broken_services_can_be_repaired_and_verified_before_start(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch('raspberry_setup.run') as run,patch('raspberry_setup.subprocess.run',return_value=Mock(stdout='inactive\n')):
                install_services(Path(tmp),'igornathan',True,True)
                commands=[call.args for call in run.call_args_list]
                self.assertFalse(any(command[:3]==('sudo','systemctl','stop') for command in commands))
                verify=next(i for i,command in enumerate(commands) if command[:3]==('sudo','systemd-analyze','verify'))
                start=next(i for i,command in enumerate(commands) if command[:3]==('sudo','systemctl','start'))
                self.assertLess(verify,start)
                self.assertEqual(commands[-1][0:2],('systemctl','is-active'))

    def test_portable_units_and_persistent_configuration(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);(root/'raspberry').mkdir()
            original=dict(device_id='pi-001',interval_seconds=600,critical_level_cm=280,hysteresis_cm=10,
                          runtime_dir='runtime',scenario='normal')
            path=root/'raspberry/config.json';path.write_text(json.dumps(original))
            configure(root,'auto',None)
            updated=json.loads(path.read_text())
            self.assertEqual(updated['interval_seconds'],600)
            self.assertEqual(updated['critical_level_cm'],280)
            self.assertFalse(updated['calibration']['enabled'])
            self.assertEqual(updated['source_mode'],'auto')
            self.assertEqual(updated['api_url'],'http://127.0.0.1:8000')
            self.assertEqual(len(list((root/'runtime/install').glob('config-*.json'))),1)
            panel=unit('painel','another_user',Path('/home/another_user/iarah'))
            self.assertIn('User=another_user',panel)
            self.assertNotIn('igornathan',panel)
            self.assertIn('--server.address 0.0.0.0',panel)
            self.assertIn('MONITORAMENTO_AUTH=prototype',panel)

    def test_package_preserves_pi_config_and_excludes_private_files(self):
        for name in ('runtime/firebase/service-account.json','ia/.venv/file.py','.streamlit/secrets.toml',
                     'raspberry/config.json','backend/runtime/received.sqlite3','some-service-account.json',
                     'ia/Imagens/foto.jpg','ia/Masks_Convert/foto.png','ia/Masks_RGB/foto.png','ia/Masks_RGB_TCC/foto.png'):
            self.assertFalse(include(ROOT/name),name)
        for name in ('ia/unet_iarah_model.json','ia/benchmark.py','cloud_app.py','raspberry/vision_source.py'):
            self.assertTrue(include(ROOT/name),name)

    def test_package_comes_from_commit_with_lf_and_manifest(self):
        import hashlib, json, subprocess, tarfile, tempfile
        from package_raspberry import build, selected
        def git(*args):
            return subprocess.run(['git','-C',str(ROOT),*args],capture_output=True,check=True).stdout
        head=git('rev-parse','HEAD').decode().strip()
        with tempfile.TemporaryDirectory() as folder:
            manifest,destination=build('HEAD',Path(folder)/'pacote.tar.gz')
            with tarfile.open(destination) as archive:
                files={m.name:archive.extractfile(m).read() for m in archive.getmembers()}
        self.assertEqual(json.loads(files['PACOTE.json'])['commit'],head)
        names=set(files)-{'PACOTE.json','PACOTE.sha256'}
        self.assertEqual(names,set(manifest['arquivos']))
        tracked={p for p in git('ls-tree','-r','--name-only','-z','HEAD').decode().split('\0') if p}
        self.assertTrue(names<=tracked)                                   # nada fora do Git
        self.assertEqual(names,{p for p in tracked if selected(p)})
        for name in ('raspberry/config.json','api/main.py','ia/unet_iarah_resnet_final.tflite','ia/unet_iarah_model.tflite'):
            self.assertNotIn(name,files)
        for name in ('ia/unet_iarah_resnet_final.json','ia/unet_iarah_model.json'):   # contratos (SHA) vão sempre
            self.assertIn(name,files)
        self.assertIn('raspberry/main.py',files)
        for name in names:                                                  # byte a byte como no Git (LF)
            self.assertEqual(files[name],git('show','HEAD:'+name),name)
            self.assertEqual(hashlib.sha256(files[name]).hexdigest(),manifest['arquivos'][name])
        self.assertNotIn(b'\r\n',files['raspberry/main.py'])
        self.assertIn(f"{manifest['arquivos']['raspberry/main.py']}  raspberry/main.py\n".encode(),files['PACOTE.sha256'])
