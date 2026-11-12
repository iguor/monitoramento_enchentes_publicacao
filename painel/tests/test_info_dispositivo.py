"""Informações do Dispositivo: hora (horario_confiavel) e tensão (get_throttled) vindas do heartbeat."""
import unittest

from test_alertas_email import app_firebase, cliente_mock


class InformacoesDispositivoTests(unittest.TestCase):
    BEAT = dict(device_id='pi-001', interval_seconds=120, critical_level_cm=50.0, hysteresis_cm=5.0, pending=0,
                sampled_at='2026-11-11T02:00:00+00:00', source_mode='camera', cpu_c=36.0)

    def test_tensao_e_hora(self):
        for extra, esperado, aviso in (
                (dict(throttled=0, tensao_baixa_agora=False, tensao_baixa_desde_boot=False, horario_confiavel=True), 'Normal', None),
                (dict(throttled=0x50000, tensao_baixa_agora=False, tensao_baixa_desde_boot=True), 'Normal (houve queda)', 'Houve tensão baixa'),
                (dict(throttled=0x50005, tensao_baixa_agora=True, tensao_baixa_desde_boot=True, horario_confiavel=False), 'Baixa agora', 'Relógio'),
                ({}, 'Não informada', None)):
            app = app_firebase(self, cliente_mock(dict(self.BEAT, **extra)), 'Informações do Dispositivo')
            self.assertFalse(app.exception)
            metricas = {m.label: m.value for m in app.metric}
            self.assertEqual(metricas['Alimentação (tensão)'], esperado)
            if aviso:
                self.assertTrue(any(aviso in w.value for w in app.warning), [w.value for w in app.warning])


if __name__ == '__main__':
    unittest.main()
