from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from hx711_host.protocol import UINT32_MAX
from hx711_host.sampling import SamplingStats, read_csv_quality


class SamplingTests(TestCase):
    def test_statistics_count_wrap_duplicates_gaps_and_new_segments(self):
        quality = SamplingStats()
        for timestamp, segment in ((UINT32_MAX - 12, 1), (0, 1), (12, 1), (12, 1), (62, 1), (0, 2), (13, 2)):
            quality.observe(timestamp, segment)
        result = quality.summary()
        self.assertEqual((result.samples, result.intervals, result.duration_ms), (7, 4, 88))
        self.assertEqual(result.max_interval_ms, 50)
        self.assertEqual((result.long_intervals, result.estimated_missing), (1, 3))
        self.assertEqual((result.duplicate_times, result.restarts), (1, 1))

    def test_file_comparison_input_accepts_board_logs_and_reports_bad_rows(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "FOR001.CSV"
            path.write_text("elapsed_ms,raw_counts,net_counts,force_N\n100,2,0,\nbad\n125,3,1,\n138,3,1,\n",
                            encoding="utf-8-sig")
            result = read_csv_quality(path)
            self.assertEqual((result.samples, result.invalid_rows, result.max_interval_ms), (3, 1, 25))
            self.assertEqual(result.estimated_missing, 1)

    def test_file_uses_nondefault_rate_and_rejects_unknown_headers(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "host.csv"
            path.write_text("elapsed_ms,segment\n0,1\n100,1\n400,1\n20,2\n120,2\n", encoding="utf-8")
            self.assertEqual(read_csv_quality(path, rate_hz=10).estimated_missing, 2)
            path.write_text("time_s,thrust_n\n0,0\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "elapsed_ms"):
                read_csv_quality(path)
