# SPDX-License-Identifier: MIT
"""Own acquisition and recording independently of the desktop event loop."""

from collections import deque
from contextlib import closing
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from decimal import Decimal
from enum import Enum, auto
import logging
from pathlib import Path
from threading import Event, Lock, Thread
import time
from typing import Callable

from .calibration import CalibrationProfile, calibration_id
from .kalman import KalmanBank, KalmanSettings
from .protocol import LineFramer, Marker, Notice, Sample, device_delta_ms
from .recording import ImpulseResult, Measurement, Recording, ThrustExportResult
from .sampling import SamplingQuality
from .streams import ByteStream

CALIBRATION_SAMPLES = 20
_CALIBRATION_TIMEOUT_SECONDS = 12


class DeviceTimeline:
    def __init__(self):
        self.previous_ms: int | None = None
        self.previous_receipt = 0.0
        self.plot_ms = 0
        self.segment = 1
        self.restart_pending = False

    def advance(self, elapsed_ms: int, received: float) -> int:
        delta = 0
        if self.previous_ms is not None:
            step = None if self.restart_pending else device_delta_ms(self.previous_ms, elapsed_ms)
            if step is None:
                self.segment += 1
                delta = max(1, round((received - self.previous_receipt) * 1000))
            else:
                delta = step
        self.restart_pending = False
        self.previous_ms = elapsed_ms
        self.previous_receipt = received
        self.plot_ms += delta
        return delta


class Connection(Enum):
    IDLE = auto()
    OPENING = auto()
    LIVE = auto()
    CLOSING = auto()


@dataclass(frozen=True, slots=True)
class Snapshot:
    connection: Connection
    connection_id: int
    source: str
    notice: str
    connection_error: str
    record_error: str
    rejected: int
    latest: Measurement | None
    last_received: float | None
    pending: tuple[Measurement, ...]
    recording: bool
    recorded: int
    unsaved: bool


@dataclass(slots=True)
class CalibrationCapture:
    run: tuple[int, int]
    deadline: float
    samples: int = 0
    total_counts: int = 0
    error: str = ""

    @property
    def pending(self) -> bool:
        return self.samples < CALIBRATION_SAMPLES and not self.error

    @property
    def average_counts(self) -> Decimal | None:
        return Decimal(self.total_counts) / self.samples if self.samples == CALIBRATION_SAMPLES else None


class Acquisition:
    def __init__(self):
        self._lock = Lock()
        self._connection = Connection.IDLE
        self._connection_id = 0
        self._source = ""
        self._notice = ""
        self._connection_error = ""
        self._record_error = ""
        self._rejected = 0
        self._latest = None
        self._last_received = None
        self._pending = deque(maxlen=24_000)
        self._stop = Event()
        self._timeline = DeviceTimeline()
        self._filter = None
        self._calibration: CalibrationProfile | None = None
        self._calibration_name = ""
        self._capture: CalibrationCapture | None = None
        self._record = None
        self._recording = False
        self._exporting = False
        self._saved = False

    def snapshot(self, *, drain_plot: bool = False) -> Snapshot:
        with self._lock:
            count = self._record.count if self._record is not None else 0
            snapshot = Snapshot(
                self._connection, self._connection_id, self._source, self._notice,
                self._connection_error, self._record_error, self._rejected, self._latest,
                self._last_received, tuple(self._pending) if drain_plot else (), self._recording, count,
                count > 0 and not self._saved,
            )
            if drain_plot:
                self._pending.clear()
            return snapshot

    def set_filter(self, settings: KalmanSettings | None):
        with self._lock:
            self._filter = KalmanBank(settings) if settings is not None else None

    def set_calibration(self, profile: CalibrationProfile | None, name: str = ""):
        with self._lock:
            if self._recording:
                raise RuntimeError("请结束记录后再切换力值来源")
            if self._capture is not None and self._capture.pending:
                raise RuntimeError("请等待当前标定点采集结束")
            self._calibration_name = " ".join(name.splitlines()).strip() if profile is not None else ""
            if self._calibration != profile:
                self._calibration = profile
                self._latest = None
                self._pending.clear()
                self._reset_filter()

    def start_calibration_capture(self, expected_run: tuple[int, int] | None):
        with self._lock:
            if self._recording:
                raise RuntimeError("请结束记录后再采集标定点")
            if self._connection is not Connection.LIVE or self._source != "serial" or self._last_received is None:
                raise RuntimeError("请先连接采集卡并等待去皮计数出现")
            run = self._connection_id, self._timeline.segment
            if self._timeline.restart_pending or (expected_run is not None and expected_run != run):
                raise RuntimeError("设备连接或去皮已变化，请重新采集空载")
            if self._capture is not None and self._capture.pending:
                raise RuntimeError("正在采集一个标定点")
            self._capture = CalibrationCapture(run, time.monotonic() + _CALIBRATION_TIMEOUT_SECONDS)

    def calibration_capture(self) -> CalibrationCapture | None:
        with self._lock:
            self._expire_calibration_capture(time.monotonic())
            return replace(self._capture) if self._capture is not None else None

    def cancel_calibration_capture(self):
        with self._lock:
            self._capture = None

    def _abort_calibration_capture(self, error: str):
        if self._capture is not None and self._capture.pending:
            self._capture.error = error

    def _expire_calibration_capture(self, now: float):
        if self._capture is not None and now >= self._capture.deadline:
            self._abort_calibration_capture("标定采样超时，请检查串口数据后重试")

    def connect(self, source: str, opener: Callable[[], ByteStream]):
        with self._lock:
            if self._connection is not Connection.IDLE:
                raise RuntimeError("请等待当前连接关闭")
            self._source = source
            self._connection_id += 1
            self._connection = Connection.OPENING
            self._notice = self._connection_error = ""
            self._rejected = 0
            self._latest = self._last_received = None
            self._pending.clear()
            self._timeline = DeviceTimeline()
            self._reset_filter()
            self._stop = Event()
            worker = Thread(target=self._receive, args=(opener,), daemon=True)
            try:
                worker.start()
            except RuntimeError:
                self._connection = Connection.IDLE
                raise

    def disconnect(self):
        with self._lock:
            if self._connection is not Connection.IDLE:
                self._connection = Connection.CLOSING
                self._recording = False
                self._abort_calibration_capture("串口已断开，请重新连接并采集空载")
                self._stop.set()

    def _reset_filter(self):
        if self._filter is not None:
            self._filter = KalmanBank(self._filter.settings)

    def _receive(self, opener: Callable[[], ByteStream]):
        framer = LineFramer()
        failure = ""
        try:
            with closing(opener()) as stream:
                with self._lock:
                    if self._stop.is_set():
                        return
                    self._connection = Connection.LIVE
                while not self._stop.is_set():
                    frames = framer.feed(stream.read_chunk())
                    if frames:
                        with self._lock:
                            if not self._stop.is_set():
                                for frame in frames:
                                    self._handle(frame)
        except (OSError, ValueError) as error:
            failure = str(error) or type(error).__name__
        except Exception as error:
            logging.exception("Unexpected acquisition error")
            failure = str(error) or type(error).__name__
        finally:
            with self._lock:
                self._recording = False
                self._abort_calibration_capture("串口已断开，请重新连接并采集空载")
                if not self._stop.is_set():
                    self._connection_error = failure
                self._connection = Connection.IDLE

    def _handle(self, frame):
        if frame is Marker.INVALID:
            self._rejected += 1
            if self._recording:
                self._record.note_invalid()
            return
        if frame is Marker.HEADER:
            self._timeline.restart_pending = True
            self._notice = ""
            self._abort_calibration_capture("检测到设备重启，请重新采集空载")
            return
        if isinstance(frame, Notice):
            self._notice = frame.text
            return

        sample: Sample = frame
        received = time.monotonic()
        segment_before = self._timeline.segment
        delta = self._timeline.advance(sample.elapsed_ms, received)
        if self._timeline.segment != segment_before:
            self._reset_filter()
            self._abort_calibration_capture("检测到设备重启，请重新采集空载")

        self._expire_calibration_capture(received)
        if self._capture is not None and self._capture.pending:
            self._capture.samples += 1
            self._capture.total_counts += sample.net_counts
        if self._calibration is not None and self._source == "serial":
            sample = replace(sample, force_n=self._calibration.force_n(sample.net_counts))

        settings = self._filter.settings if self._filter is not None else None
        filtered = self._filter.update(sample, delta) if self._filter is not None else None
        measurement = Measurement(sample, self._timeline.plot_ms, self._timeline.segment, filtered)
        self._latest = measurement
        self._last_received = received
        self._pending.append(measurement)
        if self._recording:
            try:
                self._record.append(measurement, datetime.now(timezone.utc), self._source, settings)
            except OSError as error:
                self._recording = False
                self._record_error = str(error) or type(error).__name__

    def start_recording(self):
        with self._lock:
            if self._connection is not Connection.LIVE:
                raise RuntimeError("请先连接串口或启动模拟数据")
            if self._recording or self._exporting:
                raise RuntimeError("已有记录或导出正在进行")
            if self._capture is not None and self._capture.pending:
                raise RuntimeError("请等待当前标定点采集结束")
            calibration = None
            if self._calibration is not None and self._source == "serial":
                name = self._calibration_name or "未命名档案"
                if name.startswith(("=", "+", "-", "@")):
                    name = "'" + name
                calibration = name, calibration_id(self._calibration)
            previous = self._record
            self._record = Recording(calibration)
            if previous is not None:
                previous.close()
            self._recording = True
            self._record_error = ""
            self._saved = False

    def stop_recording(self):
        with self._lock:
            self._recording = False

    def recording_quality(self) -> SamplingQuality:
        with self._lock:
            if self._record is None or not self._record.count:
                raise RuntimeError("请先记录采样数据")
            return self._record.sampling_quality()

    def total_impulse(self) -> ImpulseResult:
        with self._lock:
            if self._recording or self._record is None:
                raise RuntimeError("请先完成一段推力记录")
            if self._record_error:
                raise RuntimeError("本次记录因写入错误中止，请重新记录完整的推力过程")
            return self._record.total_impulse()

    def export_last(self, path: Path, *, thrust_curve: bool = False) -> ThrustExportResult | None:
        with self._lock:
            record = self._record
            if self._recording or self._exporting or record is None or not record.count:
                raise RuntimeError("请先结束含有采样数据的记录")
            if thrust_curve and self._record_error:
                raise RuntimeError("本次记录因写入错误中止，请重新记录完整的推力过程")
            self._exporting = True
        try:
            if thrust_curve:
                return record.export_thrust_curve(path)
            record.export(path)
            with self._lock:
                self._saved = True
        finally:
            with self._lock:
                self._exporting = False

    def close(self):
        self.disconnect()
        with self._lock:
            if self._exporting:
                raise RuntimeError("正在导出，请等待完成")
            if self._record is not None:
                self._record.close()
                self._record = None
