import pytest

from pypsi.units import (
    convert_length,
    convert_pressure,
    convert_speed,
    convert_time,
    length_to_cm,
    pressure_symbol,
    speed_symbol,
    system_key,
)


def test_pressure_length_time_and_speed_convert() -> None:
    assert convert_pressure(1.0, "psi") == 1.0
    assert convert_pressure(1.0, "kPa") == pytest.approx(6.894757293168)
    assert convert_length(2.54, "in") == pytest.approx(1.0)
    assert length_to_cm(1.0, "in") == pytest.approx(2.54)
    assert convert_time(1.0, "ms", "s") == pytest.approx(0.001)
    assert convert_time(0.002, "s", "ms") == pytest.approx(2.0)
    assert convert_speed(2.54, "in") == pytest.approx(1.0)
    assert speed_symbol("in") == "in/s"
    assert pressure_symbol("psi") == "PSI"
    assert system_key("psi", "cm", "ms") == "lab"
    assert system_key("psi", "in", "s") == "ips"
    assert system_key("bar", "cm", "ms") == "custom"
