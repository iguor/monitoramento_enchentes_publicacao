"""Original JPEG gravado de forma atômica e durável: fsync do arquivo e da pasta antes e depois do rename."""
from datetime import datetime, timezone
import os
from pathlib import Path
import tempfile
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import vision_source  # noqa: E402

MOMENTO = datetime(2026, 11, 12, 9, 0, tzinfo=timezone.utc)


class OriginalDuravelTests(unittest.TestCase):
    def gravar(self, pasta, falhar_fsync=False):
        eventos = []
        fsync_real, replace_real = os.fsync, Path.replace

        def fsync(fd):
            if falhar_fsync:
                raise OSError('cartão com erro de E/S')
            eventos.append('fsync_arquivo')
            fsync_real(fd)

        def replace(origem, destino):
            eventos.append('rename')
            return replace_real(origem, destino)
        with patch('vision_source.os.fsync', side_effect=fsync), \
                patch('vision_source.fsync_dir', side_effect=lambda p: eventos.append(('fsync_pasta', Path(p).name))), \
                patch.object(Path, 'replace', replace):
            caminho = vision_source.save_original(b'\xff\xd8\xff jpeg', pasta, 'abc', MOMENTO)
        return caminho, eventos

    def test_ordem_em_pasta_do_dia_nova_e_existente(self):
        with tempfile.TemporaryDirectory() as tmp:
            pasta = Path(tmp)/'originais'
            pasta.mkdir()
            caminho, eventos = self.gravar(pasta)
            self.assertEqual(caminho, 'originais/2026-11-12/abc.jpg')
            self.assertEqual(eventos, [('fsync_pasta', 'originais'), 'fsync_arquivo', ('fsync_pasta', '2026-11-12'),
                                       'rename', ('fsync_pasta', '2026-11-12')])
            self.assertEqual((pasta/'2026-11-12/abc.jpg').read_bytes(), b'\xff\xd8\xff jpeg')
            self.assertFalse(list(pasta.rglob('*.tmp')))
            _, eventos = self.gravar(pasta)      # pasta do dia já existe: sem fsync de 'originais'
            self.assertEqual(eventos, ['fsync_arquivo', ('fsync_pasta', '2026-11-12'), 'rename', ('fsync_pasta', '2026-11-12')])

    def test_falha_do_fsync_nao_deixa_arquivo_parcial(self):
        with tempfile.TemporaryDirectory() as tmp:
            pasta = Path(tmp)/'originais'
            with self.assertRaises(OSError):
                self.gravar(pasta, falhar_fsync=True)
            self.assertEqual(list(pasta.rglob('*.jpg*')), [])

    @unittest.skipUnless(os.name == 'posix', 'fsync de pasta só existe em POSIX (a Pi)')
    def test_fsync_de_pasta_real(self):
        with tempfile.TemporaryDirectory() as tmp:
            vision_source.fsync_dir(tmp)


if __name__ == '__main__':
    unittest.main()
