"""Display units for pressure, length, and time.

Internal storage stays PSI, centimeters, and the recording's time unit.
The toolbar unit system only changes what the table, spins, and exports show.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from pypsi.io_csv import time_to_seconds

# Pressure factors convert from PSI to the display unit.
PRESSURE_UNITS = (
    ("psi", "PSI", 1.0),
    ("kPa", "kPa", 6.894757293168),
    ("MPa", "MPa", 0.006894757293168),
    ("Pa", "Pa", 6894.757293168),
    ("bar", "bar", 0.06894757293168),
    ("atm", "atm", 0.068045963779),
    ("mmHg", "mmHg", 51.714932571),
)

# Length factors convert from centimeters to the display unit.
LENGTH_UNITS = (
    ("mm", "mm", 10.0),
    ("cm", "cm", 1.0),
    ("m", "m", 0.01),
    ("in", "in", 1.0 / 2.54),
)

TIME_UNITS = (
    ("us", "µs"),
    ("ms", "ms"),
    ("s", "s"),
)

DEFAULT_PRESSURE = "psi"
DEFAULT_LENGTH = "cm"
DEFAULT_TIME = "ms"


@dataclass(frozen=True)
class UnitSystem:
    key: str
    name: str
    pressure: str
    length: str
    time: str


UNIT_SYSTEMS = (
    UnitSystem("lab", "Lab", "psi", "cm", "ms"),
    UnitSystem("ips", "IPS", "psi", "in", "s"),
    UnitSystem("mmgs", "MMGS", "kPa", "mm", "s"),
    UnitSystem("cgs", "CGS", "kPa", "cm", "s"),
    UnitSystem("mks", "MKS", "Pa", "m", "s"),
)
CUSTOM_SYSTEM = "custom"


def pressure_keys() -> tuple[str, ...]:
    return tuple(key for key, _symbol, _factor in PRESSURE_UNITS)


def length_keys() -> tuple[str, ...]:
    return tuple(key for key, _symbol, _factor in LENGTH_UNITS)


def time_keys() -> tuple[str, ...]:
    return tuple(key for key, _symbol in TIME_UNITS)


def pressure_symbol(unit: str) -> str:
    for key, symbol, _factor in PRESSURE_UNITS:
        if key == unit:
            return symbol
    return PRESSURE_UNITS[0][1]


def length_symbol(unit: str) -> str:
    for key, symbol, _factor in LENGTH_UNITS:
        if key == unit:
            return symbol
    return unit or "cm"


def time_symbol(unit: str) -> str:
    for key, symbol in TIME_UNITS:
        if key == unit:
            return symbol
    return unit or "ms"


def normalize_pressure(unit: str | None) -> str:
    key = str(unit or DEFAULT_PRESSURE).strip()
    aliases = {"PSI": "psi", "psi": "psi"}
    key = aliases.get(key, key)
    return key if key in pressure_keys() else DEFAULT_PRESSURE


def normalize_length(unit: str | None) -> str:
    key = str(unit or DEFAULT_LENGTH).strip()
    aliases = {"inch": "in", "inches": "in", "cm": "cm"}
    key = aliases.get(key, key)
    return key if key in length_keys() else DEFAULT_LENGTH


def normalize_time(unit: str | None) -> str:
    key = str(unit or DEFAULT_TIME).strip().lower().replace("µ", "u").replace("μ", "u")
    aliases = {
        "msec": "ms",
        "sec": "s",
        "second": "s",
        "seconds": "s",
        "usec": "us",
        "µs": "us",
        "μs": "us",
    }
    key = aliases.get(key, key)
    return key if key in time_keys() else DEFAULT_TIME


def convert_pressure(psi_value: float, unit: str) -> float:
    if not math.isfinite(psi_value):
        return math.nan
    factor = next((item[2] for item in PRESSURE_UNITS if item[0] == unit), 1.0)
    return float(psi_value) * factor


def convert_length(cm_value: float, unit: str) -> float:
    if not math.isfinite(cm_value):
        return math.nan
    factor = next((item[2] for item in LENGTH_UNITS if item[0] == unit), 1.0)
    return float(cm_value) * factor


def length_to_cm(display_value: float, unit: str) -> float:
    if not math.isfinite(display_value):
        return math.nan
    factor = next((item[2] for item in LENGTH_UNITS if item[0] == unit), 1.0)
    if factor == 0:
        return math.nan
    return float(display_value) / factor


def convert_time(value: float, from_unit: str, to_unit: str) -> float:
    if not math.isfinite(value):
        return math.nan
    if not from_unit or not to_unit:
        return float(value)
    seconds = time_to_seconds(value, from_unit)
    per_display = time_to_seconds(1.0, to_unit)
    if not math.isfinite(seconds) or not math.isfinite(per_display) or per_display == 0:
        return float(value)
    return seconds / per_display


def convert_speed(speed_cm_s: float, length_unit: str) -> float:
    """Convert cm/s into display-length per second."""
    return convert_length(speed_cm_s, length_unit)


def speed_symbol(length_unit: str) -> str:
    return f"{length_symbol(length_unit)}/s"


def system_key(pressure: str, length: str, time: str) -> str:
    for system in UNIT_SYSTEMS:
        if system.pressure == pressure and system.length == length and system.time == time:
            return system.key
    return CUSTOM_SYSTEM


def system_label(system: UnitSystem) -> str:
    return (
        f"{system.name}  ("
        f"{pressure_symbol(system.pressure)} · "
        f"{length_symbol(system.length)} · "
        f"{time_symbol(system.time)})"
    )
