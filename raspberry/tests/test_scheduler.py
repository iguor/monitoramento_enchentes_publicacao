import unittest
from unittest.mock import patch, Mock
from main import wait_for_collection

class Clock:
    def __init__(self): self.now=0
    def is_set(self): return False
    def wait(self, seconds): self.now+=seconds

class SchedulerTests(unittest.TestCase):
    def test_sync_during_600_second_wait(self):
        clock=Clock(); calls=[]
        def send(*args,**kwargs): calls.append(clock.now); return 1
        with patch("main.retention_check"), patch("main.time.monotonic",side_effect=lambda:clock.now), patch("main.reload_controls"), patch("main.synchronize",side_effect=send), patch("main.collect") as collect:
            wait_for_collection({"interval_seconds":600},Mock(),None,None,clock)
        self.assertEqual(calls[0],15)
        self.assertEqual(calls[-1],585)
        self.assertEqual(len(calls),39)
        self.assertEqual(clock.now,600)
        collect.assert_not_called()

    def test_interval_change_is_applied(self):
        clock=Clock(); config={"interval_seconds":600}
        def reload(*args):
            if clock.now>=20: config["interval_seconds"]=30
        with patch("main.retention_check"), patch("main.time.monotonic",side_effect=lambda:clock.now), patch("main.reload_controls",side_effect=reload), patch("main.synchronize",return_value=0):
            wait_for_collection(config,Mock(),None,None,clock)
        self.assertEqual(clock.now,30)


class FakeStop:
    """Relógio falso que também faz o papel do threading.Event de parada."""
    def __init__(self, stop_at=None):
        self.now, self.stopped, self.stop_at = 0.0, False, stop_at

    def is_set(self):
        return self.stopped

    def set(self):
        self.stopped = True

    def wait(self, seconds):
        self.now += seconds
        if self.stop_at is not None and self.now >= self.stop_at:
            self.stopped = True
        return self.stopped


class StartToStartTests(unittest.TestCase):
    """Agenda de início a início (TC1: 120 s), com relógio monotônico falso."""
    def run_cycles(self, durations, cycles=4, interval=120, sync=None, reload=None, fail=False, stop_at=None, once=False):
        from main import run_cycles
        clock = FakeStop(stop_at)
        config = {"interval_seconds": interval}
        starts = []
        def collect(cfg, store):
            starts.append(clock.now)
            clock.now += durations[min(len(starts), len(durations)) - 1]
            if len(starts) >= cycles:
                clock.set()
            if fail:
                raise OSError("câmera indisponível")
            return None, False
        sync = sync or (lambda *a, **k: 0)
        with patch("main.retention_check"), patch("main.time.monotonic", side_effect=lambda: clock.now), \
             patch("main.reload_controls", side_effect=lambda *a: reload(clock, config) if reload else None), \
             patch("main.synchronize", side_effect=lambda *a, **k: sync(clock, k["budget_seconds"])), \
             patch("main.collect", side_effect=collect), self.assertLogs(level="INFO") as logs:
            result = run_cycles(config, Mock(), None, None, clock, once=once)
        return starts, logs.output, clock, config, result

    def test_ciclo_de_13_s_comeca_a_cada_120_s(self):
        starts, logs, *_ = self.run_cycles([13])
        self.assertEqual(starts, [0, 120, 240, 360])
        self.assertTrue(any("Ciclo | duração 13.0 s | atraso 0.0 s | intervalo 120 s | próximo em 107.0 s" in line for line in logs))

    def test_ciclo_de_130_s_proximo_imediato_sem_rajada(self):
        starts, logs, *_ = self.run_cycles([130], cycles=3)
        self.assertEqual(starts, [0, 130, 260])  # uma captura por início, nenhuma recuperada
        self.assertEqual(sum("passou do intervalo de 120 s" in line for line in logs), 3)  # os 3 ciclos passaram

    def test_ciclo_longo_seguido_de_curto_volta_a_120_s(self):
        starts, *_ = self.run_cycles([130, 13, 13], cycles=3)
        self.assertEqual(starts, [0, 130, 250])

    def test_sincronizacao_longa_nao_atrasa_a_captura(self):
        budgets = []
        def sync(clock, budget):
            budgets.append((clock.now, budget))
            clock.now += budget  # consome todo o orçamento recebido
            return 0
        starts, *_ = self.run_cycles([13, 118, 13], cycles=3, sync=sync)
        self.assertEqual(starts, [0, 120, 240])
        for moment, budget in budgets:
            next_start = max(s for s in [0, 120, 240] if s <= moment) + 120
            self.assertLessEqual(moment + budget, next_start)
        self.assertIn((238, 2), budgets)  # ciclo de 118 s: só 2 s de orçamento, até o próximo início

    def test_reducao_do_intervalo_vale_na_espera(self):
        def reload(clock, config):
            if clock.now >= 50:
                config["interval_seconds"] = 60
        starts, *_ = self.run_cycles([13], cycles=3, reload=reload)
        self.assertEqual(starts, [0, 60, 120])

    def test_aumento_do_intervalo_vale_na_espera(self):
        def reload(clock, config):
            if clock.now >= 50:
                config["interval_seconds"] = 300
        starts, *_ = self.run_cycles([13], cycles=2, reload=reload)
        self.assertEqual(starts, [0, 300])

    def test_parada_durante_a_espera(self):
        starts, _, clock, *_ = self.run_cycles([13], cycles=99, stop_at=50)
        self.assertEqual(starts, [0])
        self.assertLessEqual(clock.now, 52)

    def test_ciclo_com_falha_respeita_a_agenda(self):
        starts, logs, _, config, result = self.run_cycles([0.1], cycles=3, fail=True)
        self.assertEqual(starts, [0, 120, 240])  # sem laço rápido de tentativas
        self.assertEqual(config["_last_error"], "câmera indisponível")
        self.assertTrue(any("Ciclo com falha" in line for line in logs))
        self.assertEqual(result, 0)

    def test_modo_once(self):
        self.assertEqual(self.run_cycles([13], once=True, fail=True)[4], 1)
        starts, *_, result = self.run_cycles([13], once=True)
        self.assertEqual((starts, result), ([0], 0))
