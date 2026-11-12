"""Hora no boot (espera só na primeira captura, até 90 s) e get_throttled no heartbeat."""
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import energia
import relogio
from heartbeat import Heartbeat
from test_scheduler import FakeStop


class RelogioTests(unittest.TestCase):
    def test_marca_do_timesyncd_ou_timedatectl(self):
        with tempfile.TemporaryDirectory() as tmp:
            marca = Path(tmp)/'synchronized'
            nao = Mock(return_value=Mock(stdout='no\n'))
            self.assertIs(relogio.sincronizado(marca, nao), False)
            self.assertIs(relogio.sincronizado(marca, Mock(return_value=Mock(stdout='yes\n'))), True)
            self.assertIsNone(relogio.sincronizado(marca, Mock(side_effect=FileNotFoundError('timedatectl'))))
            self.assertIsNone(relogio.sincronizado(marca, Mock(side_effect=subprocess.TimeoutExpired('t', 2))))
            marca.touch()
            self.assertIs(relogio.sincronizado(marca, nao), True)
            nao.assert_called()   # só nas consultas antes de a marca existir

    def test_espera_ate_o_acerto(self):
        stop = FakeStop()
        self.assertEqual(relogio.aguardar(stop, consultar=lambda: stop.now >= 38, monotonico=lambda: stop.now), (True, 38.0))

    def test_desiste_em_90_s(self):
        stop = FakeStop()
        self.assertEqual(relogio.aguardar(stop, consultar=lambda: False, monotonico=lambda: stop.now), (False, 90.0))

    def test_sem_como_saber_nao_espera(self):
        stop = FakeStop()
        self.assertEqual(relogio.aguardar(stop, consultar=lambda: None, monotonico=lambda: stop.now), (None, 0.0))

    def test_parada_interrompe_a_espera(self):
        stop = FakeStop(stop_at=10)
        estado, esperou = relogio.aguardar(stop, consultar=lambda: False, monotonico=lambda: stop.now)
        self.assertFalse(estado)
        self.assertLessEqual(esperou, 10)


class PrimeiraCapturaTests(unittest.TestCase):
    """A espera só antecede a primeira captura; depois a agenda continua de 120 em 120 s."""

    def ciclos(self, pronto_em, modo='camera', cycles=3):
        from main import run_cycles
        clock = FakeStop()
        starts, confiavel = [], []

        def collect(cfg, store):
            starts.append(clock.now)
            confiavel.append(clock.now >= pronto_em)
            clock.now += 13
            if len(starts) >= cycles:
                clock.set()
            return None, False
        real = relogio.aguardar
        with patch('main.retention_check'), patch('main.time.monotonic', side_effect=lambda: clock.now), \
                patch('main.reload_controls'), patch('main.synchronize', return_value=0), patch('main.collect', side_effect=collect), \
                patch('main.relogio.aguardar', side_effect=lambda stop: real(stop, consultar=lambda: clock.now >= pronto_em,
                                                                              monotonico=lambda: clock.now)), \
                self.assertLogs(level='INFO') as logs:
            run_cycles({'interval_seconds': 120, 'source_mode': modo}, Mock(), None, None, clock)
        return starts, logs.output

    def test_acerto_aos_38_s(self):
        starts, logs = self.ciclos(38)
        self.assertEqual(starts, [38, 158, 278])
        self.assertTrue(any('sincronizado depois de 38 s' in l for l in logs))
        self.assertTrue(any('atraso 0.0 s' in l for l in logs))   # a espera não conta como atraso

    def test_sem_internet_captura_aos_90_s_e_avisa(self):
        starts, logs = self.ciclos(10**9)
        self.assertEqual(starts, [90, 210, 330])
        self.assertTrue(any('horario_confiavel=false' in l for l in logs))

    def test_relogio_ja_certo_nao_espera(self):
        self.assertEqual(self.ciclos(0)[0], [0, 120, 240])

    def test_modo_sintetico_nao_espera(self):
        self.assertEqual(self.ciclos(10**9, modo='synthetic')[0], [0, 120, 240])


class TensaoTests(unittest.TestCase):
    def test_leitura_e_bits(self):
        saida = lambda texto: Mock(return_value=Mock(stdout=texto))
        self.assertEqual(energia.ler(saida('throttled=0x50005\n')), 0x50005)
        self.assertEqual(energia.ler(saida('throttled=0x0\n')), 0)
        self.assertIsNone(energia.ler(saida('erro')))
        self.assertIsNone(energia.ler(Mock(side_effect=FileNotFoundError('vcgencmd'))))
        self.assertEqual(energia.campos(0x50005), dict(throttled=0x50005, tensao_baixa_agora=True, tensao_baixa_desde_boot=True))
        self.assertEqual(energia.campos(0x50000), dict(throttled=0x50000, tensao_baixa_agora=False, tensao_baixa_desde_boot=True))
        self.assertEqual(energia.campos(None), {})

    def test_heartbeat_le_a_tensao_no_maximo_a_cada_60_s(self):
        agora = [0.0]
        leitor = Mock(side_effect=[0, 0x50005])
        beat = Heartbeat('token', ler_tensao=leitor, hora_sincronizada=lambda: False, monotonico=lambda: agora[0])
        self.assertEqual(beat.system_fields(), dict(throttled=0, tensao_baixa_agora=False, tensao_baixa_desde_boot=False,
                                                    horario_confiavel=False))
        agora[0] = 30
        self.assertEqual(beat.system_fields()['throttled'], 0)
        agora[0] = 61
        self.assertTrue(beat.system_fields()['tensao_baixa_agora'])
        self.assertEqual(leitor.call_count, 2)

    def test_sem_vcgencmd_nem_relogio_campos_ausentes(self):
        beat = Heartbeat('token', ler_tensao=lambda: None, hora_sincronizada=lambda: None)
        self.assertEqual(beat.system_fields(), {})


if __name__ == '__main__':
    unittest.main()
