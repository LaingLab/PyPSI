from pathlib import Path

import pytest
from PySide6.QtCore import QSettings, Qt

from pypsi.gui import (
    OUTPUT_BOTH,
    OUTPUT_MV,
    OUTPUT_PSI,
    CalibrationDialog,
    MainWindow,
    OutputUnitsDialog,
    copy_legacy_settings,
    format_value,
)
from pypsi.measure import measure_window, mv_to_psi
from pypsi.units import convert_length, convert_pressure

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
    window.analyze(output=OUTPUT_BOTH)
    qapp.processEvents()
    headers = _header_map(window)
    assert window.results.rowCount() == 2
    assert window.results.item(0, headers["Region"]).text() == "Peak"
    assert window.results.item(0, headers["Channel"]).text() == "Channel A"
    mean_a = (10 + 5 + 1) / 3
    assert window.results.item(0, headers["Mean (mV)"]).text() == format_value(mean_a)
    assert window.results.item(0, headers["Mean (PSI)"]).text() == format_value(mv_to_psi(mean_a))
    assert window.results.item(0, headers["Max (mV)"]).text() == format_value(10)
    assert window.results.item(0, headers["Max (PSI)"]).text() == format_value(mv_to_psi(10))
    assert window.results.item(0, headers["Time of max (ms)"]).text() == format_value(1)
    assert window.results.item(1, headers["Channel"]).text() == "Channel B"
    assert window.results.item(1, headers["Max (mV)"]).text() == format_value(8)
    assert window.results.item(1, headers["Max (PSI)"]).text() == format_value(mv_to_psi(8))
    assert window.results.item(1, headers["Time of max (ms)"]).text() == format_value(2)
    assert len(window.markers.getData()[0]) == 2

    window.max_box.setChecked(False)
    qapp.processEvents()
    headers = _header_map(window)
    assert "Max (mV)" not in headers
    assert "Max (PSI)" not in headers
    assert "Mean (mV)" in headers
    assert "Mean (PSI)" in headers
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
    window.analyze(output=OUTPUT_BOTH)
    assert window.load_file(second)
    assert [region.name for region in window.regions] == ["Keep me"]
    assert window.results.rowCount() == 0
    window.analyze(output=OUTPUT_BOTH)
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
    window.analyze(output=OUTPUT_BOTH, save=False)
    qapp.processEvents()
    recording = window.recording
    assert recording is not None
    expected = measure_window(recording.time, recording.values[:, 0], -0.5, 1.0)
    headers = _header_map(window)
    assert window.results.item(0, headers["Samples"]).text() == str(expected.n)
    assert window.results.item(0, headers["Mean (mV)"]).text() == format_value(expected.mean)
    assert window.results.item(0, headers["Mean (PSI)"]).text() == format_value(mv_to_psi(expected.mean))
    assert window.results.item(0, headers["Max (mV)"]).text() == format_value(expected.maximum)
    assert window.results.item(0, headers["Max (PSI)"]).text() == format_value(mv_to_psi(expected.maximum))
    assert window.results.item(0, headers["Time of max (ms)"]).text() == format_value(expected.time_of_max)
    window.close()
    window.deleteLater()
    qapp.processEvents()


def test_inserted_calibration_sets_psi_conversion(tmp_path: Path, qapp) -> None:
    path = tmp_path / "trace.csv"
    _write_trace(path)
    window = _window(tmp_path, qapp)
    assert window.load_file(path)
    window.add_region(0.5, 3.5, name="Plateau")
    window.analyze(output=OUTPUT_BOTH)
    qapp.processEvents()
    mean_a = (10 + 5 + 1) / 3
    headers = _header_map(window)
    assert window.results.item(0, headers["mV / PSI"]).text() == format_value(0.51)
    assert window.results.item(0, headers["Mean (PSI)"]).text() == format_value(mv_to_psi(mean_a))
    assert window.set_calibration([(10.0, 5.1), (20.0, 10.2)])
    qapp.processEvents()
    assert window.mv_per_psi == pytest.approx(0.51)
    assert window.set_calibration([(1.0, 1.02)])
    qapp.processEvents()
    headers = _header_map(window)
    assert window.mv_per_psi == pytest.approx(1.02)
    assert window.results.item(0, headers["mV / PSI"]).text() == format_value(1.02)
    assert window.results.item(0, headers["Mean (PSI)"]).text() == format_value(
        mv_to_psi(mean_a, mv_per_psi=1.02)
    )
    assert "1.020000 mV" in window.conversion_label.text()
    window.close()
    window.deleteLater()
    qapp.processEvents()


def test_calibration_dialog_and_settings_keep_points(tmp_path: Path, qapp) -> None:
    settings_path = tmp_path / "gui.ini"
    settings = QSettings(str(settings_path), QSettings.Format.IniFormat)
    window = MainWindow(settings)
    window.show()
    qapp.processEvents()
    assert window.set_calibration([(5.0, 2.0)])
    dialog = CalibrationDialog(window, window.calibration_points)
    assert dialog.points() == [(5.0, 2.0)]
    assert dialog.mv_per_psi() == pytest.approx(0.4)
    dialog.close()
    dialog.deleteLater()
    window.close()
    window.deleteLater()
    qapp.processEvents()
    again = MainWindow(QSettings(str(settings_path), QSettings.Format.IniFormat))
    again.show()
    qapp.processEvents()
    assert again.calibration_points == [(5.0, 2.0)]
    assert again.mv_per_psi == pytest.approx(0.4)
    again.close()
    again.deleteLater()
    qapp.processEvents()


def test_analyze_popup_can_write_mv_psi_or_both(tmp_path: Path, qapp) -> None:
    path = tmp_path / "trace.csv"
    _write_trace(path)
    window = _window(tmp_path, qapp)
    assert window.load_file(path)
    window.add_region(0.5, 3.5, name="Plateau")
    mean_a = (10 + 5 + 1) / 3
    window.analyze(output=OUTPUT_MV)
    qapp.processEvents()
    headers = _header_map(window)
    assert "Mean (mV)" in headers
    assert "Max (mV)" in headers
    assert "Mean (PSI)" not in headers
    assert "Max (PSI)" not in headers
    assert "mV / PSI" not in headers
    assert window.results.item(0, headers["Mean (mV)"]).text() == format_value(mean_a)
    window.analyze(output=OUTPUT_PSI)
    qapp.processEvents()
    headers = _header_map(window)
    assert "Mean (PSI)" in headers
    assert "Max (PSI)" in headers
    assert "mV / PSI" in headers
    assert "Mean (mV)" not in headers
    assert "Max (mV)" not in headers
    assert window.results.item(0, headers["Mean (PSI)"]).text() == format_value(mv_to_psi(mean_a))
    dialog = OutputUnitsDialog(window, OUTPUT_PSI)
    assert dialog.choice() == OUTPUT_PSI
    dialog.both_radio.setChecked(True)
    assert dialog.choice() == OUTPUT_BOTH
    dialog.close()
    dialog.deleteLater()
    window.close()
    window.deleteLater()
    qapp.processEvents()


def test_region_is_measured_on_its_assigned_channel(tmp_path: Path, qapp) -> None:
    path = tmp_path / "trace.csv"
    _write_trace(path)
    window = _window(tmp_path, qapp)
    assert window.load_file(path)
    window.add_region(0.5, 3.5, name="A plateau", channel="Channel A")
    qapp.processEvents()
    assert "Channel A" in window.region_list.item(0).text()
    assert window.channel_combo.currentData() == "Channel A"
    window.analyze(output=OUTPUT_BOTH)
    qapp.processEvents()
    headers = _header_map(window)
    assert window.results.rowCount() == 1
    assert window.results.item(0, headers["Region"]).text() == "A plateau"
    assert window.results.item(0, headers["Channel"]).text() == "Channel A"
    assert window.results.item(0, headers["Max (mV)"]).text() == format_value(10)

    window.add_region(0.5, 3.5, name="B plateau", channel="Channel B")
    qapp.processEvents()
    window.analyze(output=OUTPUT_BOTH)
    qapp.processEvents()
    headers = _header_map(window)
    assert window.results.rowCount() == 2
    channels = {
        window.results.item(row, headers["Channel"]).text()
        for row in range(window.results.rowCount())
    }
    assert channels == {"Channel A", "Channel B"}
    assert window.results.item(1, headers["Max (mV)"]).text() == format_value(8)

    window.channel_combo.setCurrentIndex(window.channel_combo.findData("Channel A"))
    qapp.processEvents()
    assert window.regions[1].channel == "Channel A"
    window.analyze(output=OUTPUT_MV)
    qapp.processEvents()
    headers = _header_map(window)
    assert window.results.rowCount() == 2
    assert window.results.item(0, headers["Channel"]).text() == "Channel A"
    assert window.results.item(1, headers["Channel"]).text() == "Channel A"
    window.close()
    window.deleteLater()
    qapp.processEvents()


def test_moment_stamps_give_wave_speed_from_spacing_and_times(tmp_path: Path, qapp) -> None:
    path = tmp_path / "trace.csv"
    _write_trace(path)
    window = _window(tmp_path, qapp)
    assert window.load_file(path)
    window.add_stamp(1.0, name="T1 inflection", channel="Channel A")
    window.add_stamp(3.0, name="T2 inflection", channel="Channel B")
    window.distance_spin.setValue(2.0)
    qapp.processEvents()
    assert window.stamps[0].time == pytest.approx(1.0)
    assert window.stamps[1].time == pytest.approx(3.0)
    assert "Channel A" in window.stamp_list.item(0).text()
    speed = window._wave_speed()
    assert speed is not None
    assert speed.delta_seconds == pytest.approx((1.0 - 3.0) * 1e-3)
    assert speed.speed_cm_s == pytest.approx(2.0 / 0.002)
    window.analyze(output=OUTPUT_MV)
    qapp.processEvents()
    headers = _header_map(window)
    assert window.results.rowCount() == 1
    assert window.results.item(0, headers["T1 stamp"]).text() == "T1 inflection"
    assert window.results.item(0, headers["T2 stamp"]).text() == "T2 inflection"
    assert window.results.item(0, headers["Wave speed (cm/s)"]).text() == format_value(1000.0)
    window.close()
    window.deleteLater()
    qapp.processEvents()


def test_file_rail_opens_csv_and_analyze_adds_output_tree(tmp_path: Path, qapp) -> None:
    first = tmp_path / "other.csv"
    second = tmp_path / "trace.csv"
    _write_trace(first)
    _write_trace(second)
    window = _window(tmp_path, qapp)
    window.set_folder(tmp_path)
    qapp.processEvents()
    names = [
        window.file_tree.topLevelItem(index).text(0)
        for index in range(window.file_tree.topLevelItemCount())
    ]
    assert names == ["other.csv", "trace.csv"]
    trace_item = window.file_tree.topLevelItem(names.index("trace.csv"))
    assert trace_item is not None
    assert trace_item.childCount() == 0
    window._on_file_item_clicked(trace_item, 0)
    qapp.processEvents()
    assert window.recording is not None
    assert window.recording.path.name == "trace.csv"
    window.add_region(0.5, 3.5, name="Peak")
    window.analyze(output=OUTPUT_BOTH)
    qapp.processEvents()
    outputs = list(tmp_path.glob("trace Analyzed *.csv"))
    assert len(outputs) == 1
    names = [
        window.file_tree.topLevelItem(index).text(0)
        for index in range(window.file_tree.topLevelItemCount())
    ]
    trace_item = window.file_tree.topLevelItem(names.index("trace.csv"))
    assert trace_item is not None
    assert trace_item.childCount() == 1
    assert trace_item.isExpanded()
    child = trace_item.child(0)
    assert child is not None
    assert child.text(0).startswith("trace Analyzed ")
    window._on_file_item_clicked(child, 0)
    qapp.processEvents()
    assert window.results.rowCount() >= 1
    assert "Showing" in window.summary_label.text()
    window.close()
    window.deleteLater()
    qapp.processEvents()


def test_legacy_pressure_regions_settings_copy_into_pypsi(tmp_path: Path) -> None:
    legacy = QSettings(str(tmp_path / "old.ini"), QSettings.Format.IniFormat)
    legacy.setValue("want_mean", False)
    legacy.setValue("regions", "[]")
    current = QSettings(str(tmp_path / "new.ini"), QSettings.Format.IniFormat)
    copy_legacy_settings(current, legacy)
    assert current.value("want_mean") in (False, "false")
    assert current.value("regions") == "[]"
    current.setValue("want_mean", True)
    copy_legacy_settings(current, legacy)
    assert current.value("want_mean") in (True, "true")


def test_compile_summary_writes_one_row_per_analyzed_file(tmp_path: Path, qapp) -> None:
    first = tmp_path / "other.csv"
    second = tmp_path / "trace.csv"
    _write_trace(first)
    _write_trace(second)
    window = _window(tmp_path, qapp)
    window.set_folder(tmp_path)
    window.add_region(0.5, 3.5, name="Peak", channel="Channel A")
    qapp.processEvents()
    assert window.load_file(first)
    window.analyze(output=OUTPUT_MV)
    qapp.processEvents()
    assert window.load_file(second)
    window.analyze(output=OUTPUT_MV)
    qapp.processEvents()
    dest = tmp_path / "Summary 20261201_150000.csv"
    saved = window.compile_summary(dest=dest)
    qapp.processEvents()
    assert saved == dest
    assert dest.is_file()
    headers = _header_map(window)
    assert window.results.rowCount() == 2
    assert window.results.item(0, headers["File"]).text() == "other.csv"
    assert window.results.item(1, headers["File"]).text() == "trace.csv"
    mean_header = "Peak Channel A Mean (mV)"
    max_header = "Peak Channel A Max (mV)"
    assert mean_header in headers
    assert max_header in headers
    mean_a = (10 + 5 + 1) / 3
    assert window.results.item(0, headers[mean_header]).text() == format_value(mean_a)
    assert window.results.item(0, headers[max_header]).text() == format_value(10)
    assert window.results.item(1, headers[mean_header]).text() == format_value(mean_a)
    text = dest.read_text(encoding="utf-8-sig")
    first_line = text.splitlines()[0]
    assert first_line.startswith("File,")
    assert mean_header in first_line
    names = [
        window.file_tree.topLevelItem(index).text(0)
        for index in range(window.file_tree.topLevelItemCount())
    ]
    assert "Summary 20261201_150000.csv" not in names
    window.close()
    window.deleteLater()
    qapp.processEvents()


def test_analysis_pane_resizes_width_and_height(tmp_path: Path, qapp) -> None:
    window = _window(tmp_path, qapp)
    assert window.side_splitter.orientation() == Qt.Orientation.Vertical
    assert window.side_splitter.count() == 2
    window.side_splitter.setSizes([180, 520])
    qapp.processEvents()
    top, bottom = window.side_splitter.sizes()
    assert bottom > top
    assert window.results.minimumHeight() >= 140
    window.resize(1400, 900)
    qapp.processEvents()
    assert window.height() >= 880
    window.close()
    window.deleteLater()
    qapp.processEvents()


def test_toolbar_units_convert_pressure_length_and_time(tmp_path: Path, qapp) -> None:
    path = tmp_path / "trace.csv"
    _write_trace(path)
    window = _window(tmp_path, qapp)
    assert window.load_file(path)
    window.add_region(0.5, 3.5, name="Peak")
    window.analyze(output=OUTPUT_BOTH)
    qapp.processEvents()
    mean_a = (10 + 5 + 1) / 3
    psi = mv_to_psi(mean_a)
    window.set_units(pressure="kPa", length="in", time="s")
    qapp.processEvents()
    headers = _header_map(window)
    assert "Mean (kPa)" in headers
    assert "Mean (PSI)" not in headers
    assert "Time of max (s)" in headers
    assert window.results.item(0, headers["Mean (kPa)"]).text() == format_value(
        convert_pressure(psi, "kPa")
    )
    assert window.results.item(0, headers["Time of max (s)"]).text() == format_value(0.001)
    assert window.distance_spin.suffix().strip() == "in"
    assert window.distance_spin.value() == pytest.approx(convert_length(1.0, "in"))
    assert window.start_spin.value() == pytest.approx(0.0005)
    window.set_units(pressure="psi", length="cm", time="ms")
    qapp.processEvents()
    headers = _header_map(window)
    assert "Mean (PSI)" in headers
    assert window.results.item(0, headers["Mean (PSI)"]).text() == format_value(psi)
    window.close()
    window.deleteLater()
    qapp.processEvents()
