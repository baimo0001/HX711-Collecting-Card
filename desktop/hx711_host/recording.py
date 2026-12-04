# SPDX-License-Identifier: MIT
"""Spool complete rows to a temporary file and export atomically."""

import codecs
import csv
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
import io
import os
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryFile

from .kalman import KalmanSettings
from .protocol import HEADER, Sample


CSV_COLUMNS = (
    *HEADER.split(","),
    "received_at_utc", "segment", "source",
    "kalman_raw_counts", "kalman_net_counts", "kalman_force_N",
    "kalman_q", "kalman_r", "kalman_p0",
)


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


class Recording:
    def __init__(self):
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
        return self._line.getvalue().encode("ascii")

    def append(
        self, measurement: Measurement, received: datetime, source: str,
        settings: KalmanSettings | None,
    ):
        sample = measurement.sample
        force = "" if sample.force_n is None else format(sample.force_n, "f")
        filtered = measurement.filtered or (None, None, None)
        parameters = (settings.q, settings.r, settings.p0) if settings else ("", "", "")
        self._write(self._encode_row((
            sample.elapsed_ms, sample.raw_counts, sample.net_counts, force,
            received.isoformat(timespec="milliseconds").replace("+00:00", "Z"),
            measurement.segment, source,
            *(format(value, ".12g") if value is not None else "" for value in filtered),
            *parameters,
        )))
        self.count += 1
        self._accumulate_impulse(measurement)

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
        temporary_path = None
        try:
            with NamedTemporaryFile(
                mode="wb", prefix=".hx711-", suffix=".tmp",
                dir=destination.parent, delete=False,
            ) as target:
                temporary_path = Path(target.name)
                self._file.seek(0)
                remaining = self._size
                while remaining:
                    chunk = self._file.read(min(remaining, 1024 * 1024))
                    if not chunk:
                        raise OSError("临时记录比预期短，导出已中止")
                    target.write(chunk)
                    remaining -= len(chunk)
                target.flush()
                os.fsync(target.fileno())
            os.replace(temporary_path, destination)
        finally:
            if temporary_path is not None:
                temporary_path.unlink(missing_ok=True)

    def close(self):
        self._file.close()
