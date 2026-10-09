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
