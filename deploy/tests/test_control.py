import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import controle

class ControlTests(unittest.TestCase):
    def test_backup_requires_known_inactive_services(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); (root/"deploy").mkdir(); (root/"deploy/backup.py").write_text("")
            with patch.object(controle,"ROOT",root), patch.object(controle,"execute",return_value=0) as execute:
                for states in ({},{s:"active" for s in controle.SERVICES},{s:"failed" for s in controle.SERVICES}):
                    with patch.object(controle,"show_status",return_value=states): controle.backup_action()
                execute.assert_not_called()
                with patch.object(controle,"show_status",return_value={s:"inactive" for s in controle.SERVICES}): controle.backup_action()
                self.assertEqual(execute.call_count,1)
                self.assertIn("--root",execute.call_args.args[0])

    def test_verify_without_stopping_services(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); (root/"deploy").mkdir(); (root/"deploy/backup.py").write_text("")
            folder=root/"runtime/backups"; folder.mkdir(parents=True)
            archive=folder/"enchentes-test.zip"; archive.write_bytes(b"test")
            with patch.object(controle,"ROOT",root),patch.object(controle,"execute",return_value=0) as execute,patch.object(controle,"show_status") as status:
                controle.backup_action(verify=True)
                status.assert_not_called()
                self.assertEqual(execute.call_args.args[0][-2:],["--verify",str(archive)])
