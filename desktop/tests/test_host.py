from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from queue import Empty, Queue
from tempfile import TemporaryDirectory
from unittest import TestCase, mock, skipUnless
import codecs
import csv
import os
import time

from hx711_host.acquisition import Acquisition, Connection, DeviceTimeline
from hx711_host.calibration import CalibrationPoint, CalibrationProfile
from hx711_host.kalman import DEFAULT_SETTINGS, KalmanBank, KalmanSettings
from hx711_host.protocol import HEADER, UINT32_MAX, LineFramer, Marker, Notice, Sample, parse_line
from hx711_host.recording import CSV_COLUMNS, Measurement, Recording
from hx711_host.streams import SerialStream


def wait_for(predicate, seconds=3):
    deadline = time.monotonic() + seconds
    while not predicate():
        if time.monotonic() >= deadline:
            raise AssertionError("Timed out waiting for acquisition")
        time.sleep(0.005)


def read_csv(file_path):
    with file_path.open(encoding="utf-8-sig", newline="") as file:
        reader = csv.DictReader(file)
        return reader.fieldnames, list(reader)


class ProtocolTests(TestCase):
    def test_every_split_of_crlf_lf_and_uncalibrated_samples(self):
        wire = f"midrow\r\n{HEADER}\r\n# SD_INIT_FAILED\r\n\n201,-12,-8,\r\n301,-4,0,0.000\n"
        data = wire.encode()
        expected = [
            Marker.HEADER, Notice("SD_INIT_FAILED"), Sample(201, -12, -8, None),
            Sample(301, -4, 0, Decimal("0.000")),
        ]
        for index in range(len(data) + 1):
            with self.subTest(index=index):
                parser = LineFramer()
                self.assertEqual(parser.feed(data[:index]) + parser.feed(data[index:]), expected)
        parser = LineFramer()
        self.assertEqual([frame for byte in data for frame in parser.feed(bytes([byte]))], expected)

    def test_bounds_and_invalid_rows(self):
        self.assertEqual(parse_line(b"4294967295,-2147483648,2147483647,999999999.99999999999999999999"),
                         Sample(UINT32_MAX, -2147483648, 2147483647, Decimal("999999999.99999999999999999999")))
        for data in (b"-1,1,1,", b"4294967296,1,1,", b"0,-2147483649,1,",
                     b"0,1,2147483648,", b"0,1,1,nan", b"0,1,1,inf", b"0,1,1,1e9",
                     b"0,1,1,-1000000000", b"0,1,1,+1", b"0,1,1, 1", b"0,1,1",
                     b"0,1,1,,", b"1,2,3,\xff", b"\x00", b"1,2,3,\r\r"):
            with self.subTest(data=data):
                self.assertIs(parse_line(data), Marker.INVALID)

    def test_overflow_and_recovery(self):
        parser = LineFramer()
        self.assertEqual(parser.feed(b"5,1,1,\n"), [])  # Initial partial timestamp can look valid.
        self.assertEqual(parser.feed(b"x" * 127), [])
        self.assertEqual(parser.feed(b"x" * 10000), [Marker.INVALID])
        self.assertEqual(parser.feed(b"bad tail\n2,0,0,\n"), [Sample(2, 0, 0, None)])
        self.assertEqual(parser.feed(b"#" + b"x" * 127 + b"\n"), [Notice("x" * 127)])
        self.assertEqual(parser.feed(b"#" + b"x" * 128 + b"\n"), [Marker.INVALID])


class TimelineTests(TestCase):
    def test_rollover_duplicate_and_restart(self):
        clock = DeviceTimeline()
        self.assertEqual(clock.advance(UINT32_MAX - 7, 1), 0)
        self.assertEqual(clock.advance(4, 1.02), 12)
        self.assertEqual(clock.advance(4, 1.03), 0)
        self.assertEqual(clock.segment, 1)
        clock.advance(900, 1.4)
        self.assertEqual(clock.advance(10, 1.5), 100)
        self.assertEqual(clock.segment, 2)
        self.assertEqual(clock.plot_ms, 1008)

    def test_header_marks_a_restart_even_if_time_increases(self):
        clock = DeviceTimeline()
        clock.restart_pending = True
        clock.advance(2000, 1)
        self.assertEqual(clock.segment, 1)
        clock.restart_pending = True
        self.assertEqual(clock.advance(5000, 1.5), 500)
        self.assertEqual(clock.segment, 2)


class KalmanTests(TestCase):
    def test_scalar_math_and_independent_channels(self):
        bank = KalmanBank(DEFAULT_SETTINGS)
        self.assertEqual(bank.update(Sample(0, -100, 0, Decimal("5.5")), 0), (-100, 0, 5.5))
        raw, net, force = bank.update(Sample(100, 100, 100, Decimal("-4.5")), 100)
        gain = 1.02 / 2.02
        self.assertAlmostEqual(raw, -100 + gain * 200)
        self.assertAlmostEqual(net, gain * 100)
        self.assertAlmostEqual(force, 5.5 - gain * 10)

    def test_missing_force_resets_only_force(self):
        bank = KalmanBank(DEFAULT_SETTINGS)
        bank.update(Sample(0, 100, 10, Decimal("5.5")), 0)
        self.assertIsNone(bank.update(Sample(100, 100, 10, None), 100)[2])
        self.assertEqual(bank.update(Sample(200, 100, 10, Decimal("-2")), 100), (100, 10, -2))

    def test_parameter_validation_and_adjustment(self):
        for settings in ({"q": 0}, {"q": -1}, {"r": float("inf")}, {"p0": float("nan")}, {"p0": -1}, {"r": 1e7}):
            with self.subTest(settings=settings), self.assertRaises(ValueError):
                KalmanSettings(**settings)
        for dt in (12, 100, 1000):
            slow = KalmanBank(KalmanSettings(q=0.01, p0=0))
            fast = KalmanBank(KalmanSettings(q=0.04, p0=0))
            for bank in (slow, fast):
                bank.update(Sample(0, 0, 0, None), 0)
            self.assertGreater(fast.update(Sample(dt, 100, 100, None), dt)[0],
                               slow.update(Sample(dt, 100, 100, None), dt)[0])


class RecordTests(TestCase):
    def setUp(self):
        self.recording = Recording()
        self.addCleanup(self.recording.close)
        self.folder = TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.target = Path(self.folder.name) / "记录.csv"
        self.time = datetime(2026, 12, 2, 2, 3, 4, 567000, timezone.utc)

    def test_column_order_bom_missing_values_and_filter_configuration(self):
        self.recording.append(Measurement(Sample(42, -12, 3, None), 0, 1, None), self.time, "serial", None)
        row = Measurement(Sample(62, -17, -2, Decimal("-1.200")), 20, 2, (-15, -1.2, -1.75))
        self.recording.append(row, self.time, "serial", DEFAULT_SETTINGS)
        self.recording.export(self.target)
        self.assertTrue(self.target.read_bytes().startswith(codecs.BOM_UTF8))
        fields, rows = read_csv(self.target)
        self.assertEqual(tuple(fields), CSV_COLUMNS)
        self.assertEqual(list(rows[0].values()), ["42", "-12", "3", "", "2026-12-02T02:03:04.567Z",
                                                 "1", "serial", "", "", "", "", "", "", "missing", "", ""])
        self.assertEqual(list(rows[1].values()), ["62", "-17", "-2", "-1.200", "2026-12-02T02:03:04.567Z",
                                                 "2", "serial", "-15", "-1.2", "-1.75", "0.02", "1.0", "1.0",
                                                 "device", "", ""])

    def test_failed_save_keeps_existing_file_and_can_retry(self):
        self.target.write_bytes(b"existing")
        with mock.patch("hx711_host.recording.os.replace", side_effect=PermissionError("locked")):
            with self.assertRaises(PermissionError):
                self.recording.export(self.target)
        self.assertEqual(self.target.read_bytes(), b"existing")
        self.assertEqual(list(Path(self.folder.name).iterdir()), [self.target])
        self.recording.export(self.target)
        self.assertTrue(self.target.read_bytes().startswith(codecs.BOM_UTF8))

    def test_thrust_export_matches_the_import_format(self):
        for millis, force in ((1000, "0"), (1050, "22"), (1150, "18"), (2300, "16"), (2500, "0")):
            row = Measurement(Sample(millis, 0, 0, Decimal(force)), millis - 700, 1, (0, 0, 99))
            self.recording.append(row, self.time, "serial", DEFAULT_SETTINGS)

        result = self.recording.export_thrust_curve(self.target)

        self.assertEqual(self.target.read_bytes(), codecs.BOM_UTF8 + (
            b"time_s,thrust_n\r\n0,0\r\n0.05,22\r\n0.15,18\r\n1.3,16\r\n1.5,0\r\n"
        ))
        self.assertEqual((result.duplicate_rows, result.clipped_rows, result.added_endpoints), (0, 0, 0))

    def test_thrust_export_preserves_positive_samples_and_handles_wrap_and_duplicates(self):
        for millis, plot_ms, force in (
            (UINT32_MAX - 9, 40, "2.25"), (UINT32_MAX - 9, 40, "3.25"),
            (10, 60, "-0.20"), (23, 73, "1.5"),
        ):
            row = Measurement(Sample(millis, 0, 0, Decimal(force)), plot_ms, 1, None)
            self.recording.append(row, self.time, "serial", None)

        result = self.recording.export_thrust_curve(self.target)

        self.assertEqual(self.target.read_bytes().decode("utf-8-sig").splitlines(), [
            "time_s,thrust_n", "0,0", "0.001,3.25", "0.021,0", "0.034,1.5", "0.035,0",
        ])
        self.assertEqual((result.duplicate_rows, result.clipped_rows, result.added_endpoints), (1, 1, 2))
        raw_path = self.target.with_name("完整记录.csv")
        self.recording.export(raw_path)
        _, raw_rows = read_csv(raw_path)
        self.assertEqual([row["force_N"] for row in raw_rows], ["2.25", "3.25", "-0.20", "1.5"])

    def test_rejected_thrust_export_keeps_existing_file(self):
        self.target.write_bytes(b"existing")
        cases = (
            ((1, "0"), (1, None), (1, "0"), "缺少标定力值"),
            ((1, "0"), (1, "2"), (2, "0"), "设备重启"),
            ((1, "0"), (1, "-2"), (1, "0"), "正推力"),
        )
        for *rows, message in cases:
            with self.subTest(message=message):
                recording = Recording()
                self.addCleanup(recording.close)
                for millis, (segment, force) in enumerate(rows):
                    sample = Sample(millis, 0, 0, None if force is None else Decimal(force))
                    recording.append(Measurement(sample, millis, segment, None), self.time, "serial", None)
                with self.assertRaisesRegex(ValueError, message):
                    recording.export_thrust_curve(self.target)
                self.assertEqual(self.target.read_bytes(), b"existing")
                self.assertEqual(list(self.target.parent.iterdir()), [self.target])

    def test_thrust_export_requires_three_distinct_samples(self):
        for millis, force in ((0, "0"), (5, "4"), (5, "5")):
            row = Measurement(Sample(millis, 0, 0, Decimal(force)), millis, 1, None)
            self.recording.append(row, self.time, "serial", None)
        with self.assertRaisesRegex(ValueError, "三个"):
            self.recording.export_thrust_curve(self.target)
        self.assertFalse(self.target.exists())

    def test_total_impulse_integrates_the_raw_force_on_irregular_intervals(self):
        for millis, force in ((1000, "0"), (1100, "10"), (1400, "10"), (1500, "0")):
            sample = Sample(millis, 0, 0, Decimal(force))
            row = Measurement(sample, millis - 300, 1, (0, 0, 99.0))
            self.recording.append(row, self.time, "serial", DEFAULT_SETTINGS)
        result = self.recording.total_impulse()
        self.assertEqual((result.newton_seconds, result.duration_ms, result.max_interval_ms),
                         (Decimal("4"), 500, 300))

    def test_total_impulse_rejects_a_missing_force_sample(self):
        for millis, force in ((0, Decimal(0)), (10, None), (20, Decimal(4))):
            self.recording.append(Measurement(Sample(millis, 0, 0, force), millis, 1, None),
                                  self.time, "serial", None)
        with self.assertRaisesRegex(ValueError, "缺少标定力值"):
            self.recording.total_impulse()

    def test_total_impulse_requires_distinct_timestamps(self):
        row = Measurement(Sample(0, 0, 0, Decimal(2)), 0, 1, None)
        self.recording.append(row, self.time, "serial", None)
        self.recording.append(row, self.time, "serial", None)
        with self.assertRaisesRegex(ValueError, "时间不同"):
            self.recording.total_impulse()

    def test_partial_disk_write_does_not_export_partial_row(self):
        row = Measurement(Sample(0, 20, 0, None), 0, 1, None)
        self.recording.append(row, self.time, "serial", None)
        real_file = self.recording._file
        wrapped = mock.Mock(wraps=real_file)
        wrapped.write.side_effect = lambda data: real_file.write(data[:7])
        with mock.patch.object(self.recording, "_file", wrapped), self.assertRaises(OSError):
            self.recording.append(row, self.time, "serial", None)
        self.recording.export(self.target)
        self.assertEqual(len(read_csv(self.target)[1]), 1)


class ControlledStream:
    def __init__(self):
        self.queue = Queue()

    def read_chunk(self):
        try:
            entry = self.queue.get(timeout=0.01)
        except Empty:
            return b""
        if isinstance(entry, Exception):
            raise entry
        return entry

    def close(self):
        pass


class AcquisitionTests(TestCase):
    def setUp(self):
        self.acquisition = Acquisition()
        self.addCleanup(self.acquisition.close)
        self.stream = ControlledStream()
        self.acquisition.connect("serial", lambda: self.stream)
        wait_for(lambda: self.acquisition.snapshot().connection is Connection.LIVE)

    def test_host_calibration_flows_from_serial_averages_to_both_exports(self):
        acquisition = self.acquisition
        self.stream.queue.put(b"\n0,800,499,\n")
        wait_for(lambda: acquisition.snapshot().latest is not None)
        points = []
        run = None
        for mass, count in ((0, 10), (1, 110), (2, 210)):
            acquisition.start_calibration_capture(run)
            self.stream.queue.put(b"corrupt\n" + b"".join(
                f"{mass * 100 + index + 1},{900 + count},{count + (-1)**index},\n".encode()
                for index in range(20)
            ))
            wait_for(lambda: not acquisition.calibration_capture().pending)
            capture = acquisition.calibration_capture()
            self.assertEqual(capture.average_counts, count)
            self.assertEqual(capture.samples, 20)
            points.append(CalibrationPoint(Decimal(mass), capture.average_counts, capture.samples))
            run = capture.run
        acquisition.set_calibration(CalibrationProfile(tuple(points)), "称重传感器")
        self.assertIsNone(acquisition.snapshot().latest)
        acquisition.start_recording()
        with self.assertRaises(RuntimeError):
            acquisition.set_calibration(None)
        self.stream.queue.put(b"400,910,10,\n500,1010,110,999\ninvalid\n600,910,10,\n")
        wait_for(lambda: acquisition.snapshot().recorded == 3)
        acquisition.stop_recording()
        self.assertEqual(acquisition.total_impulse().newton_seconds, Decimal("0.980665"))
        quality = acquisition.recording_quality()
        self.assertEqual((quality.samples, quality.max_interval_ms, quality.invalid_rows), (3, 100, 1))
        with TemporaryDirectory() as directory:
            raw_path = Path(directory) / "完整.csv"
            curve_path = raw_path.with_name("仿真.csv")
            acquisition.export_last(raw_path)
            acquisition.export_last(curve_path, thrust_curve=True)
            fields, rows = read_csv(raw_path)
            self.assertEqual(tuple(fields), CSV_COLUMNS)
            self.assertEqual([int(row["net_counts"]) for row in rows], [10, 110, 10])
            self.assertEqual([Decimal(row["force_N"]) for row in rows], [0, Decimal("9.80665"), 0])
            self.assertTrue(all(row["force_source"] == "host_calibration" for row in rows))
            self.assertTrue(all(row["calibration_profile"] == "称重传感器" for row in rows))
            self.assertEqual(len({row["calibration_id"] for row in rows}), 1)
            self.assertRegex(rows[0]["calibration_id"], r"^[0-9a-f]{64}$")
            self.assertEqual(read_csv(curve_path)[0], ["time_s", "thrust_n"])
            self.assertEqual([Decimal(row["thrust_n"]) for row in read_csv(curve_path)[1]],
                             [0, Decimal("9.80665"), 0])

    def test_calibration_capture_stops_if_device_reboots(self):
        acquisition = self.acquisition
        self.stream.queue.put(b"\n0,0,0,\n")
        wait_for(lambda: acquisition.snapshot().latest is not None)
        acquisition.start_calibration_capture(None)
        first_run = acquisition.calibration_capture().run
        self.stream.queue.put(f"1,0,0,\n{HEADER}\n0,0,0,\n".encode())
        wait_for(lambda: not acquisition.calibration_capture().pending)
        self.assertIn("重启", acquisition.calibration_capture().error)
        self.assertIsNone(acquisition.calibration_capture().average_counts)
        with self.assertRaisesRegex(RuntimeError, "重新采集空载"):
            acquisition.start_calibration_capture(first_run)

    def test_record_boundaries_restart_corruption_and_disconnect(self):
        status = self.acquisition.snapshot
        self.stream.queue.put(b"junk tail\n700,10,1,\n")
        wait_for(lambda: status().latest is not None)
        self.assertEqual(status(drain_plot=True).pending[0].sample.elapsed_ms, 700)
        self.acquisition.start_recording()
        self.acquisition.set_filter(DEFAULT_SETTINGS)
        self.stream.queue.put(f"800,20,11,2.100\r\ncorrupt\n{HEADER}\r\n".encode())
        self.stream.queue.put(b"200,30,21,3.100\n")
        wait_for(lambda: status().recorded == 2)
        self.assertEqual(status().rejected, 1)
        self.assertEqual(status().latest.filtered[2], 3.1)
        self.stream.queue.put(OSError("unplugged"))
        wait_for(lambda: status().connection is Connection.IDLE)
        self.assertFalse(status().recording)
        self.assertIn("unplugged", status().connection_error)
        with self.assertRaisesRegex(ValueError, "设备重启"):
            self.acquisition.total_impulse()
        with TemporaryDirectory() as directory:
            file_path = Path(directory) / "data.csv"
            self.acquisition.export_last(file_path)
            _, rows = read_csv(file_path)
            self.assertEqual([row["elapsed_ms"] for row in rows], ["800", "200"])
            self.assertEqual([row["segment"] for row in rows], ["1", "2"])
            self.assertFalse(status().unsaved)

    def test_live_stream_keeps_working_after_stop_and_all_rows_are_preserved(self):
        status = self.acquisition.snapshot
        self.acquisition.start_recording()
        self.stream.queue.put(b"\n")
        for start in range(0, 4000, 100):
            self.stream.queue.put("".join(f"{i},1,2,\n" for i in range(start, start + 100)).encode())
        wait_for(lambda: status().recorded == 4000)
        self.acquisition.stop_recording()
        self.stream.queue.put(b"4200,1,2,\n")
        wait_for(lambda: status().latest.sample.elapsed_ms == 4200)
        self.assertEqual(len(status(drain_plot=True).pending), 4001)
        with TemporaryDirectory() as directory:
            file_path = Path(directory) / "data.csv"
            self.acquisition.export_last(file_path)
            _, rows = read_csv(file_path)
        self.assertEqual([int(row["elapsed_ms"]) for row in rows], list(range(4000)))

    def test_thrust_export_uses_the_recording_and_preserves_the_unsaved_raw_log(self):
        status = self.acquisition.snapshot
        self.acquisition.start_recording()
        self.stream.queue.put(b"\n550,10,0,0\n580,12,2,5\n630,10,0,0\n")
        wait_for(lambda: status().recorded == 3)
        self.acquisition.stop_recording()
        with TemporaryDirectory() as directory:
            file_path = Path(directory) / "curve.csv"
            self.acquisition.export_last(file_path, thrust_curve=True)
            self.assertEqual(read_csv(file_path), (["time_s", "thrust_n"], [
                {"time_s": "0", "thrust_n": "0"},
                {"time_s": "0.03", "thrust_n": "5"},
                {"time_s": "0.08", "thrust_n": "0"},
            ]))
            self.assertTrue(status().unsaved)
            self.acquisition.export_last(Path(directory) / "raw.csv")
            self.assertFalse(status().unsaved)

    def test_total_impulse_uses_only_the_recorded_span_through_rollover(self):
        status = self.acquisition.snapshot
        self.stream.queue.put(b"\n4294967276,0,0,999\n")
        wait_for(lambda: status().latest is not None)
        self.acquisition.start_recording()
        self.stream.queue.put(b"4294967286,0,0,-2\n4294967286,0,0,-2\n10,0,0,-2\n")
        wait_for(lambda: status().recorded == 3)
        with self.assertRaisesRegex(RuntimeError, "请先完成"):
            self.acquisition.total_impulse()
        self.acquisition.stop_recording()
        self.stream.queue.put(b"20,0,0,999\n")
        wait_for(lambda: status().latest.sample.elapsed_ms == 20)
        result = self.acquisition.total_impulse()
        self.assertEqual((result.newton_seconds, result.duration_ms), (Decimal("-0.04"), 20))

    def test_cancel_and_reconnect(self):
        self.acquisition.disconnect()
        wait_for(lambda: self.acquisition.snapshot().connection is Connection.IDLE)
        self.acquisition.connect("serial", lambda: self.stream)
        wait_for(lambda: self.acquisition.snapshot().connection is Connection.LIVE)
        self.stream.queue.put(b"\n25,1,1,\n")
        wait_for(lambda: self.acquisition.snapshot().latest is not None)
        self.assertEqual(self.acquisition.snapshot().latest.segment, 1)


@skipUnless(hasattr(os, "openpty"), "host does not provide a POSIX pseudoterminal")
class SerialTests(TestCase):
    def test_real_pyserial_reads_a_virtual_device(self):
        master, slave = os.openpty()
        self.addCleanup(os.close, master)
        self.addCleanup(os.close, slave)
        acquisition = Acquisition()
        self.addCleanup(acquisition.close)
        device = os.ttyname(slave)
        acquisition.connect("serial", lambda: SerialStream(device, 115200))
        wait_for(lambda: acquisition.snapshot().connection is not Connection.OPENING)
        state = acquisition.snapshot()
        self.assertIs(state.connection, Connection.LIVE, state.connection_error)
        os.write(master, f"\r\n{HEADER}\r\n400,12345,23,0.43\r".encode())
        os.write(master, b"\n405,12344,22,\n")
        wait_for(lambda: acquisition.snapshot().latest is not None
                 and acquisition.snapshot().latest.sample.elapsed_ms == 405)
        samples = acquisition.snapshot(drain_plot=True).pending
        self.assertEqual([m.sample.force_n for m in samples], [Decimal("0.43"), None])
        acquisition.disconnect()
        wait_for(lambda: acquisition.snapshot().connection is Connection.IDLE)
