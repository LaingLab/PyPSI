"""Sample statistics inside a time window.

Bounds are inclusive: a sample is included when its time is on either edge.
That matches a Clampfit cursor pair. When the maximum value occurs more than
once, the earliest sample is reported.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class WindowStats:
    n: int
    mean: float
    maximum: float
    time_of_max: float


def _empty() -> WindowStats:
    return WindowStats(0, math.nan, math.nan, math.nan)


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
