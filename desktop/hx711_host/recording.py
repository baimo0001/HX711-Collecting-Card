# SPDX-License-Identifier: MIT
"""Spool complete rows to a temporary file and export atomically."""

import codecs
from contextlib import closing, contextmanager
import csv
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
import io
import os
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryFile

from .kalman import KalmanSettings
from .protocol import HEADER, UINT32_MAX, Sample
from .sampling import SamplingQuality, SamplingStats


CSV_COLUMNS = (
    *HEADER.split(","),
    "received_at_utc", "segment", "source",
    "kalman_raw_counts", "kalman_net_counts", "kalman_force_N",
    "kalman_q", "kalman_r", "kalman_p0",
    "force_source", "calibration_profile", "calibration_id",
)
THRUST_CSV_COLUMNS = ("time_s", "thrust_n")


@dataclass(frozen=True, slots=True)
class Measurement:
    sample: Sample
    plot_ms: int
    segment: int
    filtered: tuple[float, float, float | None] | None


@dataclass(frozen=True, slots=True)
class ImpulseResult:
    newton_seconds: Decimal
    duration_ms: int
    max_interval_ms: int


@dataclass(frozen=True, slots=True)
class ThrustExportResult:
    duplicate_rows: int
    clipped_rows: int
    added_endpoints: int


class Recording:
    def __init__(self, calibration: tuple[str, str] | None = None):
        self._file = TemporaryFile(mode="w+b", buffering=0)
        self._line = io.StringIO(newline="")
        self._writer = csv.writer(self._line)
        self._size = 0
        self.count = 0
        self._first: Measurement | None = None
        self._last: Measurement | None = None
        self._missing_force = 0
        self._max_interval_ms = 0
        self._twice_impulse_n_ms = Decimal(0)
        self._calibration = calibration
        self._sampling = SamplingStats()
        try:
            self._write(codecs.BOM_UTF8)
            self._write(self._encode_row(CSV_COLUMNS))
        except OSError:
            self._file.close()
            raise

    def _write(self, data: bytes):
        if self._file.write(data) != len(data):
            raise OSError("记录文件只写入了部分数据")
        self._size += len(data)

    def _encode_row(self, fields) -> bytes:
        self._line.seek(0)
        self._line.truncate()
        self._writer.writerow(fields)
        return self._line.getvalue().encode("utf-8")

    def append(
        self, measurement: Measurement, received: datetime, source: str,
        settings: KalmanSettings | None,
    ):
        sample = measurement.sample
        force = "" if sample.force_n is None else format(sample.force_n, "f")
        filtered = measurement.filtered or (None, None, None)
        parameters = (settings.q, settings.r, settings.p0) if settings else ("", "", "")
        if self._calibration is not None:
            force_source = "host_calibration"
        elif sample.force_n is None:
            force_source = "missing"
        else:
            force_source = "device" if source == "serial" else source
        self._write(self._encode_row((
            sample.elapsed_ms, sample.raw_counts, sample.net_counts, force,
            received.isoformat(timespec="milliseconds").replace("+00:00", "Z"),
            measurement.segment, source,
            *(format(value, ".12g") if value is not None else "" for value in filtered),
            *parameters,
            force_source, *(self._calibration or ("", "")),
        )))
        self.count += 1
        self._sampling.observe(sample.elapsed_ms, measurement.segment)
        self._accumulate_impulse(measurement)

    def note_invalid(self):
        self._sampling.invalid_rows += 1

    def sampling_quality(self) -> SamplingQuality:
        return self._sampling.summary()

    def _accumulate_impulse(self, measurement: Measurement):
        force_n = measurement.sample.force_n
        if force_n is None:
            self._missing_force += 1

        previous = self._last
        if previous is None:
            self._first = measurement
        elif previous.segment == measurement.segment:
            # Within one segment, plot_ms follows the device clock through rollover.
            elapsed = measurement.plot_ms - previous.plot_ms
            self._max_interval_ms = max(self._max_interval_ms, elapsed)
            previous_force_n = previous.sample.force_n
            if previous_force_n is not None and force_n is not None:
                self._twice_impulse_n_ms += (previous_force_n + force_n) * elapsed
        self._last = measurement

    def total_impulse(self) -> ImpulseResult:
        first, last = self._first, self._last
        if first is None or last is None or self.count < 2:
            raise ValueError("计算总冲至少需要两个推力样本")
        if first.segment != last.segment:
            raise ValueError("本次记录跨越了设备重启，请重新记录完整的推力过程")
        if self._missing_force:
            raise ValueError(f"有 {self._missing_force:,} 个样本缺少标定力值，请完成标定后重新记录")
        duration_ms = last.plot_ms - first.plot_ms
        if duration_ms <= 0:
            raise ValueError("请记录至少两个时间不同的推力样本")

        # Divide by two for the trapezoid average and by 1000 for seconds.
        return ImpulseResult(self._twice_impulse_n_ms / 2000, duration_ms, self._max_interval_ms)

    def export(self, destination: Path):
        with self._export_target(destination) as target:
            self._file.seek(0)
            remaining = self._size
            while remaining:
                chunk = self._file.read(min(remaining, 1024 * 1024))
                if not chunk:
                    raise OSError("临时记录比预期短，导出已中止")
                target.write(chunk)
                remaining -= len(chunk)

    def export_thrust_curve(self, destination: Path) -> ThrustExportResult:
        first, last = self._first, self._last
        if first is None or last is None or self.count < 3:
            raise ValueError("仿真 CSV 至少需要三个推力样本")
        if first.segment != last.segment:
            raise ValueError("本次记录跨越了设备重启，请重新记录完整的推力过程")
        if self._missing_force:
            raise ValueError(f"有 {self._missing_force:,} 个样本缺少标定力值，请完成标定后重新记录")

        points = clipped = endpoints = offset_ms = 0
        has_positive_force = False
        with self._export_target(destination) as target, closing(self._thrust_samples()) as samples:
            target.write(codecs.BOM_UTF8)
            target.write(self._encode_row(THRUST_CSV_COLUMNS))
            for elapsed_ms, force_n in samples:
                if force_n < 0:
                    clipped += 1
                if force_n > 0:
                    has_positive_force = True
                    if points == 0:
                        # Preserve the measured first point using one device clock tick of padding.
                        target.write(self._encode_row(("0", "0")))
                        offset_ms = 1
                        endpoints += 1
                time_s = Decimal(elapsed_ms + offset_ms) / 1000
                force_text = format(force_n, "f") if force_n > 0 else "0"
                target.write(self._encode_row((format(time_s, "f"), force_text)))
                points += 1

            if points < 3:
                raise ValueError("仿真 CSV 至少需要三个时间不同的推力样本")
            if not has_positive_force:
                raise ValueError("本次记录没有正推力，请检查标定方向和记录范围")
            if force_n > 0:
                end_s = Decimal(elapsed_ms + offset_ms + 1) / 1000
                target.write(self._encode_row((format(end_s, "f"), "0")))
                endpoints += 1

        return ThrustExportResult(self.count - points, clipped, endpoints)

    def _thrust_samples(self):
        self._file.seek(0)
        stream = io.TextIOWrapper(self._file, encoding="utf-8-sig", newline="")
        try:
            reader = csv.DictReader(stream)
            elapsed_ms = 0
            previous_ms = None
            for _ in range(self.count):
                row = next(reader, None)
                if row is None or not row["force_N"]:
                    raise OSError("临时记录比预期短，导出已中止")
                device_ms = int(row["elapsed_ms"])
                if previous_ms is not None and device_ms != previous_ms:
                    yield elapsed_ms, previous_force
                    # Device millis() can wrap within the same recording segment.
                    elapsed_ms += (device_ms - previous_ms) & UINT32_MAX
                previous_ms = device_ms
                previous_force = Decimal(row["force_N"])
            if previous_ms is not None:
                yield elapsed_ms, previous_force
        finally:
            stream.detach()
            self._file.seek(self._size)

    @contextmanager
    def _export_target(self, destination: Path):
        temporary_path = None
        try:
            with NamedTemporaryFile(
                mode="wb", prefix=".hx711-", suffix=".tmp",
                dir=destination.parent, delete=False,
            ) as target:
                temporary_path = Path(target.name)
                yield target
                target.flush()
                os.fsync(target.fileno())
            os.replace(temporary_path, destination)
        finally:
            if temporary_path is not None:
                temporary_path.unlink(missing_ok=True)

    def close(self):
        self._file.close()
