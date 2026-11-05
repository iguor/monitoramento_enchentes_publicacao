"""Prévias sem transação, nó resumo e reconciliação na inicialização do sincronizador."""
import base64
import copy
from io import BytesIO
import json
from pathlib import Path
import sys
import unittest
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT/'backend'))
sys.path.insert(0, str(ROOT))
from firebase_sync import Publisher


class FakeDB:
    """RTDB em memória: reference(path).get/set/delete/transaction, get(shallow=True), e registro das operações."""
    def __init__(self):
        self.data = {}
        self.log = []

    def reference(self, path, app=None):
        return FakeRef(self, [p for p in path.strip('/').split('/') if p])


class FakeRef:
    def __init__(self, db, parts):
        self.db, self.parts = db, parts

    def _node(self):
        node = self.db.data
        for part in self.parts:
            if not isinstance(node, dict) or part not in node:
                return None
            node = node[part]
        return node

    def get(self, shallow=False):
        node = self._node()
        size = len(json.dumps(node if not (shallow and isinstance(node, dict)) else {k: True for k in node}).encode())
        self.db.log.append(('get', '/'.join(self.parts), size))
        if shallow and isinstance(node, dict):
            return {key: True for key in node}
        return copy.deepcopy(node)

    def set(self, value):
        self.db.log.append(('set', '/'.join(self.parts), len(json.dumps(value).encode())))
        node = self.db.data
        for part in self.parts[:-1]:
            node = node.setdefault(part, {})
        node[self.parts[-1]] = copy.deepcopy(value)

    def delete(self):
        self.db.log.append(('delete', '/'.join(self.parts), 0))
        node = self.db.data
        for part in self.parts[:-1]:
            node = node.get(part, {})
        node.pop(self.parts[-1], None)

    def transaction(self, update):
        self.db.log.append(('transaction', '/'.join(self.parts), 0))
        value = update(self.get())
        self.set(value)
        return value


def image_base64():
    buffer = BytesIO()
    Image.new('RGB', (256, 256), (35, 155, 235)).save(buffer, format='PNG')
    return base64.b64encode(buffer.getvalue()).decode()


def publisher():
    item = Publisher.__new__(Publisher)
    item.db = FakeDB()
    item.bucket = None
    item.app = 'app'
    return item


def publish(item, name, ms, **extra):
    image = image_base64()
    item.publish_analysis(dict(dict(device_id='pi-001', id=name, timestamp_ms=ms, timestamp='2026-11-02T20:00:00+00:00',
                                    acquisition='images', source_name='teste', water_fraction=.3, inference_ms=6000,
                                    model_name='m.tflite', model_sha256='9f70282a'+'0'*56, calibrated=False, reason=''), **extra),
                          dict(image_base64=image, mask_base64=image, overlay_base64=image))


class PreviewSummaryTests(unittest.TestCase):
    def test_write_order_preview_then_summary_then_delete(self):
        item = publisher()
        for index in range(1, 6):
            publish(item, f'a{index}', index*1000)
        item.db.log.clear()
        publish(item, 'a6', 6000)
        ops = [(op, path) for op, path, _ in item.db.log if op in ('set', 'delete') and (path.startswith('previews') or path.startswith('resumo'))]
        self.assertEqual(ops, [('set', 'previews/pi-001/a6'), ('set', 'resumo/pi-001'), ('delete', 'previews/pi-001/a2')])
        self.assertFalse(any(op == 'transaction' for op, _, _ in item.db.log))
        downloads = sum(size for op, _, size in item.db.log if op == 'get')
        self.assertLess(downloads, 2_000)  # só o resumo (antes: o nó de prévias inteiro, ~85 KB)

    def test_summary_has_latest_and_four_previews(self):
        item = publish_all = publisher()
        for index in range(1, 7):
            publish(publish_all, f'a{index}', index*1000, quality=dict(imagem_inadequada=index == 6, motivo='escura' if index == 6 else ''))
        summary = item.db.data['resumo']['pi-001']
        self.assertEqual(summary['ultima']['id'], 'a6')
        self.assertEqual((summary['ultima']['imagem_inadequada'], summary['ultima']['motivo']), (True, 'escura'))
        self.assertEqual(summary['ultima']['model_name'], 'm.tflite')
        self.assertEqual(set(summary['previews']), {'a3', 'a4', 'a5', 'a6'})
        self.assertEqual(set(item.db.data['previews']['pi-001']), set(summary['previews']))
        self.assertLess(len(json.dumps(summary).encode()), 1_500)

    def test_late_analysis_does_not_become_latest(self):
        item = publisher()
        for index in range(1, 5):
            publish(item, f'a{index}', index*1000)
        publish(item, 'atrasada', 2500)  # reenvio da fila com horário antigo
        summary = item.db.data['resumo']['pi-001']
        self.assertEqual(summary['ultima']['id'], 'a4')
        self.assertEqual(set(summary['previews']), {'atrasada', 'a2', 'a3', 'a4'})
        publish(item, 'velha', 10)  # mais antiga que todas: nem entra nas prévias
        self.assertNotIn('velha', item.db.data['previews']['pi-001'])
        self.assertEqual(item.db.data['resumo']['pi-001']['ultima']['id'], 'a4')

    def test_reconcile_with_shallow_read(self):
        item = publisher()
        for index in range(1, 5):
            publish(item, f'a{index}', index*1000)
        extra = copy.deepcopy(item.db.data['previews']['pi-001']['a1'])
        item.db.data['previews']['pi-001'].update(sobra1=extra, sobra2=extra)  # restos da versão com transação
        item.db.log.clear()
        self.assertEqual(item.reconcile_previews('pi-001'), dict(removidas=2, resumo='existente'))
        self.assertEqual(set(item.db.data['previews']['pi-001']), {'a1', 'a2', 'a3', 'a4'})
        previews_reads = [entry for entry in item.db.log if entry[0] == 'get' and entry[1] == 'previews/pi-001']
        self.assertTrue(all(size < 200 for _, _, size in previews_reads))  # só as chaves

    def test_reconcile_creates_missing_summary(self):
        item = publisher()
        for index in range(1, 7):
            publish(item, f'a{index}', index*1000)
        del item.db.data['resumo']
        item.db.data['previews']['pi-001']['a1'] = dict(item.db.data['previews']['pi-001']['a6'], timestamp_ms=1000)
        self.assertEqual(item.reconcile_previews('pi-001')['resumo'], 'criado')
        summary = item.db.data['resumo']['pi-001']
        self.assertEqual(summary['ultima']['id'], 'a6')
        self.assertEqual(set(summary['previews']), {'a3', 'a4', 'a5', 'a6'})
        self.assertNotIn('a1', item.db.data['previews']['pi-001'])
        self.assertEqual(publisher().reconcile_previews('pi-001'), dict(removidas=0, resumo='ausente'))


if __name__ == '__main__':
    unittest.main()
