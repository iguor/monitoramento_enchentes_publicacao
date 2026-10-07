import unittest
from pandas.testing import assert_frame_equal
from services.mock_backend import MockBackend

class BackendTests(unittest.TestCase):
    def test_restart_and_refresh_keep_all_data(self):
        a,b = MockBackend(),MockBackend()
        ta,tb = a.open_local_session(),b.open_local_session()
        before = a.measurements(ta,168)
        a.refresh(ta)
        a.open_local_session()
        assert_frame_equal(before,a.measurements(ta,168))
        assert_frame_equal(before,b.measurements(tb,168))
        for method in ("device","settings","recent_images","list_users"):
            self.assertEqual(getattr(a,method)(ta),getattr(b,method)(tb))
        for kind in ("acessos","processamento","alertas"):
            assert_frame_equal(a.logs(ta,kind),b.logs(tb,kind))

    def test_writes_are_blocked_and_reads_are_copies(self):
        b=MockBackend();t=b.open_local_session()
        for action in (lambda:b.save_settings(t,200,300),lambda:b.add_user(t,"X","x@x.com","12345678","ADM"),lambda:b.delete_user(t,"visitor-001")):
            with self.assertRaises(ValueError):action()
        settings=b.settings(t);settings["critical_level_cm"]=999
        self.assertEqual(b.settings(t)["critical_level_cm"],270)
        users=b.list_users(t);users.clear()
        self.assertEqual(len(b.list_users(t)),2)

    def test_fixed_windows(self):
        b=MockBackend();t=b.open_local_session()
        for hours in (6,24,72,168):
            frame=b.measurements(t,hours)
            self.assertEqual(len(frame),hours*30+1)
            self.assertEqual(frame.iloc[-1].timestamp,b.reference_time)
        with self.assertRaises(ValueError):b.measurements(t,1)
