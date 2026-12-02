import datetime as dt
import unittest

import srum_reader


class SrumReaderHelperTests(unittest.TestCase):
    def test_ole_datetime_matches_srumecmd(self):
        # Raw TimeStamp of AppResourceUseInfo row 1 in a Windows 11 SRUDB.dat; SrumECmd
        # printed this row as 2024-11-02 04:45:00 (UTC).
        self.assertEqual(srum_reader.ole_datetime(4676499782185080149), dt.datetime(2024, 11, 2, 4, 45))

    def test_sid_string(self):
        local_system = bytes([1, 1, 0, 0, 0, 0, 0, 5]) + (18).to_bytes(4, 'little')
        self.assertEqual(srum_reader.sid_string(local_system), 'S-1-5-18')
        user = bytes([1, 5, 0, 0, 0, 0, 0, 5]) + b''.join(
            v.to_bytes(4, 'little') for v in (21, 1111, 2222, 3333, 1001))
        self.assertEqual(srum_reader.sid_string(user), 'S-1-5-21-1111-2222-3333-1001')


class SrumMatchingModeTests(unittest.TestCase):
    """Legacy ±1 min match and the interval-based note, on a tiny synthetic SRUM table."""

    @classmethod
    def setUpClass(cls):
        import pandas as pd
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])
        from app_table import AppTableWidget
        cls.widget = AppTableWidget()
        cls.widget.csv_data = pd.DataFrame({  # UTC write times; captures below are KST (UTC+9)
            'Timestamp': ['2024-12-20 05:00:00', '2024-12-20 07:38:00', '2024-12-20 07:38:00'],
            'ExeInfo': [r'\Device\HarddiskVolume3\Apps\tool.exe', r'\Device\HarddiskVolume3\Apps\tool.exe',
                        r'\Device\HarddiskVolume3\Apps\other.exe'],
            'ForegroundCycleTime': [111, 222, 333]})

    def ask(self, kst):
        import contextlib, io
        with contextlib.redirect_stdout(io.StringIO()):
            return self.widget.get_srum_related_data(r'C:\Apps\tool.exe', kst).split('\n')

    def test_capture_before_next_write(self):
        legacy, interval = self.ask('2024-12-20 16:37:24')  # 07:37 UTC
        self.assertIn('222 CPU cycles', legacy)
        self.assertIn('첫 SRUM 기록 2024-12-20 07:38 UTC (직전 기록 2024-12-20 05:00)', interval)
        self.assertIn('ForegroundCycleTime 222', interval)

    def test_capture_after_last_write_is_out_of_range(self):
        legacy, interval = self.ask('2024-12-20 16:39:24')  # legacy still matches the earlier write
        self.assertIn('222 CPU cycles', legacy)
        self.assertIn('범위 밖', interval)

    def test_same_minute_is_flagged(self):
        _, interval = self.ask('2024-12-20 16:38:30')
        self.assertIn('같은 분', interval)

    def test_no_legacy_match_but_interval_row(self):
        legacy, interval = self.ask('2024-12-20 15:10:00')  # 06:10 UTC, next write 07:38
        self.assertIn('데이터 없음', legacy)
        self.assertIn('ForegroundCycleTime 222', interval)


if __name__ == '__main__':
    unittest.main()
