"""Sample statistics inside a time window.

Bounds are inclusive: a sample is included when its time is on either edge.
That matches a Clampfit cursor pair. When the maximum value occurs more than
once, the earliest sample is reported.

Recorded millivolts are converted to PSI of Wave as:
mean_mV × (1 / AMPLIFIER_GAIN) × (1 PSI / k mV).
The 16× gain is divided out first. k is millivolts per PSI from the
calibration points (transducer millivolts, before that gain).
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

from pressure_regions.io_csv import time_to_seconds

AMPLIFIER_GAIN = 16.0
DEFAULT_MV_PER_PSI = 0.51
DEFAULT_CALIBRATION = ((1.0, DEFAULT_MV_PER_PSI),)


@dataclass(frozen=True)
class WindowStats:
    n: int
    mean: float
    maximum: float
    time_of_max: float


def _empty() -> WindowStats:
    return WindowStats(0, math.nan, math.nan, math.nan)


def mv_to_psi(
    millivolts: float,
    *,
    gain: float = AMPLIFIER_GAIN,
    mv_per_psi: float = DEFAULT_MV_PER_PSI,
) -> float:
    """Convert a recorded millivolt reading to PSI of Wave."""
    if not math.isfinite(millivolts) or gain == 0 or mv_per_psi == 0:
        return math.nan
    return float(millivolts) * (1.0 / gain) * (1.0 / mv_per_psi)


def mv_per_psi_from_points(
    psi: Sequence[float],
    millivolts: Sequence[float],
) -> float:
    """Millivolts per PSI from a through-origin fit of calibration points."""
    pressures = np.asarray(psi, dtype=np.float64).reshape(-1)
    volts = np.asarray(millivolts, dtype=np.float64).reshape(-1)
    if pressures.size == 0 or pressures.size != volts.size:
        return math.nan
    finite = np.isfinite(pressures) & np.isfinite(volts)
    pressures = pressures[finite]
    volts = volts[finite]
    denom = float(np.dot(pressures, pressures))
    if denom == 0:
        return math.nan
    return float(np.dot(pressures, volts) / denom)


@dataclass(frozen=True)
class WaveSpeed:
    time_t1: float
    time_t2: float
    delta_seconds: float
    distance_cm: float
    speed_cm_s: float


def wave_speed(
    time_t1: float,
    time_t2: float,
    distance_cm: float,
    time_unit: str,
) -> WaveSpeed:
    """Wave speed from two inflection times and transducer spacing.

    Times are converted to seconds from `time_unit`. Speed is
    spacing_cm / |t1 − t2| in cm/s. `delta_seconds` is t1 − t2 as signed
    transit time.
    """
    t1_s = time_to_seconds(time_t1, time_unit)
    t2_s = time_to_seconds(time_t2, time_unit)
    delta = t1_s - t2_s
    span = abs(delta)
    if (
        not math.isfinite(span)
        or span == 0
        or not math.isfinite(distance_cm)
        or distance_cm == 0
    ):
        speed = math.nan
    else:
        speed = float(distance_cm) / span
    return WaveSpeed(
        time_t1=float(time_t1),
        time_t2=float(time_t2),
        delta_seconds=float(delta) if math.isfinite(delta) else math.nan,
        distance_cm=float(distance_cm),
        speed_cm_s=speed,
    )


def parse_calibration_text(text: str) -> list[tuple[float, float]]:
    """Read known PSI, mV pairs. A header row is skipped."""
    points: list[tuple[float, float]] = []
    for line in text.splitlines():
        if not line.strip():
            continue
        fields = [part.strip() for part in line.replace(";", ",").split(",")]
        if len(fields) < 2:
            continue
        try:
            pressure = float(fields[0])
            millivolts = float(fields[1])
        except ValueError:
            continue
        if math.isfinite(pressure) and math.isfinite(millivolts):
            points.append((pressure, millivolts))
    return points


def measure_window(
    time: np.ndarray,
    values: np.ndarray,
    start: float,
    end: float,
    *,
    monotonic: bool = True,
) -> WindowStats:
    """Mean and maximum of `values` where `time` is inside `[start, end]`."""
    lo, hi = (float(start), float(end)) if start <= end else (float(end), float(start))
    if time.size == 0 or values.size == 0:
        return _empty()
    if monotonic:
        i0 = int(np.searchsorted(time, lo, side="left"))
        i1 = int(np.searchsorted(time, hi, side="right"))
        segment_t = time[i0:i1]
        segment_v = values[i0:i1]
    else:
        mask = (time >= lo) & (time <= hi)
        segment_t = time[mask]
        segment_v = values[mask]
    finite = np.isfinite(segment_v) & np.isfinite(segment_t)
    if not np.any(finite):
        return _empty()
    segment_t = segment_t[finite]
    segment_v = segment_v[finite]
    index = int(np.argmax(segment_v))
    return WindowStats(
        n=int(segment_v.size),
        mean=float(segment_v.mean()),
        maximum=float(segment_v[index]),
        time_of_max=float(segment_t[index]),
    )
