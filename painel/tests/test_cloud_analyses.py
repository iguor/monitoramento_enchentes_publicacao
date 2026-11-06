import base64
from datetime import datetime,timezone
from io import BytesIO
import json
import os
from pathlib import Path
import tempfile
import sys
import unittest
from unittest.mock import Mock,patch
from PIL import Image
from streamlit.testing.v1 import AppTest
from services.mock_backend import MockBackend
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
import analysis_store


def sample():
    buffer=BytesIO(); Image.new('RGB',(256,256),'blue').save(buffer,format='PNG')
    image=base64.b64encode(buffer.getvalue()).decode()
    return dict(id='sample',timestamp=datetime.now(timezone.utc).isoformat(),
                analysis=dict(valid=False,nivel_cm=None,water_fraction=.25,inference_ms=500,
                              model_sha256='a'*64,reason='Calibração ausente'),
                image_base64=image,mask_base64=image,overlay_base64=image)


class CloudAnalysesTests(unittest.TestCase):
    def test_persistent_retry_without_physical_level(self):
        with tempfile.TemporaryDirectory() as tmp:
            database=Path(tmp)/'analyses.sqlite3'
            analysis_store.save(sample(),'project','pi-001','predicao_1.png',database)
            publisher=Mock()
            publisher.publish_analysis.side_effect=ConnectionError('offline')
            self.assertEqual(analysis_store.synchronize('project','pi-001',publisher,database)['pendentes'],1)
            publisher.publish_analysis.side_effect=None
            self.assertEqual(analysis_store.synchronize('project','pi-001',publisher,database)['enviados'],1)
            self.assertEqual(analysis_store.synchronize('project','pi-001',publisher,database)['enviados'],0)
            metadata=publisher.publish_analysis.call_args.args[0]
            self.assertNotIn('nivel_cm',metadata)
            self.assertFalse(metadata['calibrated'])
            self.assertEqual(analysis_store.result('project','pi-001','sample',database)['id'],'sample')

    def test_cloud_pages_display_real_analysis_metadata(self):
        result=sample()
        client=Mock(endpoint='firebase://unit',device='pi-001')
        client.heartbeat.return_value={'heartbeat':None,'active':False}
        client.readings.return_value={'readings':[]}
        client.analyses.return_value=[dict(id=result['id'],source_name='predicao_1.png',timestamp=result['timestamp'],
                                          water_fraction=.25,inference_ms=500,calibrated=False,
                                          model_sha256='a'*64,reason='Calibração ausente')]
        client.alerts.return_value=[]
        client.events.return_value=[]
        client.analysis_image.return_value=base64.b64decode(result['image_base64'])
        client.summary.return_value=dict(ultima=dict(id=result['id'],timestamp=result['timestamp'],timestamp_ms=1_762_000_000_000,
                                                    source_name='predicao_1.png',water_fraction=.25,inference_ms=500,calibrated=False,
                                                    model_sha256='a'*64,reason='Calibração ausente'),previews={result['id']:1_762_000_000_000})
        with patch.dict(os.environ,{'MONITORAMENTO_AUTH':'firebase','MONITORAMENTO_FONTE':'firebase'}),patch('services.firebase_backend.FirebaseBackend',return_value=MockBackend(generate_data=False)),patch('services.firebase_client.FirebaseClient',return_value=client):
            app=AppTest.from_file(str(ROOT/'app.py'),default_timeout=30).run()
            app.text_input[0].set_value('adm@demo.com');app.text_input[1].set_value('Adm@12345')
            app.button[0].click().run()
            for page in ('Home','Dashboard'):
                app.sidebar.radio[0].set_value(page).run()
                self.assertFalse(app.exception)
                self.assertTrue(any(m.value=='Aguardando calibração' for m in app.metric))
            # Logs: alertas, acessos e eventos; a aba de análises (repetia o Dashboard) saiu.
            app.sidebar.radio[0].set_value('Logs').run()
            self.assertFalse(app.exception)
            self.assertEqual([t.label for t in app.tabs],['Alertas','Acessos ao painel','Eventos do sistema'])
