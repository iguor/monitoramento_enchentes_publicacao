import unittest
from datetime import datetime
from ui.components import timestamp


class TimestampTests(unittest.TestCase):
    def test_iso_text_from_firebase_logs(self):
        self.assertEqual(timestamp("2026-10-10T21:58:25+00:00"), "10/10/2026 18:58:25")

    def test_text_without_zone_is_utc(self):
        self.assertEqual(timestamp("2026-10-10T21:58:25"), "10/10/2026 18:58:25")

    def test_datetime_without_zone_is_utc(self):
        self.assertEqual(timestamp(datetime(2026, 10, 10, 21, 58, 25)), "10/10/2026 18:58:25")

    def test_missing_value_is_empty(self):
        self.assertEqual(timestamp(None), "")
        self.assertEqual(timestamp(float("nan")), "")


if __name__ == "__main__":
    unittest.main()
