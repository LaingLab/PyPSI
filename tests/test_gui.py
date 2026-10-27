from pathlib import Path

import pytest
from PySide6.QtCore import QSettings

from pressure_regions.gui import MainWindow, format_value
from pressure_regions.measure import measure_window

REAL = Path(r"\\130.74.60.149\lainglab\Lab Members\Esau\101925_PilotTest\10-190210.csv")


def _window(tmp_path: Path, qapp) -> MainWindow:
    settings = QSettings(str(tmp_path / "gui.ini"), QSettings.Format.IniFormat)
    window = MainWindow(settings)
    window.resize(1100, 700)
    window.show()
    qapp.processEvents()
    return window


def _header_map(window: MainWindow) -> dict[str, int]:
    return {
        window.results.horizontalHeaderItem(column).text(): column
        for column in range(window.results.columnCount())
    }


def _write_trace(path: Path) -> None:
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


def test_analyze_reports_mean_and_max_for_both_channels(tmp_path: Path, qapp) -> None:
    path = tmp_path / "trace.csv"
    _write_trace(path)
    window = _window(tmp_path, qapp)
    assert window.load_file(path)
    window.add_region(3.5, 0.5, name="Peak")
    qapp.processEvents()
    window.analyze()
    qapp.processEvents()
    headers = _header_map(window)
    assert window.results.rowCount() == 2
    assert window.results.item(0, headers["Region"]).text() == "Peak"
    assert window.results.item(0, headers["Channel"]).text() == "Channel A"
    assert window.results.item(0, headers["Mean (mV)"]).text() == format_value((10 + 5 + 1) / 3)
    assert window.results.item(0, headers["Max (mV)"]).text() == format_value(10)
    assert window.results.item(0, headers["Time of max (ms)"]).text() == format_value(1)
    assert window.results.item(1, headers["Channel"]).text() == "Channel B"
    assert window.results.item(1, headers["Max (mV)"]).text() == format_value(8)
    assert window.results.item(1, headers["Time of max (ms)"]).text() == format_value(2)
    assert len(window.markers.getData()[0]) == 2

    window.max_box.setChecked(False)
    qapp.processEvents()
    headers = _header_map(window)
    assert "Max (mV)" not in headers
    assert "Mean (mV)" in headers
    assert window.markers.getData()[0] is None or len(window.markers.getData()[0]) == 0
    window.close()
    window.deleteLater()
    qapp.processEvents()


def test_moving_a_region_and_drawing_one_update_the_list(tmp_path: Path, qapp) -> None:
    path = tmp_path / "trace.csv"
    _write_trace(path)
    window = _window(tmp_path, qapp)
    assert window.load_file(path)
    window.add_region(1, 2, name="Moved")
    window.regions[0].item.setRegion((1.5, 3.25))
    qapp.processEvents()
    assert window.regions[0].start == pytest.approx(1.5)
    assert window.regions[0].end == pytest.approx(3.25)
    assert "1.500000" in window.region_list.item(0).text()
    before = len(window.regions)
    window._on_drawn(1.0, 1.0)
    assert len(window.regions) == before
    window._on_drawn(0.25, 0.75)
    assert len(window.regions) == before + 1
    assert window.regions[-1].start == pytest.approx(0.25)
    assert window.regions[-1].end == pytest.approx(0.75)
    window.close()
    window.deleteLater()
    qapp.processEvents()


def test_regions_survive_opening_another_file(tmp_path: Path, qapp) -> None:
    first = tmp_path / "first.csv"
    second = tmp_path / "second.csv"
    _write_trace(first)
    _write_trace(second)
    window = _window(tmp_path, qapp)
    assert window.load_file(first)
    window.add_region(1, 2, name="Keep me")
    window.analyze()
    assert window.load_file(second)
    assert [region.name for region in window.regions] == ["Keep me"]
    assert window.results.rowCount() == 0
    window.analyze()
    assert window.results.item(0, 0).text() == "second.csv"
    window.close()
    window.deleteLater()
    qapp.processEvents()


@pytest.mark.skipif(not REAL.exists(), reason="lab share is not mounted")
def test_gui_measures_the_pilot_file(tmp_path: Path, qapp) -> None:
    window = _window(tmp_path, qapp)
    assert window.load_file(REAL)
    qapp.processEvents()
    assert len(window.curves) == 2
    window.add_region(-0.5, 1.0, name="Blast")
    window.analyze()
    qapp.processEvents()
    recording = window.recording
    assert recording is not None
    expected = measure_window(recording.time, recording.values[:, 0], -0.5, 1.0)
    headers = _header_map(window)
    assert window.results.item(0, headers["Samples"]).text() == str(expected.n)
    assert window.results.item(0, headers["Mean (mV)"]).text() == format_value(expected.mean)
    assert window.results.item(0, headers["Max (mV)"]).text() == format_value(expected.maximum)
    assert window.results.item(0, headers["Time of max (ms)"]).text() == format_value(expected.time_of_max)
    window.close()
    window.deleteLater()
    qapp.processEvents()
