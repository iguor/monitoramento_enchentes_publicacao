"""deploy/nuvem/mascaras_historico.py (item 19): levantamento só de leitura e gravação só com --executar."""
from datetime import date, datetime, timezone
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace

RAIZ = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location('mascaras_historico', RAIZ/'deploy'/'nuvem'/'mascaras_historico.py')
mh = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mh)

BASE = int(datetime(2026, 11, 15, 12, 0, tzinfo=timezone.utc).timestamp()*1000)


class Ref:
    def __init__(self, db, caminho):
        self.db, self.caminho, self.filtro = db, caminho, None

    def order_by_value(self):
        return self

    def order_by_child(self, _):
        self.filtro = 'filho'
        return self

    def start_at(self, v):
        self.s = v
        return self

    def end_at(self, v):
        self.e = v
        return self

    def child(self, nome):
        return Ref(self.db, f'{self.caminho}/{nome}')

    def get(self):
        self.db.leituras.append(self.caminho)
        valor = self.db.dados
        for parte in self.caminho.split('/'):
            valor = (valor or {}).get(parte)
        if self.filtro:
            valor = {k: v for k, v in (valor or {}).items() if self.s <= v['timestamp_ms'] <= self.e}
        return valor

    def update(self, valores):
        self.db.gravacoes.append((self.caminho, valores))


class Db:
    def __init__(self, dados):
        self.dados, self.leituras, self.gravacoes = dados, [], []

    def reference(self, caminho, app=None):
        return Ref(self, caminho)


class Bucket:
    def __init__(self, objetos):
        self.objetos, self.enviados = objetos, []

    def list_blobs(self, prefix=None, fields=None):
        itens = [SimpleNamespace(name=n, size=len(c)) for n, c in self.objetos.items() if n.startswith(prefix)]
        return SimpleNamespace(pages=[itens])

    def blob(self, nome):
        bucket = self
        return SimpleNamespace(upload_from_string=lambda *a, **k: bucket.enviados.append(nome),
                               download_as_bytes=lambda **k: bucket.objetos[nome])


class MascarasHistoricoTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        ids = {f'c{i}': BASE + i*86_400_000 for i in range(4)}   # 15, 16, 17 e 18/11
        analises = {n: dict(timestamp_ms=ts, water_fraction=.4, acquisition='camera') for n, ts in ids.items()}
        analises['c3']['mascara_url'] = 'gs://b/mascaras/pi-campo-01/2026-11-18/c3.png'
        self.db = Db({'galeria_tempos': {'pi-campo-01': ids}, 'analises': {'pi-campo-01': analises}})
        objetos = {mh.caminhos('pi-campo-01', n, ts)[0]: b'\xff\xd8' + n.encode() for n, ts in ids.items() if n != 'c1'}
        self.bucket = Bucket(objetos)
        storage = SimpleNamespace(bucket=lambda nome, app=None: self.bucket)
        p = patch.object(mh, 'firebase', return_value=(self.db, storage, 'app'))
        p.start()
        self.addCleanup(p.stop)

    def args(self, *extra):
        return ['--dados', str(self.tmp), '--originais-locais', '', *extra]

    def test_ler_dias(self):
        self.assertEqual(mh.ler_dias('14/11/2026-16/11/2026,24/11/2026'),
                         {date(2026, 11, 14), date(2026, 11, 15), date(2026, 11, 16), date(2026, 11, 24)})
        self.assertEqual(mh.ler_dias(''), set())
        with self.assertRaises(ValueError):
            mh.ler_dias('16/11/2026-14/11/2026')

    def test_levantar_so_le_e_separa_os_casos(self):
        mh.main(['levantar', *self.args()])
        plano = json.loads((self.tmp/'pi-campo-01'/'plano.json').read_text(encoding='utf-8'))
        self.assertEqual(plano['contagem']['com_mascara_url'], 1)        # c3
        self.assertEqual(plano['contagem']['sem_original'], 1)           # c1
        self.assertEqual([c['id'] for c in plano['candidatos']], ['c0', 'c2'])
        self.assertEqual(self.db.gravacoes, [])
        self.assertEqual(self.bucket.enviados, [])
        self.assertTrue((self.tmp/'pi-campo-01'/'relatorio.md').exists())
        mh.main(['levantar', *self.args('--dias', '17/11/2026')])
        plano = json.loads((self.tmp/'pi-campo-01'/'plano.json').read_text(encoding='utf-8'))
        self.assertEqual(([c['id'] for c in plano['candidatos']], plano['contagem']['fora_dos_dias']), (['c2'], 1))

    def test_gravar_sem_executar_nao_grava_e_so_as_que_conferem(self):
        mh.main(['levantar', *self.args()])
        base = self.tmp/'pi-campo-01'
        (base/'mascaras').mkdir()
        (base/'mascaras'/'c0.png').write_bytes(b'\x89PNG0')
        (base/'reprocessado.json').write_text(json.dumps({'c0': dict(status='confere'), 'c2': dict(status='diverge')}),
                                              encoding='utf-8')
        mh.main(['gravar', *self.args()])
        self.assertEqual((self.db.gravacoes, self.bucket.enviados), ([], []))
        mh.main(['gravar', *self.args('--executar')])
        self.assertEqual(self.bucket.enviados, ['mascaras/pi-campo-01/2026-11-15/c0.png'])   # c2 divergiu: fora
        caminho, valores = self.db.gravacoes[0]
        self.assertEqual(caminho, 'analises/pi-campo-01/c0')
        self.assertEqual(set(valores), {'mascara_url', 'mascara_sha256'})


if __name__ == '__main__':
    unittest.main()
