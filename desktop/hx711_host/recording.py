# SPDX-License-Identifier: MIT
"""Spool complete rows to a temporary file and export atomically."""

import codecs
import csv
from dataclasses import dataclass
from datetime import datetime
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


class Recording:
    def __init__(self):
        self._file = TemporaryFile(mode="w+b", buffering=0)
        self._line = io.StringIO(newline="")
        self._writer = csv.writer(self._line)
        self._size = 0
        self.count = 0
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
