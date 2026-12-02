# SPDX-License-Identifier: MIT
"""Scalar random-walk Kalman estimates, with independent state per CSV channel."""

from dataclasses import dataclass
from math import isfinite

from .protocol import Sample

REFERENCE_MS = 100
MIN_VARIANCE = 1e-9
MAX_VARIANCE = 1e6


@dataclass(frozen=True, slots=True)
class KalmanSettings:
    q: float = 0.02
    r: float = 1.0
    p0: float = 1.0

    def __post_init__(self):
        for name, value, minimum in (
            ("Q", self.q, MIN_VARIANCE),
            ("R", self.r, MIN_VARIANCE),
            ("P₀", self.p0, 0),
        ):
            if not isfinite(value) or not minimum <= value <= MAX_VARIANCE:
                raise ValueError(f"{name} 必须在 {minimum:g} 到 {MAX_VARIANCE:g} 之间")


DEFAULT_SETTINGS = KalmanSettings()


class _ScalarKalman:
    def __init__(self):
        self.estimate = None
        self.variance = 0.0

    def update(self, measurement: float | None, dt_ms: int, settings: KalmanSettings):
        if measurement is None or self.estimate is None:
            self.estimate = measurement
            self.variance = settings.p0
            return measurement

        predicted = self.variance + settings.q * dt_ms / REFERENCE_MS
        total = predicted + settings.r
        self.estimate += (predicted / total) * (measurement - self.estimate)
        self.variance = predicted * (settings.r / total)
        return self.estimate


class KalmanBank:
    def __init__(self, settings: KalmanSettings):
        self.settings = settings
        self._raw = _ScalarKalman()
        self._net = _ScalarKalman()
        self._force = _ScalarKalman()

    def update(self, sample: Sample, dt_ms: int) -> tuple[float, float, float | None]:
        return (
            self._raw.update(float(sample.raw_counts), dt_ms, self.settings),
            self._net.update(float(sample.net_counts), dt_ms, self.settings),
            self._force.update(
                None if sample.force_n is None else float(sample.force_n), dt_ms, self.settings
            ),
        )
