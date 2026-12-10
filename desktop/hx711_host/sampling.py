# SPDX-License-Identifier: MIT
"""Summarize the device timing in a live recording or a saved acquisition CSV."""

from argparse import ArgumentParser
import csv
from dataclasses import dataclass
from pathlib import Path

from .protocol import UINT32_MAX, device_delta_ms

NOMINAL_RATE_HZ = 80


@dataclass(frozen=True, slots=True)
class SamplingQuality:
    rate_hz: int
    samples: int
    intervals: int
    duration_ms: int
    max_interval_ms: int | None
    long_intervals: int
    estimated_missing: int
    duplicate_times: int
    restarts: int
    invalid_rows: int

    def describe(self) -> str:
        rate = f"{self.intervals * 1000 / self.duration_ms:.2f} Hz" if self.intervals else "—"
        gap = f"{self.max_interval_ms} ms" if self.max_interval_ms is not None else "—"
        return (
            f"有效数据 {self.samples:,} 行，实测率 {rate}\n"
            f"最大采样间隔 {gap}，较长间隔 {self.long_intervals:,} 处\n"
            f"按标称 {self.rate_hz} Hz 推算缺采 {self.estimated_missing:,} 点\n"
            f"重复时间戳 {self.duplicate_times:,} 行，无效行 {self.invalid_rows:,} 行\n"
            f"时基分段 {self.restarts:,} 次，单段内累计时长 {self.duration_ms / 1000:g} s"
        )


class SamplingStats:
    def __init__(self, rate_hz: int = NOMINAL_RATE_HZ):
        if rate_hz < 1:
            raise ValueError("标称采样率必须大于零")
        self.rate_hz = rate_hz
        self.samples = self.intervals = self.duration_ms = 0
        self.max_interval_ms = None
        self.long_intervals = self.estimated_missing = self.duplicate_times = self.restarts = 0
        self.invalid_rows = 0
        self._previous = None

    def observe(self, timestamp: int, segment: int):
        previous, self._previous = self._previous, (timestamp, segment)
        self.samples += 1
        if previous is None:
            return
        prior_timestamp, prior_segment = previous
        delta = device_delta_ms(prior_timestamp, timestamp) if segment == prior_segment else None
        if delta is None:
            self.restarts += 1
        elif delta == 0:
            self.duplicate_times += 1
        else:
            self.intervals += 1
            self.duration_ms += delta
            self.max_interval_ms = max(self.max_interval_ms or 0, delta)
            # Estimate nominal periods in this gap, rounding to the nearest whole period.
            missing = max(0, (delta * self.rate_hz + 500) // 1000 - 1)
            self.long_intervals += bool(missing)
            self.estimated_missing += missing

    def summary(self) -> SamplingQuality:
        return SamplingQuality(
            self.rate_hz, self.samples, self.intervals, self.duration_ms, self.max_interval_ms,
            self.long_intervals, self.estimated_missing, self.duplicate_times, self.restarts, self.invalid_rows,
        )


def read_csv_quality(path: Path, rate_hz: int = NOMINAL_RATE_HZ) -> SamplingQuality:
    stats = SamplingStats(rate_hz)
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        if "elapsed_ms" not in (reader.fieldnames or ()):
            raise ValueError("请选择含 elapsed_ms 列的完整记录 CSV")
        for row in reader:
            try:
                if None in row or any(value is None for value in row.values()):
                    raise ValueError
                timestamp = int(row["elapsed_ms"])
                segment = int(row.get("segment", 1))
                if not 0 <= timestamp <= UINT32_MAX or segment < 1:
                    raise ValueError
            except (TypeError, ValueError):
                stats.invalid_rows += 1
            else:
                stats.observe(timestamp, segment)
    if not stats.samples:
        raise ValueError("CSV 没有可用的采样时间戳")
    return stats.summary()


def main():
    parser = ArgumentParser(description="对照一个或多个采集 CSV 的设备采样间隔")
    parser.add_argument("files", type=Path, nargs="+")
    parser.add_argument("--rate", type=int, default=NOMINAL_RATE_HZ, help="推算缺采用的标称采样率，默认 80 Hz")
    options = parser.parse_args()
    for file in options.files:
        try:
            quality = read_csv_quality(file, options.rate)
        except (OSError, ValueError, csv.Error) as error:
            parser.error(f"{file.name} — {error}")
        print(f"{file.name}\n{quality.describe()}\n")


if __name__ == "__main__":
    main()
