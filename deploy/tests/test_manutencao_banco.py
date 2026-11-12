"""deploy/manutencao_banco.py: só com serviços parados, simulação por padrão, arquivamento por rename (nada apagado)."""
import contextlib
from contextlib import closing
import io
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import manutencao_banco as m


class ManutencaoTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        raiz = Path(self.tmp.name)
        (raiz/'runtime').mkdir()
        (raiz/'raspberry').mkdir()
        (raiz/'raspberry/config.json').write_text(json.dumps({'device_id': 'pi-001'}))
        bancos = {'analises': raiz/'runtime/analyses.sqlite3', 'nuvem': raiz/'runtime/nuvem.sqlite3',
                  'medicoes': raiz/'backend/runtime/received.sqlite3', 'coletor': raiz/'raspberry/runtime/monitoramento.sqlite3'}
        for alvo in (patch.object(m, 'ROOT', raiz), patch.dict(m.BANCOS, bancos), patch.object(m, 'ARQUIVO', raiz/'runtime/arquivo'),
                     patch.object(m, 'servicos_ativos', side_effect=lambda: list(self.ativos))):
            alvo.start()
            self.addCleanup(alvo.stop)
        self.raiz, self.ativos = raiz, []
        with closing(sqlite3.connect(bancos['analises'])) as db, db:   # como o banco de 10/11: sem índice
            db.execute("""CREATE TABLE analyses (project_id TEXT, device_id TEXT, id TEXT, metadata TEXT NOT NULL,
                          result TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'pending', PRIMARY KEY(project_id,device_id,id))""")
            db.executemany("INSERT INTO analyses VALUES ('p','pi-001',?,'{}','x','sent')", [(f'a{i}',) for i in range(50)])
        with closing(sqlite3.connect(bancos['nuvem'])) as db, db:
            db.execute("CREATE TABLE originais (id TEXT PRIMARY KEY, caminho TEXT, sha256 TEXT, status TEXT, criado_em TEXT)")
            db.execute("CREATE TABLE eventos (id TEXT PRIMARY KEY, corpo TEXT, status TEXT)")
            db.execute("INSERT INTO originais VALUES ('a1','x','y','enviado','')")

    def rodar(self, *args):
        saida = io.StringIO()
        with contextlib.redirect_stdout(saida):
            codigo = m.main(list(args))
        return codigo, saida.getvalue()

    def test_verificar_so_le(self):
        antes = m.BANCOS['analises'].read_bytes()
        codigo, texto = self.rodar('verificar')
        self.assertEqual(codigo, 0)
        self.assertIn('integrity_check=ok', texto)
        self.assertEqual(m.BANCOS['analises'].read_bytes(), antes)

    def test_verificar_pula_o_banco_grande_com_servicos_ativos(self):
        self.ativos = ['enchentes-coletor=active']
        _, texto = self.rodar('verificar')
        self.assertIn('integrity_check pulado (serviços ativos)', texto)

    def test_indice_recusado_com_servicos_ativos_e_simulado_sem_executar(self):
        self.ativos = ['enchentes-coletor=active']
        with self.assertRaises(SystemExit):
            self.rodar('indice', '--executar')
        self.ativos = []
        self.rodar('indice')
        with closing(sqlite3.connect(m.BANCOS['analises'])) as db, db:
            self.assertIsNone(db.execute("SELECT 1 FROM sqlite_master WHERE name='analyses_fila'").fetchone())
        _, texto = self.rodar('indice', '--executar')
        self.assertIn('analyses_fila', texto)

    def test_arquivar_renomeia_e_comeca_banco_novo(self):
        _, simulado = self.rodar('arquivar')
        self.assertIn('Simulação', simulado)
        self.assertTrue(m.BANCOS['analises'].exists() and not (self.raiz/'runtime/arquivo').exists())
        _, texto = self.rodar('arquivar', '--executar', '--sha256')
        arquivados = sorted(p.name for p in (self.raiz/'runtime/arquivo').iterdir())
        self.assertEqual(len([n for n in arquivados if n.startswith('analyses-pi-001-')]), 1)
        self.assertEqual(len([n for n in arquivados if n.startswith('nuvem-pi-001-')]), 1)
        registro = json.loads(next((self.raiz/'runtime/arquivo').glob('arquivamento-*.json')).read_text(encoding='utf-8'))
        self.assertEqual(len(registro['arquivos']), 2)
        self.assertEqual(len(registro['arquivos'][0]['sha256']), 64)
        antigo = self.raiz/'runtime/arquivo'/next(n for n in arquivados if n.startswith('analyses-'))
        with closing(sqlite3.connect(antigo)) as db, db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM analyses').fetchone()[0], 50)   # nada perdido
        with closing(sqlite3.connect(m.BANCOS['analises'])) as db, db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM analyses').fetchone()[0], 0)
            self.assertTrue(db.execute("SELECT 1 FROM sqlite_master WHERE name='analyses_fila'").fetchone())

    def test_arquivar_recusa_pendentes_journal_e_servicos(self):
        with closing(sqlite3.connect(m.BANCOS['analises'])) as db, db:
            db.execute("UPDATE analyses SET status='pending' WHERE id='a1'")
        with self.assertRaises(SystemExit) as ctx:
            self.rodar('arquivar', '--executar')
        self.assertIn('pendentes', str(ctx.exception.code))
        self.ativos = ['enchentes-firebase=active']
        with self.assertRaises(SystemExit):
            self.rodar('arquivar', '--executar', '--aceitar-pendentes')
        self.ativos = []
        journal = m.BANCOS['analises'].with_name('analyses.sqlite3-journal')
        journal.write_bytes(b'x')
        with self.assertRaises(SystemExit) as ctx:
            self.rodar('arquivar', '--executar', '--aceitar-pendentes')
        self.assertIn('journal', str(ctx.exception.code))
        journal.unlink()
        self.rodar('arquivar', '--executar', '--aceitar-pendentes')
        self.assertTrue(any((self.raiz/'runtime/arquivo').glob('analyses-*.sqlite3')))


if __name__ == '__main__':
    unittest.main()
