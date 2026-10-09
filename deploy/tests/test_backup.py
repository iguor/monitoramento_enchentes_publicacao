import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile
from backup import create_backup, verify_backup

class BackupTests(unittest.TestCase):
    def test_backup_contains_pending_images_and_databases(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            local=root/"raspberry/runtime"
            (local/"images").mkdir(parents=True)
            api=root/"backend/runtime"; api.mkdir(parents=True)
            (root/"raspberry/config.json").write_text(json.dumps({"runtime_dir":"runtime"}))
            (api/"control-token.txt").write_text("secret-not-in-backup")
            (local/"images/pending.png").write_bytes(b"pending-image")
            db=sqlite3.connect(local/"monitoramento.sqlite3")
            db.execute("CREATE TABLE readings(image_path TEXT,sync_status TEXT)")
            db.execute("INSERT INTO readings VALUES ('images/pending.png','pending')")
            db.commit(); db.close()
            db=sqlite3.connect(api/"received.sqlite3")
            db.execute("CREATE TABLE received(image BLOB)")
            db.execute("INSERT INTO received VALUES (?)",(b"received-image",)); db.commit(); db.close()
            result=create_backup(root,root/"backups")
            self.assertEqual(verify_backup(result)["pending_images"],1)
            with ZipFile(result) as archive:
                self.assertNotIn("control-token.txt",str(archive.namelist()))
                self.assertEqual(archive.read("collector/images/pending.png"),b"pending-image")
                restored=root/"restored.sqlite3"; restored.write_bytes(archive.read("api.sqlite3"))
            db=sqlite3.connect(restored)
            try: self.assertEqual(db.execute("SELECT image FROM received").fetchone()[0],b"received-image")
            finally: db.close()
            (local/"images/pending.png").unlink()
            with self.assertRaises(ValueError): create_backup(root,root/"backups")
            self.assertEqual(len(list((root/"backups").glob("*.zip"))),1)
            self.assertFalse(list((root/"backups").glob("*.partial")))
