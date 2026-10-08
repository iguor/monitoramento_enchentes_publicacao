import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
from configuration import load_config
from main import collect
from storage import Storage

class CollectorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.config = dict(device_id="test", scenario="subida", critical_level_cm=270,
                           hysteresis_cm=10, runtime_dir=self.root, interval_seconds=120)
        self.store = Storage(self.root / "test.sqlite3")
        self.addCleanup(lambda: self.store.close())

    def test_persistence_and_alert_rearm(self):
        results = [collect(self.config, self.store) for _ in range(6)]
        self.assertEqual([r[0]["nivel_cm"] for r in results], [120,180,240,275,290,280])
        self.assertEqual(sum(r[1] for r in results), 1)
        self.store.close()
        self.store = Storage(self.root / "test.sqlite3")
        self.assertEqual(self.store.state("test"), (6,1))
        for _ in range(6): collect(self.config, self.store)
        self.assertEqual(self.store.summary(), dict(medicoes=12,alertas=2,envios_pendentes=12))
        for reading, _ in results:
            self.assertEqual(reading["source"], "synthetic")
            self.assertTrue((self.root / reading["image_path"]).is_file())

    def test_database_failure_removes_image(self):
        with patch.object(self.store, "save", side_effect=sqlite3.OperationalError("test")):
            with self.assertRaises(sqlite3.OperationalError): collect(self.config, self.store)
        self.assertEqual(list((self.root / "images").iterdir()), [])
        self.assertEqual(self.store.state("test"), (0,0))

    def test_invalid_config_and_relative_path(self):
        data = dict(self.config, runtime_dir="runtime")
        path = self.root / "config.json"
        path.write_text(json.dumps(data))
        self.assertEqual(load_config(path)["runtime_dir"], self.root / "runtime")
        for field, value in [("interval_seconds",0),("critical_level_cm",float("nan")),("scenario","camera"),("hysteresis_cm",300)]:
            path.write_text(json.dumps(dict(data, **{field:value})))
            with self.assertRaises(ValueError): load_config(path)
