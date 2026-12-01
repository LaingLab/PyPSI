"""Load transducer CSVs.

Column A is time. Columns B and C are signal channels. Later columns are
ignored, so a sheet that also holds conversion notes still opens.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path

import numpy as np

_TIME_TO_SECONDS = {
    "s": 1.0,
    "sec": 1.0,
    "second": 1.0,
    "seconds": 1.0,
    "ms": 1e-3,
    "msec": 1e-3,
    "us": 1e-6,
    "µs": 1e-6,
    "μs": 1e-6,
    "usec": 1e-6,
    "ns": 1e-9,
    "nsec": 1e-9,
}


class LoadError(Exception):
    """The file is missing or is not a time-plus-signals CSV."""


@dataclass
class Recording:
    path: Path
    time: np.ndarray
    values: np.ndarray
    channel_names: list[str]
    time_unit: str
    signal_units: list[str]
    monotonic: bool
    skipped_rows: int = 0

    @property
    def n(self) -> int:
        return int(self.time.shape[0])

    @property
    def n_channels(self) -> int:
        return int(self.values.shape[1])

    @property
    def dt(self) -> float:
        if self.n < 2:
            return math.nan
        return float(np.median(np.diff(self.time)))

    @property
    def sample_rate_hz(self) -> float | None:
        scale = _TIME_TO_SECONDS.get(self.time_unit.lower())
        if scale is None or self.n < 2:
            return None
        step = self.dt
        if not math.isfinite(step) or step <= 0:
            return None
        return 1.0 / (step * scale)

    @property
    def y_unit(self) -> str:
        units = {unit for unit in self.signal_units if unit}
        if len(units) == 1:
            return next(iter(units))
        return ""


def time_to_seconds(value: float, unit: str) -> float:
    """Convert a time value in `unit` to seconds."""
    if not math.isfinite(value):
        return math.nan
    scale = _TIME_TO_SECONDS.get(unit.strip().lower())
    if scale is None:
        return math.nan
    return float(value) * scale


def format_sample_rate(fs_hz: float) -> str:
    if fs_hz >= 1e6:
        return f"{fs_hz / 1e6:.3f} MHz"
    if fs_hz >= 1e3:
        return f"{fs_hz / 1e3:.3f} kHz"
    return f"{fs_hz:.3f} Hz"


def load_recording(path: str | Path) -> Recording:
    path = Path(path)
    if not path.is_file():
        raise LoadError(f"{path} is not a file.")
    try:
        blob = path.read_bytes()
    except OSError as exc:
        raise LoadError(f"Could not read {path.name}: {exc}") from exc
    try:
        text = blob.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = blob.decode("latin-1")
    return _parse_recording(path, text)


def _parse_recording(path: Path, text: str) -> Recording:
    header_rows: list[list[str]] = []
    rows: list[list[float]] = []
    skipped = 0
    width: int | None = None
    for line in text.splitlines():
        if not line.strip():
            continue
        fields = [part.strip() for part in line.split(",", 3)[:3]]
        try:
            numbers = _leading_numbers(fields)
        except ValueError:
            if rows:
                skipped += 1
                continue
            header_rows.append(fields)
            continue
        if width is None:
            width = min(len(numbers), 3)
            if width < 2:
                raise LoadError(f"{path.name} needs a time column and at least one signal column.")
        if len(numbers) < width:
            skipped += 1
            continue
        rows.append(numbers[:width])
    if not rows or width is None:
        raise LoadError(f"{path.name} has no time and signal samples.")
    data = np.asarray(rows, dtype=np.float64)
    time = data[:, 0]
    values = data[:, 1:]
    n_signals = int(values.shape[1])
    time_unit, names, signal_units = _headers(header_rows, n_signals)
    monotonic = True if time.size < 2 else bool(np.all(np.diff(time) > 0))
    return Recording(
        path=path,
        time=time,
        values=values,
        channel_names=names,
        time_unit=time_unit,
        signal_units=signal_units,
        monotonic=monotonic,
        skipped_rows=skipped,
    )


def _leading_numbers(fields: list[str]) -> list[float]:
    if len(fields) < 2 or fields[0] == "" or fields[1] == "":
        raise ValueError("not a sample row")
    numbers = [float(fields[0]), float(fields[1])]
    if len(fields) >= 3 and fields[2] != "":
        numbers.append(float(fields[2]))
    return numbers


def _headers(header_rows: list[list[str]], n_signals: int) -> tuple[str, list[str], list[str]]:
    name_row: list[str] | None = None
    unit_row: list[str] | None = None
    for row in header_rows:
        first = row[0] if row else ""
        if first.startswith("(") or first.startswith("["):
            unit_row = row
        elif name_row is None:
            name_row = row
    time_unit = ""
    signal_units = [""] * n_signals
    if unit_row is not None:
        if unit_row:
            time_unit = _clean_unit(unit_row[0])
        for index in range(n_signals):
            if len(unit_row) > index + 1:
                signal_units[index] = _clean_unit(unit_row[index + 1])
    names = [f"Channel {index + 1}" for index in range(n_signals)]
    if name_row is not None:
        for index in range(n_signals):
            if len(name_row) > index + 1 and name_row[index + 1].strip():
                names[index] = name_row[index + 1].strip()
    return time_unit, names, signal_units


def _clean_unit(text: str) -> str:
    return text.strip().strip("()[]").strip()
