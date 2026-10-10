import threading
import unittest
from unittest.mock import Mock
from services.login_attempt import authenticate, current_user


class LoginDeadlineTests(unittest.TestCase):
    def test_timeout_cleans_late_session_and_blocks_duplicate_attempt(self):
        release = threading.Event()
        backend = Mock(spec=['authenticate', 'logout'])
        backend.authenticate.side_effect = lambda *_: (release.wait(2) and {'token': 'late'})
        try:
            with self.assertRaises(TimeoutError):
                authenticate(backend, 'email', 'password', timeout=.01)
            with self.assertRaises(TimeoutError):
                authenticate(backend, 'email', 'password', timeout=.01)
            backend.authenticate.assert_called_once()
        finally:
            release.set()
            backend._login_worker.join(2)
        backend.logout.assert_called_once_with('late')

    def test_failure_never_creates_authenticated_result(self):
        backend = Mock(spec=['authenticate', 'logout'])
        backend.authenticate.return_value = None
        self.assertIsNone(authenticate(backend, 'email', 'wrong'))
        backend.authenticate.side_effect = ConnectionError('offline')
        with self.assertRaises(ConnectionError):
            authenticate(backend, 'email', 'password')

    def test_session_verification_also_has_deadline(self):
        release = threading.Event()
        backend = Mock(spec=['current_user'])
        backend.current_user.side_effect = lambda *_: release.wait(2)
        try:
            with self.assertRaises(TimeoutError):
                current_user(backend, 'token', timeout=.01)
        finally:
            release.set()
            backend._login_worker.join(2)
