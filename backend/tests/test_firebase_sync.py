import base64
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT/'backend'))
from server import create_server, connection
from firebase_sync import synchronize, status, prepare, Publisher


class FirebaseQueueTests(unittest.TestCase):
    def test_analysis_preview_keeps_only_latest_four(self):
        # Prévias por set na própria chave + resumo (sem transação no nó inteiro).
        from io import BytesIO
        from PIL import Image
        from test_preview_summary import FakeDB
        buffer=BytesIO();Image.new('RGB',(256,256),(35,155,235)).save(buffer,format='PNG')
        image=base64.b64encode(buffer.getvalue()).decode()
        publisher=Publisher.__new__(Publisher)
        publisher.db=FakeDB();publisher.bucket=None;publisher.app='app'
        for index in (4,1,3,2,5,0):
            publisher.publish_analysis(dict(device_id='pi-001',id=str(index),timestamp_ms=index),
                                       dict(image_base64=image,mask_base64=image,overlay_base64=image))
        current=publisher.db.data['previews']['pi-001']
        self.assertEqual(set(current),{'2','3','4','5'})
        actual=Image.open(BytesIO(base64.b64decode(current['5']['mask_base64']))).convert('RGB')
        expected=Image.open(BytesIO(buffer.getvalue())).convert('RGB')
        self.assertEqual(actual.tobytes(),expected.tobytes())
        self.assertEqual(publisher.db.data['analises']['pi-001']['0']['images_location'],'rtdb_preview')
        self.assertEqual(publisher.db.data['resumo']['pi-001']['ultima']['id'],'5')

    def test_cloud_controls_apply_and_heartbeat_keeps_updating(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config = root/'config.json'
            config.write_text(json.dumps(dict(device_id='pi-001',interval_seconds=120,critical_level_cm=270,
                                             hysteresis_cm=10,scenario='normal',runtime_dir='runtime')))
            database = root/'api.sqlite3'
            server = create_server(database,0,config)
            server.server_close()
            prepare(database)
            with connection(database) as db:
                db.execute('INSERT INTO heartbeats VALUES (?,?,?)',('pi-001',datetime.now(timezone.utc).isoformat(),json.dumps({'pending':3})))
            reference=Mock()
            saved={}
            def transaction(callback):
                result=callback(saved.get('config'))
                saved['config']=result
                return result
            reference.transaction.side_effect=transaction
            publisher=Publisher.__new__(Publisher)
            publisher.app='app'
            publisher.db=Mock()
            publisher.db.reference.return_value=reference
            publisher.controls(database,config)
            publisher.controls(database,config)
            self.assertEqual(reference.set.call_count,2)
            saved['config'].update(interval_seconds=20,revision='new-revision')
            publisher.controls(database,config)
            self.assertEqual(json.loads(config.read_text())['interval_seconds'],20)

    def test_retry_and_idempotence_without_exporting_synthetic_data(self):
        with tempfile.TemporaryDirectory() as tmp:
            database = Path(tmp)/'api.sqlite3'
            server = create_server(database, 0)
            server.server_close()
            with connection(database) as db:
                for identifier, source in [('ia-1','ia'),('generated','synthetic')]:
                    data = dict(id=identifier, device_id='pi-001', source=source)
                    db.execute('INSERT INTO received VALUES (?,?,?,?,?)', ('pi-001', identifier, json.dumps(data), 'hash', b'png'))
            publisher = Mock()
            publisher.publish.side_effect = ConnectionError('offline')
            self.assertEqual(synchronize(database,publisher), 0)
            self.assertEqual(status(database)['pending'], 1)
            publisher.publish.side_effect = None
            self.assertEqual(synchronize(database,publisher), 1)
            self.assertEqual(synchronize(database,publisher), 0)
            self.assertEqual(status(database)['sent'], 1)
            self.assertEqual(publisher.publish.call_count, 2)

    def test_private_images_and_atomic_paths(self):
        publisher = Publisher.__new__(Publisher)
        publisher.db = Mock()
        publisher.bucket = Mock()
        publisher.bucket.name = 'iarah-test.appspot.com'
        publisher.app = 'app'
        metadata = dict(id='reading', device_id='pi-001', timestamp=datetime.now(timezone.utc).isoformat(),
                        nivel_cm=280, critical_level_cm=270, alert_triggered=True, source='ia',
                        mask_base64=base64.b64encode(b'mask').decode(), image_base64='not-for-rtdb')
        publisher.publish(metadata,b'image')
        updates = publisher.db.reference.return_value.update.call_args.args[0]
        record = updates['medicoes/pi-001/reading']
        self.assertNotIn('mask_base64',record)
        self.assertNotIn('image_base64',record)
        self.assertEqual(record['nivel_m'],2.8)
        self.assertEqual(record['metadados']['id_medicao'], 'reading')
        self.assertIsNone(record['metadados']['temperatura_cpu'])
        self.assertEqual(record['imagem_url'], 'https://storage.googleapis.com/iarah-test.appspot.com/imagens/pi-001/reading.png')
        self.assertEqual(updates['alertas/pi-001/reading']['timestamp_alerta'], metadata['timestamp'])
        self.assertEqual(record['images_location'],'firebase_storage')
        self.assertEqual(updates['alertas/pi-001/reading']['notificacao_status'],'nao_configurada')
        publisher.bucket.blob.assert_any_call('imagens/pi-001/reading.png')
        publisher.bucket.blob.assert_any_call('imagens/pi-001/reading-mask.png')
        publisher.bucket.blob.return_value.make_public.assert_not_called()

    def test_without_bucket_keeps_local_images(self):
        publisher = Publisher.__new__(Publisher)
        publisher.db,publisher.app,publisher.bucket = Mock(),'app',None
        publisher.publish(dict(id='reading',device_id='pi-001',timestamp=datetime.now(timezone.utc).isoformat(),
                               nivel_cm=10,critical_level_cm=270,alert_triggered=False),b'image')
        record = publisher.db.reference.return_value.update.call_args.args[0]['medicoes/pi-001/reading']
        self.assertEqual(record['images_location'],'local_api')
