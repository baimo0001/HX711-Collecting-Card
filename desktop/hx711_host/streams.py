# SPDX-License-Identifier: MIT
"""Byte streams for physical ports and the built-in demonstration."""

import math
import os
import random
import time
from typing import Protocol

import serial
from serial.tools import list_ports

from .protocol import HEADER


class ByteStream(Protocol):
    def read_chunk(self) -> bytes: ...
    def close(self) -> None: ...


def available_ports() -> list[tuple[str, str]]:
    return [(port.device, port.description) for port in sorted(list_ports.comports())]


class SerialStream:
    def __init__(self, device: str, baud_rate: int):
        self._port = serial.Serial(
            baudrate=baud_rate, bytesize=serial.EIGHTBITS, parity=serial.PARITY_NONE,
            stopbits=serial.STOPBITS_ONE, timeout=0.1, xonxoff=False, rtscts=False,
            dsrdtr=False, exclusive=True if os.name == "posix" else None,
        )
        self._port.port = device
        self._port.dtr = False
        self._port.rts = False
        self._port.open()

    def read_chunk(self) -> bytes:
        return self._port.read(min(self._port.in_waiting or 1, 4096))

    def close(self):
        self._port.close()


class DemoStream:
    SAMPLE_RATE_HZ = 80

    def __init__(self):
        self._index = 0
        self._next = time.monotonic()
        self._random = random.Random(711)
        self._preamble = f"\n{HEADER}\r\n".encode("ascii")

    def read_chunk(self) -> bytes:
        if self._preamble:
            preamble, self._preamble = self._preamble, b""
            return preamble

        time.sleep(max(0, self._next - time.monotonic()))
        t = self._index / self.SAMPLE_RATE_HZ
        level = 65 if int(t / 5) % 2 else 0
        force = level + 23 * math.sin(t * 1.8) + self._random.gauss(0, 3.2)
        net = round(force * 108)
        self._index += 1
        self._next = max(self._next + 1 / self.SAMPLE_RATE_HZ, time.monotonic())
        return f"{round(t * 1000)},{250000 + net},{net},{net / 108:.3f}\r\n".encode("ascii")

    def close(self):
        pass
