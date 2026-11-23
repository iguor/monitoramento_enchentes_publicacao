"""Versão exibida na barra lateral: commit do código em execução (23/11/2026)."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from services import versao

HASH = '5e3b99b' + '0'*33


class VersaoTests(unittest.TestCase):
    def repo(self, head, refs=None, packed=None):
        raiz = Path(tempfile.mkdtemp())
        git = raiz/'.git'
        (git/'refs/heads').mkdir(parents=True)
        (git/'HEAD').write_text(head)
        for ref, valor in (refs or {}).items():
            (git/ref).write_text(valor + '\n')
        if packed:
            (git/'packed-refs').write_text('# pack-refs with: peeled fully-peeled sorted\n' + packed)
        return raiz

    def sem_git(self):
        versao.versao_codigo.cache_clear()
        self.addCleanup(versao.versao_codigo.cache_clear)
        return patch('services.versao._pelo_git', return_value=None)

    def test_pelo_executavel_git_com_data(self):
        versao.versao_codigo.cache_clear()
        self.addCleanup(versao.versao_codigo.cache_clear)
        with patch('services.versao._pelo_git', return_value=('5e3b99b', '2026-11-23')):
            self.assertEqual(versao.versao_codigo(Path('.')), '5e3b99b (23/11/2026)')

    def test_sem_git_le_a_referencia_solta_empacotada_ou_destacada(self):
        with self.sem_git():
            self.assertEqual(versao.versao_codigo(self.repo('ref: refs/heads/master\n', {'refs/heads/master': HASH})), '5e3b99b')
            self.assertEqual(versao.versao_codigo(self.repo('ref: refs/heads/master\n', packed=f'{HASH} refs/heads/master\n')), '5e3b99b')
            self.assertEqual(versao.versao_codigo(self.repo(HASH + '\n')), '5e3b99b')

    def test_fora_de_um_repositorio(self):
        with self.sem_git():
            self.assertEqual(versao.versao_codigo(Path(tempfile.mkdtemp())), 'não identificada')
            self.assertEqual(versao.versao_codigo(self.repo('ref: refs/heads/inexistente\n')), 'não identificada')

    def test_deste_checkout(self):
        texto = versao.versao_codigo()
        self.assertRegex(texto, r'^([0-9a-f]{7}( \(\d{2}/\d{2}/\d{4}\))?|não identificada)$')


if __name__ == '__main__':
    unittest.main()
