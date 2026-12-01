"""Galeria: consulta por período com paginação e a página no painel (AppTest)."""
import base64
from datetime import date, datetime, time, timedelta, timezone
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
from services.firebase_client import FirebaseClient
from ui.periodo import BRASILIA


class FakeQuery:
    """Imita o RTDB: ordena por filho ou valor, filtra por start_at/end_at e corta com limit_to_last."""
    def __init__(self, data, calls):
        self.data, self.calls = data, calls
        self.key, self.start, self.end, self.limit = None, None, None, None

    def order_by_child(self, key):
        self.key = key
        return self

    def order_by_value(self):
        self.key = '.value'
        return self

    def start_at(self, value):
        self.start = value
        return self

    def end_at(self, value):
        self.end = value
        return self

    def limit_to_last(self, n):
        self.limit = n
        return self

    def get(self):
        value = (lambda v: v) if self.key == '.value' else (lambda v: v[self.key])
        rows = sorted(((k, v) for k, v in self.data.items()
                       if (self.start is None or value(v) >= self.start) and (self.end is None or value(v) <= self.end)),
                      key=lambda kv: (value(kv[1]), kv[0]))
        if self.limit:
            rows = rows[-self.limit:]
        self.calls.append(dict(key=self.key, start=self.start, end=self.end, limit=self.limit, returned=len(rows)))
        return dict(rows)


def fake_client(gallery):
    calls = []
    client = FirebaseClient.__new__(FirebaseClient)
    client.device = 'pi-001'
    client.token = 'token'
    client.backend = Mock()
    times = {k: v['timestamp_ms'] for k, v in gallery.items()}
    client.backend.db.reference.side_effect = lambda path, app=None: FakeQuery(
        gallery if path.startswith('galeria/') else times, calls)
    return client, calls


def thumbnail():
    buffer = BytesIO()
    Image.new('RGB', (320, 240), (35, 155, 235)).save(buffer, format='JPEG', quality=70)
    return base64.b64encode(buffer.getvalue()).decode()


def items(count, start_ms, step_ms=120_000):
    return {f'id{i:03d}': dict(timestamp_ms=start_ms + i*step_ms, thumbnail_base64='x', water_fraction=.3)
            for i in range(count)}


class GalleryQueryTests(unittest.TestCase):
    def test_pagination_covers_period_without_overlap(self):
        start, end = 1_000_000, 1_000_000 + 59*120_000
        data = items(60, start)
        data.update({'antes': dict(timestamp_ms=start-1, thumbnail_base64='x'),
                     'depois': dict(timestamp_ms=end+1, thumbnail_base64='x')})
        client, calls = fake_client(data)
        self.assertEqual(client.gallery_count(start, end), 60)
        seen, before, sizes = [], None, []
        while True:
            page = client.gallery_page(start, end, before)
            sizes.append(len(page['items']))
            seen += [item['id'] for item in page['items']]
            timestamps = [item['timestamp_ms'] for item in page['items']]
            self.assertEqual(timestamps, sorted(timestamps, reverse=True))  # mais nova primeiro
            before = page['next_before']
            if before is None:
                break
        self.assertEqual(sizes, [24, 24, 12])
        self.assertEqual(len(seen), len(set(seen)))
        self.assertEqual(set(seen), {f'id{i:03d}' for i in range(60)})
        gallery_calls = [c for c in calls if c['key'] == 'timestamp_ms']
        self.assertTrue(all(c['limit'] == 25 and c['returned'] <= 25 for c in gallery_calls))  # só a página atual (+1)

    def test_empty_period_and_exact_page(self):
        client, _ = fake_client(items(24, 5_000))
        page = client.gallery_page(5_000, 5_000 + 23*120_000)
        self.assertEqual((len(page['items']), page['next_before']), (24, None))
        self.assertEqual(client.gallery_page(0, 4_999)['items'], [])



def ms(moment):
    return int(moment.timestamp()*1000)


class GalleryPageTests(unittest.TestCase):
    def open(self, email='adm@demo.com', password='Adm@12345', total=30, extra=None):
        # Relógio do componente fixo ao meio-dia de hoje (longe da virada do dia) e ajustável no teste.
        self.now = datetime.combine(datetime.now(BRASILIA).date(), time(12, 0), BRASILIA)
        clock = patch('ui.periodo.agora', side_effect=lambda: self.now)
        clock.start()
        self.addCleanup(clock.stop)
        now_ms = ms(self.now) - 60_000
        data = {f'img{i:02d}': dict(timestamp_ms=now_ms - i*1000, thumbnail_base64=thumbnail(), water_fraction=.25,
                                    model_name='unet_iarah_resnet_final.tflite', model_sha256='9f70282ac01183f0',
                                    imagem_inadequada=(i == 0), motivo='escura' if i == 0 else '', source_name='Webcam USB Logitech C270')
                for i in range(total)}
        data.update(extra or {})
        real, _ = fake_client(data)
        client = Mock(endpoint='firebase://unit', device='pi-001', GALLERY_PAGE=24)
        client.gallery_count.side_effect = lambda s, e: real.gallery_count(s, e)
        client.gallery_page.side_effect = lambda s, e, b=None: real.gallery_page(s, e, b)
        client.original_path.side_effect = real.original_path
        client.originals_available = False
        client.analyses.return_value = []
        client.readings.return_value = dict(readings=[])
        client.heartbeat.return_value = dict(heartbeat=None, active=False)
        self.client = client
        env = {'MONITORAMENTO_AUTH': 'firebase', 'MONITORAMENTO_FONTE': 'firebase'}
        self.patches = [patch.dict(os.environ, env), patch('services.firebase_backend.FirebaseBackend', return_value=MockBackend(generate_data=False)),
                        patch('services.firebase_client.FirebaseClient', return_value=client)]
        for item in self.patches:
            item.start()
            self.addCleanup(item.stop)
        app = AppTest.from_file(str(ROOT/'app.py'), default_timeout=30).run()
        app.text_input[0].set_value(email)
        app.text_input[1].set_value(password)
        app.button[0].click().run()
        app.sidebar.radio[0].set_value('Galeria').run()
        self.assertFalse(app.exception)
        return app

    def test_grid_details_and_next_page(self):
        app = self.open()
        metrics = {m.label: m.value for m in app.metric}
        self.assertEqual(metrics['Imagens no período'], '30')
        self.assertEqual(metrics['Página'], '1 de 2')
        first_page = len(app.get('image'))
        self.assertGreaterEqual(first_page, 24)
        downloads = self.client.gallery_page.call_count
        next(b for b in app.button if b.label == 'Detalhes').click().run()
        self.assertEqual(self.client.gallery_page.call_count, downloads)  # abrir detalhes não baixa de novo
        texts = ' '.join(m.value for m in app.markdown)
        self.assertIn('Água segmentada:** 25.0%', texts)
        self.assertIn('9f70282ac01183f0', texts)
        self.assertTrue(any('imagem inadequada (escura)' in w.value for w in app.warning))
        next(b for b in app.button if b.label == 'Mais antigas ▶').click().run()
        self.assertFalse(app.exception)
        self.assertEqual({m.label: m.value for m in app.metric}['Página'], '2 de 2')
        self.assertEqual(len(app.get('image')), first_page - 18)  # 24 -> 6 miniaturas
        next(b for b in app.button if b.label == '◀ Mais recentes').click().run()
        self.assertEqual({m.label: m.value for m in app.metric}['Página'], '1 de 2')

    def counts(self):
        return [c.args for c in self.client.gallery_count.call_args_list]

    def caption(self, app):
        return next(c.value for c in app.caption if c.value.startswith('Intervalo aplicado'))

    def test_default_today_until_now_and_apply_only_on_submit(self):
        app = self.open()
        today = self.now.date()
        start = datetime.combine(today, time(0, 0), BRASILIA)
        self.assertEqual(self.counts(), [(ms(start), ms(self.now))])  # hoje 00:00 até agora
        self.assertIn(', até agora', self.caption(app))
        app.text_input(key='galeria_periodo_hi').set_value('11:00')
        app.text_input(key='galeria_periodo_hf').set_value('11:30')
        self.assertEqual(len(self.counts()), 1)  # campos alterados, sem Aplicar: nada consultado
        next(b for b in app.button if b.label == 'Aplicar').click().run()
        self.assertFalse(app.exception)
        eleven = datetime.combine(today, time(11, 0), BRASILIA)
        self.assertEqual(self.counts()[-1], (ms(eleven), ms(eleven) + 30*60_000 + 59_999))
        self.assertEqual(len(self.counts()), 2)
        self.assertEqual({m.label: m.value for m in app.metric}['Imagens no período'], '0')
        self.assertTrue(any(i.value == 'Nenhuma captura neste período.' for i in app.info))

    def test_invalid_period_does_not_query(self):
        app = self.open()
        app.text_input(key='galeria_periodo_hi').set_value('13:00')  # meio-dia + 1 h: futuro
        next(b for b in app.button if b.label == 'Aplicar').click().run()
        self.assertTrue(any('O início está no futuro.' in e.value for e in app.error))
        app.text_input(key='galeria_periodo_hi').set_value('10:00')
        app.text_input(key='galeria_periodo_hf').set_value('09:00')
        next(b for b in app.button if b.label == 'Aplicar').click().run()
        self.assertTrue(any('O fim deve ser depois do início.' in e.value for e in app.error))
        # Mais de 7 dias é aceito desde o item 4 (01/12/2026): conta o período inteiro.
        app.date_input(key='galeria_periodo_di').set_value(self.now.date() - timedelta(days=8))
        app.text_input(key='galeria_periodo_hf').set_value('11:00')
        next(b for b in app.button if b.label == 'Aplicar').click().run()
        self.assertFalse(app.error)
        oito = datetime.combine(self.now.date() - timedelta(days=8), time(10, 0), BRASILIA)
        self.assertEqual(self.counts()[-1][0], ms(oito))
        app.date_input(key='galeria_periodo_di').set_value(self.now.date())
        app.text_input(key='galeria_periodo_hf').set_value('24:00')
        next(b for b in app.button if b.label == 'Aplicar').click().run()
        self.assertTrue(any('24:00 não existe' in e.value for e in app.error))
        app.text_input(key='galeria_periodo_hf').set_value('10:60')
        next(b for b in app.button if b.label == 'Aplicar').click().run()
        self.assertTrue(any('minutos vão de 00 a 59' in e.value for e in app.error))
        self.assertEqual(len(self.counts()), 2)  # a consulta inicial e a de 8 dias; os inválidos não consultam
        app.text_input(key='galeria_periodo_hi').set_value('930')  # hora incompleta: recusada
        app.text_input(key='galeria_periodo_hf').set_value('10:15')
        next(b for b in app.button if b.label == 'Aplicar').click().run()
        self.assertTrue(any('Digite a hora completa' in e.value for e in app.error))
        self.assertEqual(len(self.counts()), 2)
        app.text_input(key='galeria_periodo_hi').set_value('0930')  # HHMM completa: aplicada e mostrada como 09:30
        next(b for b in app.button if b.label == 'Aplicar').click().run()
        self.assertEqual(app.text_input(key='galeria_periodo_hi').value, '09:30')
        nine_thirty = ms(datetime.combine(self.now.date(), time(9, 30), BRASILIA))
        self.assertEqual(self.counts()[-1], (nine_thirty, nine_thirty + 45*60_000 + 59_999))

    def test_shortcuts_fill_fields_and_apply(self):
        app = self.open()
        today = self.now.date()
        yesterday = today - timedelta(days=1)
        next(b for b in app.button if b.label == 'Ontem').click().run()
        values = [app.date_input(key='galeria_periodo_di').value, app.text_input(key='galeria_periodo_hi').value,
                  app.date_input(key='galeria_periodo_df').value, app.text_input(key='galeria_periodo_hf').value]
        self.assertEqual(values, [yesterday, '00:00', yesterday, '23:59'])
        # Aplica sem clicar em "Aplicar": ontem 00:00 até 23:59:59,999.
        self.assertEqual(self.counts()[-1], (ms(datetime.combine(yesterday, time(0, 0), BRASILIA)),
                                             ms(datetime.combine(yesterday, time(23, 59), BRASILIA)) + 59_999))
        self.assertNotIn('até agora', self.caption(app))
        self.now += timedelta(minutes=5)
        next(b for b in app.button if b.label == 'Hoje').click().run()
        values = [app.date_input(key='galeria_periodo_di').value, app.text_input(key='galeria_periodo_hi').value,
                  app.date_input(key='galeria_periodo_df').value, app.text_input(key='galeria_periodo_hf').value]
        self.assertEqual(values, [today, '00:00', today, '12:05'])
        self.assertEqual(self.counts()[-1], (ms(datetime.combine(today, time(0, 0), BRASILIA)), ms(self.now)))
        self.assertIn(', até agora', self.caption(app))
        self.assertEqual(len(self.counts()), 3)  # padrão + Ontem + Hoje

    def test_refresh_moves_end_only_when_until_now(self):
        app = self.open()
        start = ms(datetime.combine(self.now.date(), time(0, 0), BRASILIA))
        self.now += timedelta(minutes=30)
        next(b for b in app.button if b.label == 'Atualizar galeria').click().run()
        self.assertEqual(self.counts()[-1], (start, ms(self.now)))  # fim movido para 12:30
        self.assertIn('12:30, até agora', self.caption(app))
        self.assertEqual(app.text_input(key='galeria_periodo_hf').value, '12:30')
        yesterday = self.now.date() - timedelta(days=1)
        next(b for b in app.button if b.label == 'Ontem').click().run()  # atalho já aplica
        closed = (ms(datetime.combine(yesterday, time(0, 0), BRASILIA)), ms(datetime.combine(yesterday, time(23, 59), BRASILIA)) + 59_999)
        self.assertEqual(self.counts()[-1], closed)
        self.now += timedelta(minutes=30)
        calls = len(self.counts())
        next(b for b in app.button if b.label == 'Atualizar galeria').click().run()
        self.assertEqual(len(self.counts()), calls + 1)  # consultou de novo...
        self.assertEqual(self.counts()[-1], closed)       # ...com o mesmo intervalo fechado
        self.assertNotIn('até agora', self.caption(app))

    def test_visitor_sees_gallery(self):
        app = self.open('visitante@demo.com', 'Visita@12345', total=3)
        self.assertIn('Galeria', app.sidebar.radio[0].options)
        self.assertEqual({m.label: m.value for m in app.metric}['Imagens no período'], '3')
        self.assertFalse(any(b.label == 'Mais antigas ▶' for b in app.button))

    def test_home_shows_model(self):
        app = self.open(total=1)
        self.client.heartbeat.return_value = dict(heartbeat=None, active=False)
        self.client.readings.return_value = dict(readings=[])
        self.client.summary.return_value = dict(previews={'a1': 1_762_000_000_000}, ultima=dict(
            id='a1', timestamp_ms=1_762_000_000_000, source_name='Webcam USB Logitech C270', acquisition='camera',
            water_fraction=.36, inference_ms=6100, calibrated=False, reason='', model_name='unet_iarah_resnet_final.tflite',
            model_sha256='9f70282ac01183f0db2fe14307ea94fa7e129286fa1182ddff5310dec988be4f'))
        self.client.analysis_image.return_value = base64.b64decode(thumbnail())
        app.sidebar.radio[0].set_value('Home').run()
        self.assertFalse(app.exception)
        self.assertTrue(any(c.value == 'Modelo: unet_iarah_resnet_final.tflite · 9f70282ac01183f0' for c in app.caption))

    def test_device_page_shows_camera_and_model(self):
        app = self.open()
        self.client.heartbeat.return_value = dict(active=True, received_at=datetime.now(timezone.utc).isoformat(), heartbeat=dict(
            interval_seconds=120, critical_level_cm=270, pending=0, sampled_at=datetime.now(timezone.utc).isoformat(),
            camera_status='offline', camera_failures=3, camera_last_error='câmera não encontrada (camera_model=046d:0825)',
            model='unet_iarah_resnet_final.tflite', model_error='SHA-256 não confere',
            camera_failures_total=5, camera_ultima_falha='2026-11-10T15:14:03+00:00', camera_ultima_falha_erro='Input/output error'))
        app.sidebar.radio[0].set_value('Informações do Dispositivo').run()
        self.assertFalse(app.exception)
        self.assertEqual({m.label: m.value for m in app.metric}['Falhas seguidas da câmera'], '3')
        total = next(c.value for c in app.caption if c.value.startswith('Falhas da câmera desde o início'))
        self.assertIn('5', total)
        self.assertIn('10/11/2026 12:14:03', total)   # horário de Brasília
        self.assertIn('Input/output error', total)
        self.assertTrue(any('câmera não encontrada' in w.value for w in app.warning))
        self.assertTrue(any('unet_iarah_resnet_final.tflite' in c.value for c in app.caption))
        self.assertTrue(any('SHA-256 não confere' in e.value for e in app.error))


if __name__ == '__main__':
    unittest.main()
