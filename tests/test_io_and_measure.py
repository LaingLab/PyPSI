import math
from pathlib import Path

import numpy as np
import pytest

from pressure_regions.io_csv import load_recording
from pressure_regions.io_csv import time_to_seconds
from pressure_regions.measure import (
    AMPLIFIER_GAIN,
    DEFAULT_MV_PER_PSI,
    measure_window,
    mv_per_psi_from_points,
    mv_to_psi,
    parse_calibration_text,
    wave_speed,
)

REAL = Path(r"\\130.74.60.149\lainglab\Lab Members\Esau\101925_PilotTest\10-190210.csv")
EXTENDED = Path(r"\\130.74.60.149\lainglab\Lab Members\Esau\101925_PilotTest\10-190153.csv")


def test_standard_header_and_inclusive_window(tmp_path: Path) -> None:
    path = tmp_path / "trace.csv"
    path.write_text(
        "Time,Channel A,Channel B\n"
        "(ms),(mV),(mV)\n"
        "0,0,1\n"
        "1,10,2\n"
        "2,5,8\n"
        "3,1,3\n"
        "4,0,0\n",
        encoding="utf-8",
    )
    recording = load_recording(path)
    assert recording.channel_names == ["Channel A", "Channel B"]
    assert recording.time_unit == "ms"
    assert recording.signal_units == ["mV", "mV"]
    assert recording.n == 5
    assert recording.monotonic
    stats = measure_window(recording.time, recording.values[:, 0], 3.5, 0.5)
    assert stats.n == 3
    assert stats.mean == pytest.approx((10 + 5 + 1) / 3)
    assert stats.maximum == pytest.approx(10)
    assert stats.time_of_max == pytest.approx(1)
    other = measure_window(recording.time, recording.values[:, 1], 0.5, 3.5)
    assert other.maximum == pytest.approx(8)
    assert other.time_of_max == pytest.approx(2)


def test_edges_are_inclusive_and_empty_window_is_blank() -> None:
    time = np.array([0.0, 1.0, 2.0, 3.0])
    values = np.array([0.0, 1.0, 2.0, 3.0])
    stats = measure_window(time, values, 1, 2)
    assert stats.n == 2
    assert stats.mean == pytest.approx(1.5)
    assert stats.maximum == pytest.approx(2)
    assert stats.time_of_max == pytest.approx(2)
    empty = measure_window(time, values, 20, 21)
    assert empty.n == 0
    assert math.isnan(empty.mean)
    assert math.isnan(empty.maximum)


def test_extended_sheet_keeps_only_transducer_columns(tmp_path: Path) -> None:
    path = tmp_path / "extended.csv"
    path.write_text(
        "Time,Channel A,Channel B,,,,,,,,,,\n"
        "(ms),(mV),(mV),Conv A,Conv B,Adjusted\n"
        "\n"
        "-2,1.5,-3,9,9,0\n"
        "-1,2.5,-4,8,8,Average Blast PSI\n"
        "junk,row,here\n"
        "0,3.5,-5,7,7,1\n",
        encoding="utf-8",
    )
    recording = load_recording(path)
    assert recording.n_channels == 2
    assert recording.n == 3
    assert recording.skipped_rows == 1
    assert recording.values[:, 0].tolist() == pytest.approx([1.5, 2.5, 3.5])
    assert recording.values[:, 1].tolist() == pytest.approx([-3, -4, -5])
    assert recording.sample_rate_hz == pytest.approx(1000.0)


def test_recorded_millivolts_convert_to_psi_of_wave() -> None:
    scale = AMPLIFIER_GAIN * DEFAULT_MV_PER_PSI
    assert scale == pytest.approx(8.16)
    assert mv_to_psi(8.16) == pytest.approx(1.0)
    plateau = (10 + 5 + 1) / 3
    assert mv_to_psi(plateau) == pytest.approx(plateau * (1 / 16) * (1 / 0.51))
    assert mv_to_psi(plateau, mv_per_psi=1.0) == pytest.approx(plateau / 16)
    assert math.isnan(mv_to_psi(math.nan))


def test_calibration_points_set_millivolts_per_psi() -> None:
    assert mv_per_psi_from_points([1.0], [0.51]) == pytest.approx(0.51)
    assert mv_per_psi_from_points([10.0, 20.0], [5.1, 10.2]) == pytest.approx(0.51)
    assert math.isnan(mv_per_psi_from_points([0.0], [0.51]))
    text = "PSI,mV\n1,0.51\n2,1.02\n"
    assert parse_calibration_text(text) == [(1.0, 0.51), (2.0, 1.02)]


def test_wave_speed_is_spacing_over_transit_time() -> None:
    assert time_to_seconds(1.0, "ms") == pytest.approx(0.001)
    result = wave_speed(1.0, 0.0, 2.0, "ms")
    assert result.delta_seconds == pytest.approx(0.001)
    assert result.speed_cm_s == pytest.approx(2000.0)
    later = wave_speed(0.0, 1.0, 2.0, "ms")
    assert later.delta_seconds == pytest.approx(-0.001)
    assert later.speed_cm_s == pytest.approx(2000.0)
    assert math.isnan(wave_speed(1.0, 1.0, 2.0, "ms").speed_cm_s)
    assert math.isnan(wave_speed(1.0, 0.0, 0.0, "ms").speed_cm_s)


def test_tied_maximum_reports_the_earliest_time() -> None:
    time = np.array([0.0, 1.0, 2.0, 3.0])
    values = np.array([1.0, 4.0, 4.0, 0.0])
    stats = measure_window(time, values, 0, 3)
    assert stats.maximum == pytest.approx(4)
    assert stats.time_of_max == pytest.approx(1)


@pytest.mark.skipif(not REAL.exists(), reason="lab share is not mounted")
def test_pilot_file_matches_known_layout() -> None:
    recording = load_recording(REAL)
    assert recording.n == 416671
    assert recording.n_channels == 2
    assert recording.channel_names == ["Channel A", "Channel B"]
    assert recording.time_unit == "ms"
    assert recording.signal_units == ["mV", "mV"]
    assert recording.time[0] == pytest.approx(-2.00002595)
    assert recording.time[-1] == pytest.approx(8.0000534)
    assert recording.monotonic
    assert recording.sample_rate_hz == pytest.approx(1 / (2.4e-5 * 1e-3), rel=1e-4)
    stats = measure_window(recording.time, recording.values[:, 0], recording.time[0], recording.time[-1])
    assert stats.n == recording.n
    assert stats.maximum == pytest.approx(float(np.max(recording.values[:, 0])))
    assert stats.mean == pytest.approx(float(np.mean(recording.values[:, 0])))


@pytest.mark.skipif(not EXTENDED.exists(), reason="lab share is not mounted")
def test_sibling_file_with_extra_columns() -> None:
    recording = load_recording(EXTENDED)
    assert recording.n == 416671
    assert recording.n_channels == 2
    assert recording.channel_names == ["Channel A", "Channel B"]
    assert recording.time[0] == pytest.approx(-2.00003069)
    assert recording.values[0, 0] == pytest.approx(-0.39674062)
    assert recording.values[0, 1] == pytest.approx(-1.05594051)
