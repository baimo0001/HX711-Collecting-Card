# SPDX-License-Identifier: MIT
"""Fit and save a load-cell calibration referenced to an unloaded reading."""

from dataclasses import dataclass, field
from decimal import Decimal
from hashlib import sha256
import json
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile

from .protocol import INT32_MIN, INT32_MAX


STANDARD_GRAVITY = Decimal("9.80665")
_MAX_MASS_KG = Decimal("100000000")
_NUMBER = re.compile(r"-?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)")


def _decimal(text: str) -> Decimal:
    if not isinstance(text, str) or len(text) > 64 or not _NUMBER.fullmatch(text):
        raise ValueError("请输入十进制数，小数点用英文句点")
    return Decimal(text)


def mass_in_kg(text: str, unit: str) -> Decimal:
    text = text.strip()
    try:
        if len(text) > 32:
            raise ValueError
        mass = _decimal(text)
    except ValueError:
        raise ValueError("请输入已知重量，小数点用英文句点") from None
    if unit == "g":
        mass /= 1000
    elif unit != "kg":
        raise ValueError("重量单位请选择 g 或 kg")
    if not 0 < mass <= _MAX_MASS_KG:
        raise ValueError("加载重量必须大于零，并在标定范围内")
    return mass


@dataclass(frozen=True, slots=True)
class CalibrationPoint:
    mass_kg: Decimal
    average_counts: Decimal
    samples: int

    def __post_init__(self):
        if not self.mass_kg.is_finite() or not 0 <= self.mass_kg <= _MAX_MASS_KG:
            raise ValueError("标定点的重量无效")
        if not self.average_counts.is_finite() or not INT32_MIN <= self.average_counts <= INT32_MAX:
            raise ValueError("标定点的平均去皮计数无效")
        if type(self.samples) is not int or self.samples <= 0:
            raise ValueError("标定点的采样数量无效")

    @property
    def reference_force_n(self) -> Decimal:
        return self.mass_kg * STANDARD_GRAVITY


@dataclass(frozen=True, slots=True)
class CalibrationProfile:
    points: tuple[CalibrationPoint, ...]
    slope: Decimal = field(init=False)

    def __post_init__(self):
        if len(self.points) < 2 or self.points[0].mass_kg != 0:
            raise ValueError("需要一个空载点和至少一个加载点")
        loads = self.points[1:]
        if any(point.mass_kg <= 0 for point in loads):
            raise ValueError("加载点的重量必须大于零")
        changes = [point.average_counts - self.zero_counts for point in loads]
        if 0 in changes:
            raise ValueError("有加载点的平均计数与空载相同，请检查传感器后重新采集")
        if min(changes) < 0 < max(changes):
            raise ValueError("加载点的计数变化方向不一致，请检查加载方向后重新采集")
        # Least squares with the captured unloaded mean fixed at zero force.
        numerator = sum(delta * point.reference_force_n for delta, point in zip(changes, loads))
        denominator = sum(delta * delta for delta in changes)
        object.__setattr__(self, "slope", numerator / denominator)

    @property
    def zero_counts(self) -> Decimal:
        return self.points[0].average_counts

    def force_n(self, net_counts: int | Decimal) -> Decimal:
        difference = net_counts - self.zero_counts
        return difference * self.slope if difference else Decimal(0)

    def residual_n(self, point: CalibrationPoint) -> Decimal:
        return self.force_n(point.average_counts) - point.reference_force_n


def _profile_document(profile: CalibrationProfile) -> dict:
    return {
        "version": 1,
        "input": "net_counts",
        "points": [
            {
                "mass_kg": format(point.mass_kg, "f"),
                "average_counts": format(point.average_counts, "f"),
                "samples": point.samples,
            }
            for point in profile.points
        ],
    }


def calibration_id(profile: CalibrationProfile) -> str:
    data = json.dumps(_profile_document(profile), sort_keys=True, separators=(",", ":"))
    return sha256(data.encode("utf-8")).hexdigest()


def save_calibration(destination: Path, profile: CalibrationProfile):
    temporary_path = None
    try:
        with NamedTemporaryFile(
            mode="w", encoding="utf-8", newline="\n", prefix=".hx711-cal-", suffix=".tmp",
            dir=destination.parent, delete=False,
        ) as stream:
            temporary_path = Path(stream.name)
            json.dump(_profile_document(profile), stream, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary_path, destination)
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)


def load_calibration(source: Path) -> CalibrationProfile:
    try:
        with source.open(encoding="utf-8-sig") as stream:
            text = stream.read(262_145)
        if len(text) > 262_144:
            raise ValueError("文件过大")
        document = json.loads(text)
        if type(document["version"]) is not int or document["version"] != 1 or document["input"] != "net_counts":
            raise ValueError("版本或计数列不匹配")
        points = tuple(
            CalibrationPoint(_decimal(row["mass_kg"]), _decimal(row["average_counts"]), row["samples"])
            for row in document["points"]
        )
        return CalibrationProfile(points)
    except (KeyError, TypeError, ValueError, RecursionError) as error:
        raise ValueError(f"无法读取 HX711 标定档案。{error}") from error
