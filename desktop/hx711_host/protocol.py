# SPDX-License-Identifier: MIT
"""Receive the existing HX711 firmware's line-based serial protocol."""

from dataclasses import dataclass
from decimal import Decimal
from enum import Enum, auto
import re

HEADER = "elapsed_ms,raw_counts,net_counts,force_N"
BAUD_RATE = 115200
MAX_LINE_BYTES = 128  # Includes an optional CR, excludes LF.
UINT32_MAX = (1 << 32) - 1
INT32_MIN, INT32_MAX = -(1 << 31), (1 << 31) - 1
_WRAP_WINDOW_MS = 60_000

_ROW = re.compile(r"([0-9]+),(-?[0-9]+),(-?[0-9]+),(-?[0-9]+(?:\.[0-9]+)?)?")


@dataclass(frozen=True, slots=True)
class Sample:
    elapsed_ms: int
    raw_counts: int
    net_counts: int
    force_n: Decimal | None


@dataclass(frozen=True, slots=True)
class Notice:
    text: str


class Marker(Enum):
    HEADER = auto()
    INVALID = auto()


Frame = Sample | Notice | Marker


def device_delta_ms(previous: int, current: int) -> int | None:
    """Return the elapsed milliseconds, or None for a non-wrap clock reset."""
    if current >= previous:
        return current - previous
    if previous >= UINT32_MAX - _WRAP_WINDOW_MS and current <= _WRAP_WINDOW_MS:
        return current + UINT32_MAX + 1 - previous
    return None


def parse_line(raw: bytes) -> Frame | None:
    """Parse a complete line with its LF already removed."""
    if len(raw) > MAX_LINE_BYTES:
        return Marker.INVALID
    try:
        line = raw.removesuffix(b"\r").decode("ascii")
    except UnicodeDecodeError:
        return Marker.INVALID
    if not line:
        return None
    if line == HEADER:
        return Marker.HEADER
    if line.startswith("#") and line.isprintable():
        return Notice(line[1:].strip())
    match = _ROW.fullmatch(line)
    if match is None:
        return Marker.INVALID
    elapsed, raw_counts, net_counts = map(int, match.group(1, 2, 3))
    if not 0 <= elapsed <= UINT32_MAX:
        return Marker.INVALID
    if not (INT32_MIN <= raw_counts <= INT32_MAX and INT32_MIN <= net_counts <= INT32_MAX):
        return Marker.INVALID
    force = Decimal(match[4]) if match[4] is not None else None
    if force is not None and force.copy_abs() >= 1_000_000_000:
        return Marker.INVALID
    return Sample(elapsed, raw_counts, net_counts, force)


class LineFramer:
    """Accept arbitrary reads, resynchronize on LF, and bound the pending line."""

    def __init__(self, *, synchronize: bool = True):
        self._pending = bytearray()
        self._discarding = synchronize

    def feed(self, chunk: bytes) -> list[Frame]:
        parts = chunk.split(b"\n")
        frames = []
        for part in parts[:-1]:
            if self._discarding:
                self._discarding = False
            else:
                frame = parse_line(bytes(self._pending) + part)
                if frame is not None:
                    frames.append(frame)
            self._pending.clear()

        tail = parts[-1]
        if not self._discarding:
            if len(self._pending) + len(tail) > MAX_LINE_BYTES:
                self._pending.clear()
                self._discarding = True
                frames.append(Marker.INVALID)
            else:
                self._pending.extend(tail)
        return frames
