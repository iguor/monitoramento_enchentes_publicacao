import tempfile
import unittest
from pathlib import Path
from datetime import datetime, timezone, timedelta
from storage import Storage
from retention import maintain

class RetentionTests(unittest.TestCase):
    def test_confirmed_only_and_idempotence(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); (root/"images").mkdir()
            store=Storage(root/"test.sqlite3")
            try:
                now=datetime.now(timezone.utc)
                for identifier, days, sent, path in [("old",11,True,"images/old.png"),("pending",20,False,"images/pending.png"),("recent",1,True,"images/recent.png"),("unsafe",20,True,"outside.png")]:
                    (root/path).write_bytes(b"test")
                    store.save(dict(id=identifier,device_id="test",timestamp=(now-timedelta(days=days)).isoformat(),nivel_cm=100,image_path=path,source="synthetic",scenario="normal",critical_level_cm=270),10)
                    if sent: store.mark_sent(identifier)
                preview=maintain(root,store.db,now=now)
                self.assertEqual(preview["candidates"],1)
                self.assertTrue((root/"images/old.png").exists())
                result=maintain(root,store.db,apply=True,now=now)
                self.assertEqual(result["removed"],1)
                self.assertEqual(result["unsafe"],1)
                for path in ["images/pending.png","images/recent.png","outside.png"]: self.assertTrue((root/path).exists())
                self.assertEqual(store.summary()["medicoes"],4)
                self.assertEqual(store.summary()["envios_pendentes"],1)
                self.assertEqual(maintain(root,store.db,apply=True,now=now)["removed"],0)
            finally: store.close()
