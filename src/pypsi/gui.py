"""Desktop window for overlaid transducer traces and Clampfit-style search regions."""

from __future__ import annotations

import csv
import json
import math
import sys
from contextlib import contextmanager
from dataclasses import dataclass
from io import StringIO
from pathlib import Path

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import QSettings, Qt, Signal
from PySide6.QtGui import QAction, QColor, QIcon, QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QRadioButton,
    QDoubleSpinBox,
    QScrollArea,
    QSizePolicy,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QToolBar,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from pypsi.files import (
    compile_summary_table,
    list_latest_outputs,
    list_outputs_for,
    list_source_csvs,
    make_analyzed_path,
    make_summary_path,
)
from pypsi.io_csv import LoadError, Recording, format_sample_rate, load_recording
from pypsi.measure import (
    AMPLIFIER_GAIN,
    DEFAULT_CALIBRATION,
    DEFAULT_MV_PER_PSI,
    measure_window,
    mv_per_psi_from_points,
    mv_to_psi,
    parse_calibration_text,
    wave_speed,
)
from pypsi.units import (
    CUSTOM_SYSTEM,
    DEFAULT_LENGTH,
    DEFAULT_PRESSURE,
    DEFAULT_TIME,
    UNIT_SYSTEMS,
    convert_length,
    convert_pressure,
    convert_speed,
    convert_time,
    length_keys,
    length_symbol,
    length_to_cm,
    normalize_length,
    normalize_pressure,
    normalize_time,
    pressure_keys,
    pressure_symbol,
    speed_symbol,
    system_key,
    system_label,
    time_keys,
    time_symbol,
)

CHANNEL_COLORS = (
    (21, 101, 192),
    (183, 28, 28),
    (46, 125, 50),
    (106, 27, 154),
)
REGION_COLORS = (
    (245, 166, 35),
    (46, 125, 50),
    (106, 27, 154),
    (0, 121, 107),
    (109, 76, 65),
    (194, 24, 91),
    (69, 90, 100),
    (230, 81, 0),
)
OUTPUT_MV = "mV"
OUTPUT_PSI = "PSI"
OUTPUT_BOTH = "both"
OUTPUT_CHOICES = (OUTPUT_MV, OUTPUT_PSI, OUTPUT_BOTH)
CHANNEL_ALL = "all"
ROLE_PATH = int(Qt.ItemDataRole.UserRole)
ROLE_KIND = ROLE_PATH + 1

HELP_TEXT = """\
Open a CSV with time in column A and transducer signals in columns B and C.
Both signals are drawn on one graph.

Search regions are time windows, the same idea as Clampfit cursors.

Add region places a window on the current view. Drag its middle to move it, or drag either edge to resize it.
Draw region: drag across the trace to create a window. Click the button again to pan.
The start and end boxes set the same edges. Double-click a region in the list to zoom to it.
Channel assigns that window to Channel A, Channel B, or both. Analyze measures only the assigned channel.

Moment stamps are a single sample time, like one edge of a region with no width.
Add stamp places a vertical line on the current view. Draw stamp: click the trace to mark that sample.
Assign each stamp to Channel A (transducer 1) or Channel B (transducer 2). Drag the line to move it; it snaps to the nearest sample.
Pick the two stamps and the transducer spacing. Wave speed is spacing / |t1 − t2|, with times converted to seconds.

The Units control on the toolbar is the same idea as SolidWorks: pick a unit system (Lab, IPS, MMGS, CGS, MKS) or set pressure, length, and time individually. The graph stays in the recorded millivolts and time. Analyze, Copy, Export, spacing, and wave speed use the selected units.

Analyze measures every sample inside each region on its assigned channel.
Mean is the average of those samples (the plateau reading).
Max is the largest sample. The table also lists the time of that sample. If that value occurs more than once, the earliest time is kept.
Samples that land on either edge are included.

The graph and the cursor stay in millivolts.
Analyze opens a popup to write the results as millivolts, PSI, or both.
Voltage is converted to PSI of Wave:
PSI = mV × (1 / 16 gain) × (1 PSI / k mV).
k is millivolts per PSI from the calibration points you insert (transducer millivolts, before the 16× gain). One point is enough: 1 PSI and 0.51 mV gives k = 0.51. Several points set k as the slope of mV versus PSI through the origin. Load a two-column CSV (PSI, mV) if you already have that table.

Mean and Max can be used together or one at a time. Copy writes the table for Excel.
Analyze also saves a CSV named like the recording plus Analyzed and a timestamp, next to the recording.
The left rail lists CSV files in the folder you choose. Click a recording to open it. After Analyze, a plus expands that file to show its saved outputs.
Compile, Summary data writes one CSV for the folder: a File column, then one column per analyzed parameter, with a row for each recording that has an Analyzed output.

Regions stay in place when you open another file, and they are remembered the next time you start the program.

Ctrl+O opens a file. File, Open folder chooses the rail directory. Ctrl+Enter runs Analyze.\
"""


def format_value(value: float, decimals: int = 6) -> str:
    if not math.isfinite(value):
        return ""
    return f"{value:.{decimals}f}"


def _with_unit(label: str, unit: str) -> str:
    if unit:
        return f"{label} ({unit})"
    return label


class DrawViewBox(pg.ViewBox):
    """Left-drag creates a time window while Draw region is on."""

    previewChanged = Signal(float, float)
    drawFinished = Signal(float, float)
    stampClicked = Signal(float)

    def __init__(self) -> None:
        super().__init__()
        self.draw_mode = False
        self.stamp_mode = False

    def mouseClickEvent(self, ev):
        if self.stamp_mode and _is_left_button(ev) and not ev.double():
            ev.accept()
            self.stampClicked.emit(float(self.mapSceneToView(ev.scenePos()).x()))
            return
        super().mouseClickEvent(ev)

    def mouseDragEvent(self, ev, axis=None):
        if self.stamp_mode or not self.draw_mode or axis is not None or not _is_left_button(ev):
            super().mouseDragEvent(ev, axis)
            return
        ev.accept()
        origin = float(self.mapSceneToView(ev.buttonDownScenePos()).x())
        current = float(self.mapSceneToView(ev.scenePos()).x())
        self.previewChanged.emit(origin, current)
        if ev.isFinish():
            self.drawFinished.emit(origin, current)


def _is_left_button(ev) -> bool:
    button = ev.button()
    return button == Qt.MouseButton.LeftButton or int(button) == int(Qt.MouseButton.LeftButton)


class CalibrationDialog(QDialog):
    """Known PSI vs transducer mV points that set k in 1 PSI / k mV."""

    def __init__(
        self,
        parent: QWidget | None,
        points: list[tuple[float, float]],
        last_dir: str = "",
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Insert calibration")
        self._last_dir = last_dir
        hint = QLabel(
            "Enter known PSI and the matching millivolts. These millivolts are "
            "the last term in PSI = mV × (1 / 16 gain) × (1 PSI / k mV), "
            "before the 16× gain. k is the slope of mV versus PSI through the origin."
        )
        hint.setWordWrap(True)
        self.table = QTableWidget(0, 2)
        self.table.setHorizontalHeaderLabels(["Known PSI", "mV"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.k_label = QLabel("")
        add_button = QPushButton("Add row")
        add_button.clicked.connect(lambda: self._add_row())
        remove_button = QPushButton("Remove row")
        remove_button.clicked.connect(self._remove_row)
        load_button = QPushButton("Load CSV...")
        load_button.clicked.connect(self._load_csv)
        row_buttons = QHBoxLayout()
        row_buttons.addWidget(add_button)
        row_buttons.addWidget(remove_button)
        row_buttons.addWidget(load_button)
        row_buttons.addStretch(1)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addWidget(hint)
        layout.addWidget(self.table, stretch=1)
        layout.addLayout(row_buttons)
        layout.addWidget(self.k_label)
        layout.addWidget(buttons)
        self.table.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setSizeGripEnabled(True)
        self.setMinimumSize(360, 240)
        self.resize(480, 360)
        if points:
            for pressure, millivolts in points:
                self._add_row(pressure, millivolts)
        else:
            self._add_row(1.0, DEFAULT_MV_PER_PSI)
        self._add_row()
        self.table.itemChanged.connect(lambda _item: self._refresh_k())
        self._refresh_k()

    def points(self) -> list[tuple[float, float]]:
        rows: list[tuple[float, float]] = []
        for row in range(self.table.rowCount()):
            pressure = _cell_float(self.table, row, 0)
            millivolts = _cell_float(self.table, row, 1)
            if pressure is None and millivolts is None:
                continue
            if pressure is None or millivolts is None:
                continue
            rows.append((pressure, millivolts))
        return rows

    def mv_per_psi(self) -> float:
        pairs = self.points()
        if not pairs:
            return math.nan
        pressures, millivolts = zip(*pairs, strict=True)
        return mv_per_psi_from_points(pressures, millivolts)

    def _add_row(self, pressure: float | None = None, millivolts: float | None = None) -> None:
        row = self.table.rowCount()
        self.table.insertRow(row)
        for column, value in enumerate((pressure, millivolts)):
            item = QTableWidgetItem("" if value is None else format_value(value))
            self.table.setItem(row, column, item)

    def _remove_row(self) -> None:
        row = self.table.currentRow()
        if row < 0:
            row = self.table.rowCount() - 1
        if row >= 0:
            self.table.removeRow(row)
            self._refresh_k()

    def _load_csv(self) -> None:
        path, _selected = QFileDialog.getOpenFileName(
            self,
            "Load calibration CSV",
            self._last_dir,
            "CSV (*.csv);;All files (*.*)",
        )
        if not path:
            return
        try:
            text = Path(path).read_text(encoding="utf-8-sig")
        except OSError as exc:
            QMessageBox.warning(self, "Could not open calibration", str(exc))
            return
        points = parse_calibration_text(text)
        if not points:
            QMessageBox.warning(
                self,
                "Could not read calibration",
                "The file needs two numeric columns: known PSI, then mV.",
            )
            return
        self._last_dir = str(Path(path).parent)
        self.table.blockSignals(True)
        self.table.setRowCount(0)
        for pressure, millivolts in points:
            self._add_row(pressure, millivolts)
        self._add_row()
        self.table.blockSignals(False)
        self._refresh_k()

    def _refresh_k(self) -> None:
        k = self.mv_per_psi()
        if math.isfinite(k) and k != 0:
            self.k_label.setText(f"Using k = {format_value(k)} mV / PSI")
        elif not self.points():
            self.k_label.setText(f"Using default k = {format_value(DEFAULT_MV_PER_PSI)} mV / PSI")
        else:
            self.k_label.setText("Need at least one known PSI other than 0.")


class OutputUnitsDialog(QDialog):
    """Choose millivolts, pressure, or both for the results table."""

    def __init__(
        self,
        parent: QWidget | None,
        current: str = OUTPUT_BOTH,
        pressure_unit: str = DEFAULT_PRESSURE,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Analyze")
        symbol = pressure_symbol(pressure_unit)
        hint = QLabel(
            "The plot stays in millivolts. Choose the units for the results table, Copy, and Export."
        )
        hint.setWordWrap(True)
        self.mv_radio = QRadioButton("Millivolts (mV)")
        self.psi_radio = QRadioButton(symbol)
        self.both_radio = QRadioButton(f"Both millivolts and {symbol}")
        if current == OUTPUT_MV:
            self.mv_radio.setChecked(True)
        elif current == OUTPUT_PSI:
            self.psi_radio.setChecked(True)
        else:
            self.both_radio.setChecked(True)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addWidget(hint)
        layout.addWidget(self.mv_radio)
        layout.addWidget(self.psi_radio)
        layout.addWidget(self.both_radio)
        layout.addStretch(1)
        layout.addWidget(buttons)
        self.setSizeGripEnabled(True)
        self.setMinimumSize(320, 200)
        self.resize(420, 260)

    def choice(self) -> str:
        if self.mv_radio.isChecked():
            return OUTPUT_MV
        if self.psi_radio.isChecked():
            return OUTPUT_PSI
        return OUTPUT_BOTH


def _normalize_channel(value: object) -> str:
    text = str(value or CHANNEL_ALL).strip()
    if text.lower() in {"", "all", "both", "both channels"}:
        return CHANNEL_ALL
    return text


def _cell_float(table: QTableWidget, row: int, column: int) -> float | None:
    item = table.item(row, column)
    if item is None:
        return None
    text = item.text().strip()
    if not text:
        return None
    try:
        value = float(text)
    except ValueError:
        return None
    if not math.isfinite(value):
        return None
    return value


@dataclass
class Region:
    name: str
    start: float
    end: float
    color: tuple[int, int, int]
    channel: str = CHANNEL_ALL
    item: pg.LinearRegionItem | None = None


@dataclass
class Stamp:
    name: str
    time: float
    channel: str
    color: tuple[int, int, int]
    item: pg.InfiniteLine | None = None


@dataclass
class ResultRow:
    file_name: str
    region: str
    channel: str
    channel_index: int
    color: tuple[int, int, int]
    start: float
    end: float
    n: int
    mean: float
    maximum: float
    time_of_max: float


SETTINGS_ORG = "LaingLab"
SETTINGS_APP = "PyPSI"
SETTINGS_APP_LEGACY = "PressureRegions"


def copy_legacy_settings(current: QSettings, legacy: QSettings) -> QSettings:
    if current.allKeys():
        return current
    for key in legacy.allKeys():
        current.setValue(key, legacy.value(key))
    return current


def default_settings() -> QSettings:
    settings = QSettings(SETTINGS_ORG, SETTINGS_APP)
    if settings.allKeys():
        return settings
    return copy_legacy_settings(settings, QSettings(SETTINGS_ORG, SETTINGS_APP_LEGACY))


class MainWindow(QMainWindow):
    def __init__(self, settings: QSettings | None = None) -> None:
        super().__init__()
        pg.setConfigOptions(antialias=False, background="w", foreground="#222222")
        self.settings = settings or default_settings()
        self.recording: Recording | None = None
        self.folder: Path | None = None
        self.regions: list[Region] = []
        self.stamps: list[Stamp] = []
        self.measurements: list[ResultRow] = []
        self.curves: list[pg.PlotDataItem] = []
        self._channel_actions: list[QAction] = []
        self._sync_depth = 0
        self._results_current = False
        self._next_region_number = 0
        self._next_stamp_number = 0
        self._color_index = 0
        self._stamp_color_index = 0
        self.calibration_points: list[tuple[float, float]] = list(DEFAULT_CALIBRATION)
        self.mv_per_psi = DEFAULT_MV_PER_PSI
        self.output_units = OUTPUT_BOTH
        self.pressure_unit = DEFAULT_PRESSURE
        self.length_unit = DEFAULT_LENGTH
        self.time_unit = DEFAULT_TIME
        self._spacing_cm = 1.0

        self.setWindowTitle("PyPSI")
        self.setAcceptDrops(True)
        self._build_actions()
        self._build_ui()
        self._load_saved_regions()
        self._load_saved_stamps()
        self._restore_options()
        geometry = self.settings.value("geometry")
        if geometry:
            self.restoreGeometry(geometry)
        else:
            self.resize(1280, 780)
        self._update_status()

    def _build_actions(self) -> None:
        self.open_action = QAction("Open CSV...", self)
        self.open_action.setShortcut(QKeySequence.StandardKey.Open)
        self.open_action.triggered.connect(self._open_dialog)

        self.draw_action = QAction("Draw region", self)
        self.draw_action.setCheckable(True)
        self.draw_action.setEnabled(False)
        self.draw_action.setToolTip("Drag across the trace to create a search region.")
        self.draw_action.toggled.connect(self._set_draw_mode)

        self.add_action = QAction("Add region", self)
        self.add_action.setEnabled(False)
        self.add_action.setToolTip("Place a search region on the current view.")
        self.add_action.triggered.connect(self._add_region_on_view)

        self.remove_action = QAction("Remove", self)
        self.remove_action.setEnabled(False)
        self.remove_action.triggered.connect(self.remove_selected)

        self.draw_stamp_action = QAction("Draw stamp", self)
        self.draw_stamp_action.setCheckable(True)
        self.draw_stamp_action.setEnabled(False)
        self.draw_stamp_action.setToolTip("Click the trace to mark a single sample time.")
        self.draw_stamp_action.toggled.connect(self._set_stamp_mode)

        self.add_stamp_action = QAction("Add stamp", self)
        self.add_stamp_action.setEnabled(False)
        self.add_stamp_action.setToolTip("Place a moment stamp on the current view.")
        self.add_stamp_action.triggered.connect(self._add_stamp_on_view)

        self.remove_stamp_action = QAction("Remove stamp", self)
        self.remove_stamp_action.setEnabled(False)
        self.remove_stamp_action.triggered.connect(self.remove_selected_stamp)

        self.view_all_action = QAction("View all", self)
        self.view_all_action.setEnabled(False)
        self.view_all_action.triggered.connect(self.view_all)

        file_menu = self.menuBar().addMenu("File")
        file_menu.addAction(self.open_action)
        self.open_folder_action = QAction("Open folder...", self)
        self.open_folder_action.triggered.connect(self._choose_folder)
        file_menu.addAction(self.open_folder_action)
        self.calibrate_action = QAction("Insert calibration...", self)
        self.calibrate_action.setToolTip(
            "Set millivolts per PSI from known PSI and mV calibration points."
        )
        self.calibrate_action.triggered.connect(self._insert_calibration)
        file_menu.addAction(self.calibrate_action)
        self.export_action = QAction("Export results...", self)
        self.export_action.setEnabled(False)
        self.export_action.triggered.connect(self.export_results)
        file_menu.addAction(self.export_action)
        file_menu.addSeparator()
        quit_action = QAction("Quit", self)
        quit_action.triggered.connect(self.close)
        file_menu.addAction(quit_action)

        region_menu = self.menuBar().addMenu("Regions")
        region_menu.addAction(self.draw_action)
        region_menu.addAction(self.add_action)
        region_menu.addAction(self.remove_action)
        region_menu.addSeparator()
        region_menu.addAction(self.view_all_action)

        stamp_menu = self.menuBar().addMenu("Stamps")
        stamp_menu.addAction(self.draw_stamp_action)
        stamp_menu.addAction(self.add_stamp_action)
        stamp_menu.addAction(self.remove_stamp_action)

        compile_menu = self.menuBar().addMenu("Compile")
        self.summary_action = QAction("Summary data...", self)
        self.summary_action.setToolTip(
            "Write one CSV with a row for each analyzed recording and a column for each measured parameter."
        )
        self.summary_action.triggered.connect(lambda: self.compile_summary())
        compile_menu.addAction(self.summary_action)

        units_menu = self.menuBar().addMenu("Units")
        self._units_menu = units_menu

        help_menu = self.menuBar().addMenu("Help")
        help_action = QAction("How to measure", self)
        help_action.triggered.connect(self._show_help)
        help_menu.addAction(help_action)

        toolbar = QToolBar("Main")
        toolbar.setMovable(False)
        self.addToolBar(toolbar)
        toolbar.addAction(self.open_action)
        toolbar.addAction(self.draw_action)
        toolbar.addAction(self.add_action)
        toolbar.addAction(self.remove_action)
        toolbar.addAction(self.draw_stamp_action)
        toolbar.addAction(self.add_stamp_action)
        toolbar.addAction(self.remove_stamp_action)
        toolbar.addAction(self.view_all_action)
        self._channel_separator = toolbar.addSeparator()
        self.toolbar = toolbar
        self._units_separator = toolbar.addSeparator()
        spacer = QWidget()
        spacer.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        toolbar.addWidget(spacer)
        units_label = QLabel(" Units ")
        units_label.setStyleSheet("font-weight: 600;")
        toolbar.addWidget(units_label)
        self.system_combo = self._make_unit_combo()
        self.system_combo.setMinimumWidth(168)
        self.system_combo.setToolTip(
            "Unit system, the same idea as SolidWorks IPS / MMGS. "
            "Lab keeps PSI, cm, and milliseconds."
        )
        for system in UNIT_SYSTEMS:
            self.system_combo.addItem(system_label(system), system.key)
        self.system_combo.addItem("Custom", CUSTOM_SYSTEM)
        self.pressure_combo = self._make_unit_combo()
        self.pressure_combo.setToolTip("Pressure unit for Analyze, Copy, and Export.")
        for key in pressure_keys():
            self.pressure_combo.addItem(pressure_symbol(key), key)
        self.length_combo = self._make_unit_combo()
        self.length_combo.setToolTip("Length unit for transducer spacing and wave speed.")
        for key in length_keys():
            self.length_combo.addItem(length_symbol(key), key)
        self.time_combo = self._make_unit_combo()
        self.time_combo.setToolTip("Time unit for region bounds, stamps, and results.")
        for key in time_keys():
            self.time_combo.addItem(time_symbol(key), key)
        toolbar.addWidget(self.system_combo)
        toolbar.addWidget(self.pressure_combo)
        toolbar.addWidget(self.length_combo)
        toolbar.addWidget(self.time_combo)
        self.system_combo.currentIndexChanged.connect(self._on_system_changed)
        self.pressure_combo.currentIndexChanged.connect(self._on_unit_combo_changed)
        self.length_combo.currentIndexChanged.connect(self._on_unit_combo_changed)
        self.time_combo.currentIndexChanged.connect(self._on_unit_combo_changed)
        self._fill_units_menu()

    def _build_ui(self) -> None:
        self.viewbox = DrawViewBox()
        self.viewbox.previewChanged.connect(self._on_preview)
        self.viewbox.drawFinished.connect(self._on_drawn)
        self.viewbox.stampClicked.connect(self._on_stamp_clicked)
        self.plot = pg.PlotWidget(viewBox=self.viewbox)
        self.plot.setBackground("w")
        self.plot.setAcceptDrops(False)
        self.plot.showGrid(x=True, y=True, alpha=0.22)
        self.plot.setLabel("bottom", "Time")
        self.plot.setLabel("left", "Transducer")
        for name in ("left", "bottom"):
            axis = self.plot.getAxis(name)
            axis.setPen(pg.mkPen("#222222"))
            axis.setTextPen(pg.mkPen("#222222"))
        self.markers = pg.ScatterPlotItem(
            size=11,
            pen=pg.mkPen(20, 20, 20, 220),
            pxMode=True,
        )
        self.markers.setZValue(20)
        self.plot.addItem(self.markers)
        self.preview = pg.LinearRegionItem(
            values=(0, 1),
            brush=pg.mkBrush(80, 80, 80, 50),
            pen=pg.mkPen(60, 60, 60, 180),
            movable=False,
        )
        self.preview.setZValue(15)
        self.preview.hide()
        _pass_through(self.preview)
        self.plot.addItem(self.preview)
        self.plot.scene().sigMouseMoved.connect(self._on_mouse_moved)

        self.region_list = QListWidget()
        self.region_list.setMinimumHeight(80)
        self.region_list.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.region_list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.region_list.currentRowChanged.connect(self._on_selection)
        self.region_list.itemDoubleClicked.connect(lambda _item: self._zoom_to_selected())
        delete_shortcut = QShortcut(QKeySequence(QKeySequence.StandardKey.Delete), self.region_list)
        delete_shortcut.setContext(Qt.ShortcutContext.WidgetShortcut)
        delete_shortcut.activated.connect(self.remove_selected)

        self.name_edit = QLineEdit()
        self.name_edit.setEnabled(False)
        self.name_edit.textChanged.connect(self._on_name_changed)
        self.name_edit.editingFinished.connect(self._on_name_finished)
        self.start_spin = self._make_spin()
        self.end_spin = self._make_spin()
        self.start_spin.valueChanged.connect(self._on_bounds_edited)
        self.end_spin.valueChanged.connect(self._on_bounds_edited)
        self.channel_combo = QComboBox()
        self.channel_combo.setEnabled(False)
        self.channel_combo.setToolTip("Measure this region on one transducer channel, or both.")
        self.channel_combo.currentIndexChanged.connect(self._on_channel_changed)
        self._fill_channel_combo()

        form = QFormLayout()
        form.addRow("Name", self.name_edit)
        form.addRow("Start", self.start_spin)
        form.addRow("End", self.end_spin)
        form.addRow("Channel", self.channel_combo)

        regions_box = QGroupBox("Search regions")
        regions_layout = QVBoxLayout(regions_box)
        hint = QLabel(
            "Drag a shaded region to move it. Drag either edge to resize it. "
            "Assign Channel A or Channel B so Analyze measures that transducer."
        )
        hint.setWordWrap(True)
        regions_layout.addWidget(hint)
        regions_layout.addWidget(self.region_list, stretch=1)
        regions_layout.addLayout(form)

        self.stamp_list = QListWidget()
        self.stamp_list.setMinimumHeight(80)
        self.stamp_list.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.stamp_list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.stamp_list.currentRowChanged.connect(self._on_stamp_selection)
        self.stamp_list.itemDoubleClicked.connect(lambda _item: self._zoom_to_selected_stamp())
        stamp_delete = QShortcut(QKeySequence(QKeySequence.StandardKey.Delete), self.stamp_list)
        stamp_delete.setContext(Qt.ShortcutContext.WidgetShortcut)
        stamp_delete.activated.connect(self.remove_selected_stamp)

        self.stamp_name_edit = QLineEdit()
        self.stamp_name_edit.setEnabled(False)
        self.stamp_name_edit.textChanged.connect(self._on_stamp_name_changed)
        self.stamp_name_edit.editingFinished.connect(self._on_stamp_name_finished)
        self.stamp_time_spin = self._make_spin()
        self.stamp_time_spin.valueChanged.connect(self._on_stamp_time_edited)
        self.stamp_channel_combo = QComboBox()
        self.stamp_channel_combo.setEnabled(False)
        self.stamp_channel_combo.setToolTip("Transducer that this inflection belongs to.")
        self.stamp_channel_combo.currentIndexChanged.connect(self._on_stamp_channel_changed)
        self._fill_stamp_channel_combo()
        stamp_form = QFormLayout()
        stamp_form.addRow("Name", self.stamp_name_edit)
        stamp_form.addRow("Time", self.stamp_time_spin)
        stamp_form.addRow("Channel", self.stamp_channel_combo)

        self.t1_stamp_combo = QComboBox()
        self.t2_stamp_combo = QComboBox()
        self.t1_stamp_combo.setToolTip("First inflection on transducer 1 (Channel A).")
        self.t2_stamp_combo.setToolTip("First inflection on transducer 2 (Channel B).")
        self.t1_stamp_combo.currentIndexChanged.connect(self._on_speed_inputs_changed)
        self.t2_stamp_combo.currentIndexChanged.connect(self._on_speed_inputs_changed)
        self.distance_spin = QDoubleSpinBox()
        self.distance_spin.setRange(0.0, 1e6)
        self.distance_spin.setDecimals(6)
        self.distance_spin.setSingleStep(0.1)
        self.distance_spin.setSuffix(" cm")
        self.distance_spin.setValue(1.0)
        self.distance_spin.setKeyboardTracking(False)
        self.distance_spin.valueChanged.connect(self._on_speed_inputs_changed)
        self.speed_label = QLabel("")
        self.speed_label.setWordWrap(True)
        speed_form = QFormLayout()
        speed_form.addRow("Transducer 1", self.t1_stamp_combo)
        speed_form.addRow("Transducer 2", self.t2_stamp_combo)
        speed_form.addRow("Spacing", self.distance_spin)

        stamps_box = QGroupBox("Moment stamps")
        stamps_layout = QVBoxLayout(stamps_box)
        stamp_hint = QLabel(
            "A stamp marks one sample. Pick the two inflection times and the "
            "spacing between transducers. Wave speed = spacing / |t1 − t2|."
        )
        stamp_hint.setWordWrap(True)
        stamps_layout.addWidget(stamp_hint)
        stamps_layout.addWidget(self.stamp_list, stretch=1)
        stamps_layout.addLayout(stamp_form)
        stamps_layout.addLayout(speed_form)
        stamps_layout.addWidget(self.speed_label)
        self._refresh_speed_combos()
        self._update_speed_label()

        self.mean_box = QCheckBox("Mean")
        self.mean_box.setChecked(True)
        self.max_box = QCheckBox("Maximum")
        self.max_box.setChecked(True)
        self.mean_box.toggled.connect(self._on_measure_toggled)
        self.max_box.toggled.connect(self._on_measure_toggled)
        self.analyze_button = QPushButton("Analyze")
        self.analyze_button.setMinimumHeight(34)
        self.analyze_button.setShortcut(QKeySequence("Ctrl+Return"))
        self.analyze_button.clicked.connect(self.analyze)
        measure_box = QGroupBox("Measure")
        measure_layout = QVBoxLayout(measure_box)
        checks = QHBoxLayout()
        checks.addWidget(self.mean_box)
        checks.addWidget(self.max_box)
        checks.addStretch(1)
        measure_layout.addLayout(checks)
        self.conversion_label = QLabel("")
        self.conversion_label.setWordWrap(True)
        self.calibrate_button = QPushButton("Insert calibration...")
        self.calibrate_button.clicked.connect(self._insert_calibration)
        measure_layout.addWidget(self.conversion_label)
        measure_layout.addWidget(self.calibrate_button)
        measure_layout.addWidget(self.analyze_button)

        self.summary_label = QLabel("Open a CSV, add a search region, then press Analyze.")
        self.summary_label.setWordWrap(True)
        self.results = QTableWidget(0, 0)
        self.results.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.results.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.results.setAlternatingRowColors(True)
        self.results.horizontalHeader().setStretchLastSection(True)
        self.results.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.results.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.results.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.results.setMinimumHeight(140)

        self.copy_button = QPushButton("Copy")
        self.copy_button.setEnabled(False)
        self.copy_button.clicked.connect(self.copy_results)
        self.export_button = QPushButton("Export CSV")
        self.export_button.setEnabled(False)
        self.export_button.clicked.connect(self.export_results)
        result_buttons = QHBoxLayout()
        result_buttons.addWidget(self.copy_button)
        result_buttons.addWidget(self.export_button)
        result_buttons.addStretch(1)

        controls = QWidget()
        controls_layout = QVBoxLayout(controls)
        controls_layout.setContentsMargins(0, 0, 0, 0)
        controls_layout.addWidget(regions_box, stretch=2)
        controls_layout.addWidget(stamps_box, stretch=2)
        controls_layout.addWidget(measure_box)
        controls.setMinimumHeight(180)
        controls_scroll = QScrollArea()
        controls_scroll.setWidgetResizable(True)
        controls_scroll.setFrameShape(QFrame.Shape.NoFrame)
        controls_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        controls_scroll.setWidget(controls)
        controls_scroll.setMinimumHeight(160)
        controls_scroll.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        results_pane = QWidget()
        results_layout = QVBoxLayout(results_pane)
        results_layout.setContentsMargins(0, 0, 0, 0)
        results_layout.addWidget(self.summary_label)
        results_layout.addWidget(self.results, stretch=1)
        results_layout.addLayout(result_buttons)
        results_pane.setMinimumHeight(180)
        results_pane.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        self.side_splitter = QSplitter(Qt.Orientation.Vertical)
        self.side_splitter.addWidget(controls_scroll)
        self.side_splitter.addWidget(results_pane)
        self.side_splitter.setChildrenCollapsible(False)
        self.side_splitter.setStretchFactor(0, 2)
        self.side_splitter.setStretchFactor(1, 3)
        self.side_splitter.setSizes([420, 360])

        side = QWidget()
        side_layout = QVBoxLayout(side)
        side_layout.setContentsMargins(8, 8, 8, 8)
        side_layout.addWidget(self.side_splitter)
        side.setMinimumWidth(340)
        side.setMinimumHeight(240)
        side.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        rail = self._build_file_rail()

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.addWidget(rail)
        splitter.addWidget(self.plot)
        splitter.addWidget(side)
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 4)
        splitter.setStretchFactor(2, 1)
        splitter.setSizes([240, 900, 380])
        splitter.setChildrenCollapsible(False)
        self.setCentralWidget(splitter)

        self.coord_label = QLabel("")
        self.coord_label.setMinimumWidth(280)
        self.statusBar().addPermanentWidget(self.coord_label)

    def _build_file_rail(self) -> QWidget:
        rail = QWidget()
        rail.setMinimumWidth(200)
        layout = QVBoxLayout(rail)
        layout.setContentsMargins(8, 8, 8, 8)
        title = QLabel("Files")
        title.setStyleSheet("font-weight: 600;")
        self.folder_button = QPushButton("Choose folder...")
        self.folder_button.clicked.connect(self._choose_folder)
        self.folder_label = QLabel("No folder selected")
        self.folder_label.setWordWrap(True)
        self.folder_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        self.file_tree = QTreeWidget()
        self.file_tree.setHeaderHidden(True)
        self.file_tree.setRootIsDecorated(True)
        self.file_tree.setItemsExpandable(True)
        self.file_tree.setAnimated(False)
        self.file_tree.setUniformRowHeights(True)
        self.file_tree.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.file_tree.itemClicked.connect(self._on_file_item_clicked)
        layout.addWidget(title)
        layout.addWidget(self.folder_button)
        layout.addWidget(self.folder_label)
        layout.addWidget(self.file_tree, stretch=1)
        return rail

    def _make_spin(self) -> QDoubleSpinBox:
        spin = QDoubleSpinBox()
        spin.setRange(-1e12, 1e12)
        spin.setDecimals(6)
        spin.setKeyboardTracking(False)
        spin.setEnabled(False)
        return spin

    def _make_unit_combo(self) -> QComboBox:
        combo = QComboBox()
        combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        return combo

    @contextmanager
    def _sync(self):
        self._sync_depth += 1
        try:
            yield
        finally:
            self._sync_depth -= 1

    def _in_sync(self) -> bool:
        return self._sync_depth > 0

    def _restore_options(self) -> None:
        self.mean_box.setChecked(self._bool_setting("want_mean", True))
        self.max_box.setChecked(self._bool_setting("want_max", True))
        saved = str(self.settings.value("output_units", OUTPUT_BOTH))
        self.output_units = saved if saved in OUTPUT_CHOICES else OUTPUT_BOTH
        self.pressure_unit = normalize_pressure(str(self.settings.value("pressure_unit", DEFAULT_PRESSURE)))
        self.length_unit = normalize_length(str(self.settings.value("length_unit", DEFAULT_LENGTH)))
        self.time_unit = normalize_time(str(self.settings.value("time_unit", DEFAULT_TIME)))
        try:
            self._spacing_cm = float(self.settings.value("transducer_spacing_cm", 1.0))
        except (TypeError, ValueError):
            self._spacing_cm = 1.0
        if not math.isfinite(self._spacing_cm) or self._spacing_cm < 0:
            self._spacing_cm = 1.0
        self._sync_unit_combos()
        self._apply_display_units()
        self._load_saved_calibration()
        self._update_conversion_label()
        self._refresh_speed_combos()
        self._restore_speed_stamp_choices()
        self._update_speed_label()
        last = Path(str(self.settings.value("last_dir", "") or ""))
        if last.is_dir():
            self.set_folder(last)

    def _bool_setting(self, key: str, default: bool) -> bool:
        value = self.settings.value(key, default)
        if isinstance(value, str):
            return value.lower() in {"1", "true", "yes"}
        return bool(value)

    def _file_time_unit(self) -> str:
        if self.recording is not None and self.recording.time_unit:
            return self.recording.time_unit
        return DEFAULT_TIME

    def _to_display_time(self, file_time: float) -> float:
        return convert_time(file_time, self._file_time_unit(), self.time_unit)

    def _to_file_time(self, display_time: float) -> float:
        return convert_time(display_time, self.time_unit, self._file_time_unit())

    def _pressure_symbol(self) -> str:
        return pressure_symbol(self.pressure_unit)

    def _length_symbol(self) -> str:
        return length_symbol(self.length_unit)

    def _time_symbol(self) -> str:
        return time_symbol(self.time_unit)

    def _speed_symbol(self) -> str:
        return speed_symbol(self.length_unit)

    def set_units(
        self,
        pressure: str | None = None,
        length: str | None = None,
        time: str | None = None,
    ) -> None:
        if pressure is not None:
            self.pressure_unit = normalize_pressure(pressure)
        if length is not None:
            self.length_unit = normalize_length(length)
        if time is not None:
            self.time_unit = normalize_time(time)
        self._sync_unit_combos()
        self._apply_display_units()
        self._save_units()

    def _save_units(self) -> None:
        self.settings.setValue("pressure_unit", self.pressure_unit)
        self.settings.setValue("length_unit", self.length_unit)
        self.settings.setValue("time_unit", self.time_unit)

    def _sync_unit_combos(self) -> None:
        key = system_key(self.pressure_unit, self.length_unit, self.time_unit)
        with self._sync():
            self._select_combo_data(self.system_combo, key)
            self._select_combo_data(self.pressure_combo, self.pressure_unit)
            self._select_combo_data(self.length_combo, self.length_unit)
            self._select_combo_data(self.time_combo, self.time_unit)
        self._fill_units_menu()

    def _select_combo_data(self, combo: QComboBox, data: str) -> None:
        index = combo.findData(data)
        if index < 0:
            index = 0
        combo.setCurrentIndex(index)

    def _fill_units_menu(self) -> None:
        menu = self._units_menu
        menu.clear()
        for system in UNIT_SYSTEMS:
            action = QAction(system_label(system), self)
            action.setCheckable(True)
            action.setChecked(
                system.pressure == self.pressure_unit
                and system.length == self.length_unit
                and system.time == self.time_unit
            )
            action.triggered.connect(
                lambda _checked=False, current=system: self.set_units(
                    current.pressure, current.length, current.time
                )
            )
            menu.addAction(action)
        menu.addSeparator()
        pressure_menu = menu.addMenu("Pressure")
        for key in pressure_keys():
            action = QAction(pressure_symbol(key), self)
            action.setCheckable(True)
            action.setChecked(key == self.pressure_unit)
            action.triggered.connect(lambda _checked=False, unit=key: self.set_units(pressure=unit))
            pressure_menu.addAction(action)
        length_menu = menu.addMenu("Length")
        for key in length_keys():
            action = QAction(length_symbol(key), self)
            action.setCheckable(True)
            action.setChecked(key == self.length_unit)
            action.triggered.connect(lambda _checked=False, unit=key: self.set_units(length=unit))
            length_menu.addAction(action)
        time_menu = menu.addMenu("Time")
        for key in time_keys():
            action = QAction(time_symbol(key), self)
            action.setCheckable(True)
            action.setChecked(key == self.time_unit)
            action.triggered.connect(lambda _checked=False, unit=key: self.set_units(time=unit))
            time_menu.addAction(action)

    def _on_system_changed(self) -> None:
        if self._in_sync():
            return
        key = self.system_combo.currentData()
        if key == CUSTOM_SYSTEM:
            return
        for system in UNIT_SYSTEMS:
            if system.key == key:
                self.set_units(system.pressure, system.length, system.time)
                return

    def _on_unit_combo_changed(self) -> None:
        if self._in_sync():
            return
        self.set_units(
            pressure=str(self.pressure_combo.currentData() or self.pressure_unit),
            length=str(self.length_combo.currentData() or self.length_unit),
            time=str(self.time_combo.currentData() or self.time_unit),
        )

    def _apply_display_units(self) -> None:
        time_suffix = f" {self._time_symbol()}"
        length_suffix = f" {self._length_symbol()}"
        for spin in (self.start_spin, self.end_spin, self.stamp_time_spin):
            spin.setSuffix(time_suffix)
        self.distance_spin.setSuffix(length_suffix)
        display_spacing = convert_length(self._spacing_cm, self.length_unit)
        if not math.isfinite(display_spacing):
            display_spacing = 0.0
        self.distance_spin.blockSignals(True)
        self.distance_spin.setValue(display_spacing)
        self.distance_spin.blockSignals(False)
        self._update_spin_range()
        region = self._selected_region()
        if region is not None:
            self._show_fields(region)
        stamp = self._selected_stamp()
        if stamp is not None:
            self._show_stamp_fields(stamp)
        for index in range(len(self.regions)):
            self._refresh_row(index)
        for index in range(len(self.stamps)):
            self._refresh_stamp_row(index)
        if self._results_current:
            self._refresh_table()
        self._update_speed_label()
        self._update_status()

    def _show_help(self) -> None:
        QMessageBox.information(self, "How to measure", HELP_TEXT)

    def _psi(self, millivolts: float) -> float:
        return mv_to_psi(millivolts, mv_per_psi=self.mv_per_psi)

    def _update_conversion_label(self) -> None:
        k = self.mv_per_psi
        k_text = format_value(k) if math.isfinite(k) and k != 0 else "?"
        self.conversion_label.setText(
            f"PSI of Wave = mV × (1 / {AMPLIFIER_GAIN:g} gain) × "
            f"(1 PSI / {k_text} mV)"
        )

    def set_calibration(self, points: list[tuple[float, float]]) -> bool:
        if not points:
            self.calibration_points = list(DEFAULT_CALIBRATION)
            self.mv_per_psi = DEFAULT_MV_PER_PSI
        else:
            pressures, millivolts = zip(*points, strict=True)
            k = mv_per_psi_from_points(pressures, millivolts)
            if not math.isfinite(k) or k == 0:
                return False
            self.calibration_points = [(float(p), float(v)) for p, v in points]
            self.mv_per_psi = k
        self._save_calibration()
        self._update_conversion_label()
        self._refresh_table()
        return True

    def _insert_calibration(self) -> None:
        start = str(self.settings.value("last_dir", ""))
        dialog = CalibrationDialog(self, self.calibration_points, last_dir=start)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        points = dialog.points()
        if not self.set_calibration(points):
            QMessageBox.warning(
                self,
                "Calibration was not applied",
                "Enter at least one known PSI other than 0, with its millivolt value.",
            )
            return
        if dialog._last_dir:
            self.settings.setValue("last_dir", dialog._last_dir)

    def _load_saved_calibration(self) -> None:
        raw = self.settings.value("calibration_points", "")
        if not raw:
            self.calibration_points = list(DEFAULT_CALIBRATION)
            self.mv_per_psi = DEFAULT_MV_PER_PSI
            return
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError:
            self.calibration_points = list(DEFAULT_CALIBRATION)
            self.mv_per_psi = DEFAULT_MV_PER_PSI
            return
        points: list[tuple[float, float]] = []
        if isinstance(payload, list):
            for entry in payload:
                if not isinstance(entry, dict):
                    continue
                try:
                    points.append((float(entry["psi"]), float(entry["mV"])))
                except (KeyError, TypeError, ValueError):
                    continue
        if not self.set_calibration(points):
            self.calibration_points = list(DEFAULT_CALIBRATION)
            self.mv_per_psi = DEFAULT_MV_PER_PSI

    def _save_calibration(self) -> None:
        payload = [{"psi": p, "mV": v} for p, v in self.calibration_points]
        self.settings.setValue("calibration_points", json.dumps(payload))
        self.settings.setValue("mv_per_psi", self.mv_per_psi)

    def _open_dialog(self) -> None:
        start = str(self.settings.value("last_dir", ""))
        path, _selected = QFileDialog.getOpenFileName(
            self,
            "Open transducer CSV",
            start,
            "CSV (*.csv);;All files (*.*)",
        )
        if path:
            self.load_file(path)

    def _choose_folder(self) -> None:
        start = str(self.folder or self.settings.value("last_dir", "") or "")
        path = QFileDialog.getExistingDirectory(self, "Select recording folder", start)
        if path:
            self.set_folder(Path(path))

    def set_folder(self, folder: Path, select: Path | None = None) -> None:
        folder = Path(folder)
        self.folder = folder
        self.settings.setValue("last_dir", str(folder))
        self.folder_label.setText(str(folder))
        self.folder_label.setToolTip(str(folder))
        self._refresh_file_rail(select=select)

    def load_file(self, path: str | Path) -> bool:
        path = Path(path)
        if (
            self.recording is not None
            and Path(self.recording.path) == path
            and self.recording.n > 0
        ):
            self._select_file_item(path)
            return True
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        QApplication.processEvents()
        try:
            try:
                recording = load_recording(path)
            except (LoadError, OSError) as exc:
                QMessageBox.warning(self, "Could not open file", str(exc))
                return False
        finally:
            QApplication.restoreOverrideCursor()
        self._set_recording(recording)
        parent = path.parent
        if self.folder != parent:
            self.set_folder(parent, select=path)
        else:
            self.settings.setValue("last_dir", str(parent))
            self._refresh_file_rail(select=path)
        return True

    def _refresh_file_rail(
        self,
        *,
        select: Path | None = None,
        expand: Path | None = None,
    ) -> None:
        tree = self.file_tree
        expanded: set[str] = set()
        for index in range(tree.topLevelItemCount()):
            item = tree.topLevelItem(index)
            if item is not None and item.isExpanded():
                path = item.data(0, ROLE_PATH)
                if path:
                    expanded.add(str(path))
        if expand is not None:
            expanded.add(str(expand))
        current = select or (
            self.recording.path if self.recording is not None else None
        )
        tree.blockSignals(True)
        tree.clear()
        if self.folder is None:
            tree.blockSignals(False)
            return
        for source in list_source_csvs(self.folder):
            item = QTreeWidgetItem([source.name])
            item.setData(0, ROLE_PATH, str(source))
            item.setData(0, ROLE_KIND, "source")
            item.setToolTip(0, str(source))
            outputs = list_outputs_for(source)
            if outputs:
                item.setChildIndicatorPolicy(
                    QTreeWidgetItem.ChildIndicatorPolicy.ShowIndicator
                )
                for output in outputs:
                    child = QTreeWidgetItem([output.name])
                    child.setData(0, ROLE_PATH, str(output))
                    child.setData(0, ROLE_KIND, "output")
                    child.setToolTip(0, str(output))
                    item.addChild(child)
            else:
                item.setChildIndicatorPolicy(
                    QTreeWidgetItem.ChildIndicatorPolicy.DontShowIndicator
                )
            tree.addTopLevelItem(item)
            if str(source) in expanded:
                item.setExpanded(True)
        tree.blockSignals(False)
        if current is not None:
            self._select_file_item(current)

    def _select_file_item(self, path: Path) -> None:
        target = str(Path(path))
        for index in range(self.file_tree.topLevelItemCount()):
            item = self.file_tree.topLevelItem(index)
            if item is None:
                continue
            if item.data(0, ROLE_PATH) == target:
                self.file_tree.setCurrentItem(item)
                return
            for child_index in range(item.childCount()):
                child = item.child(child_index)
                if child is not None and child.data(0, ROLE_PATH) == target:
                    item.setExpanded(True)
                    self.file_tree.setCurrentItem(child)
                    return

    def _on_file_item_clicked(self, item: QTreeWidgetItem, _column: int) -> None:
        raw = item.data(0, ROLE_PATH)
        kind = item.data(0, ROLE_KIND)
        if not raw:
            return
        path = Path(str(raw))
        if kind == "output":
            self._show_output_file(path)
            return
        self.load_file(path)

    def _show_output_file(self, path: Path) -> None:
        try:
            text = path.read_text(encoding="utf-8-sig")
        except OSError as exc:
            QMessageBox.warning(self, "Could not open output", str(exc))
            return
        rows = list(csv.reader(StringIO(text)))
        if not rows:
            self._set_summary(f"{path.name} is empty.")
            return
        headers, *matrix = rows
        self._show_matrix(headers, matrix, f"Showing {path.name}.")

    def _show_matrix(self, headers: list[str], matrix: list[list[str]], summary: str) -> None:
        self.results.clear()
        self.results.setColumnCount(len(headers))
        self.results.setHorizontalHeaderLabels(headers)
        self.results.setRowCount(len(matrix))
        for row_index, row in enumerate(matrix):
            for column, text_value in enumerate(row):
                self.results.setItem(row_index, column, QTableWidgetItem(text_value))
        self.results.resizeColumnsToContents()
        self.copy_button.setEnabled(bool(headers) and bool(matrix))
        self._set_summary(summary)

    def _set_recording(self, recording: Recording) -> None:
        self.recording = recording
        self.measurements = []
        self._results_current = False
        self._rebuild_plot()
        with self._sync():
            self._attach_all()
        self._clear_table()
        self.markers.setData([], [])
        self._set_results_enabled(False)
        self._update_spin_range()
        self.draw_action.setEnabled(True)
        self.add_action.setEnabled(True)
        self.draw_stamp_action.setEnabled(True)
        self.add_stamp_action.setEnabled(True)
        self.view_all_action.setEnabled(True)
        self.setWindowTitle(f"PyPSI - {recording.path.name}")
        if self.regions:
            self._set_summary("Press Analyze to measure the search regions.")
            if self.region_list.currentRow() < 0:
                self.region_list.setCurrentRow(0)
        elif self.stamps:
            self._set_summary("Press Analyze to measure wave speed from the moment stamps.")
        else:
            self._set_summary("Add a search region or moment stamps, then press Analyze.")
        self._fill_channel_combo()
        self._fill_stamp_channel_combo()
        self._refresh_speed_combos()
        self._update_speed_label()
        self._update_status()
        self.view_all()

    def _rebuild_plot(self) -> None:
        recording = self.recording
        assert recording is not None
        self.plot.clear()
        legend = self.plot.addLegend(offset=(8, 8))
        legend.setBrush(pg.mkBrush(255, 255, 255, 230))
        legend.setPen(pg.mkPen(180, 180, 180))
        self.curves = []
        for index in range(recording.n_channels):
            color = CHANNEL_COLORS[index % len(CHANNEL_COLORS)]
            # Peak downsampling keeps the blast spike visible when the view is wide.
            # clipToView is turned on after the curve has a parent. Setting it in
            # plot() makes pyqtgraph cache the window as the view and then crash.
            curve = self.plot.plot(
                recording.time,
                recording.values[:, index],
                pen=pg.mkPen(color, width=1),
                name=self._legend_name(index),
                autoDownsample=True,
                downsampleMethod="peak",
            )
            curve.forgetViewBox()
            curve.setClipToView(True)
            curve.setZValue(1)
            self.curves.append(curve)
        self.plot.addItem(self.markers)
        self.markers.setZValue(20)
        if self.preview.scene() is None:
            self.plot.addItem(self.preview)
        self.preview.hide()
        y_unit = recording.y_unit
        self.plot.setLabel("bottom", "Time", units=recording.time_unit or None)
        self.plot.setLabel("left", "Transducer", units=y_unit or None)
        self.plot.showGrid(x=True, y=True, alpha=0.22)
        self._rebuild_channel_toggles()

    def _legend_name(self, index: int) -> str:
        recording = self.recording
        assert recording is not None
        name = recording.channel_names[index]
        units = recording.signal_units
        if len({unit for unit in units if unit}) > 1 and units[index]:
            return f"{name} ({units[index]})"
        return name

    def _rebuild_channel_toggles(self) -> None:
        for action in self._channel_actions:
            self.toolbar.removeAction(action)
        self._channel_actions.clear()
        recording = self.recording
        if recording is None:
            return
        for index, name in enumerate(recording.channel_names):
            box = QCheckBox(name)
            box.setChecked(True)
            box.toggled.connect(lambda checked, i=index: self._set_channel_visible(i, checked))
            self._channel_actions.append(self.toolbar.insertWidget(self._units_separator, box))

    def _set_channel_visible(self, index: int, visible: bool) -> None:
        if 0 <= index < len(self.curves):
            self.curves[index].setVisible(visible)

    def _update_status(self) -> None:
        recording = self.recording
        if recording is None:
            self.statusBar().showMessage(
                "Open a CSV. Column A is time. Columns B and C are the transducer signals."
            )
            return
        parts = [
            recording.path.name,
            f"{recording.n:,} samples",
            f"{recording.time[0]:.6f} to {recording.time[-1]:.6f} {recording.time_unit}".rstrip(),
        ]
        if math.isfinite(recording.dt):
            parts.append(f"dt {recording.dt:.6g} {recording.time_unit}".rstrip())
        if recording.sample_rate_hz:
            parts.append(format_sample_rate(recording.sample_rate_hz))
        if not recording.monotonic:
            parts.append("time is not increasing")
        if recording.skipped_rows:
            parts.append(f"skipped {recording.skipped_rows} rows")
        self.statusBar().showMessage("    ".join(parts))

    def _update_spin_range(self) -> None:
        recording = self.recording
        if recording is None or recording.n == 0:
            return
        span = float(recording.time[-1] - recording.time[0]) or 1.0
        points = [float(recording.time[0]), float(recording.time[-1])]
        for region in self.regions:
            points.extend((region.start, region.end))
        points.extend(stamp.time for stamp in self.stamps)
        display_points = [self._to_display_time(point) for point in points]
        display_span = abs(self._to_display_time(span) - self._to_display_time(0.0)) or 1.0
        step = recording.dt if math.isfinite(recording.dt) and recording.dt > 0 else span / 1000.0
        display_step = abs(self._to_display_time(step) - self._to_display_time(0.0))
        if not math.isfinite(display_step) or display_step <= 0:
            display_step = display_span / 1000.0
        decimals = 9 if display_step < 1e-6 else 6
        with self._sync():
            for spin in (self.start_spin, self.end_spin, self.stamp_time_spin):
                spin.setRange(min(display_points) - display_span, max(display_points) + display_span)
                spin.setDecimals(decimals)
                spin.setSingleStep(display_step)

    def _set_summary(self, text: str, *, warning: bool = False) -> None:
        self.summary_label.setText(text)
        color = "#9a3412" if warning else "#333333"
        self.summary_label.setStyleSheet(f"color: {color};")

    def _set_draw_mode(self, enabled: bool) -> None:
        if enabled and self.draw_stamp_action.isChecked():
            self.draw_stamp_action.setChecked(False)
        self.viewbox.draw_mode = enabled
        self.viewbox.stamp_mode = False
        if enabled:
            self.plot.setCursor(Qt.CursorShape.CrossCursor)
            self.statusBar().showMessage(
                "Drag across the trace to create a search region. Click Draw region again to pan."
            )
        else:
            self.plot.unsetCursor()
            self._hide_preview()
            self._update_status()
        for region in self.regions:
            self._apply_mouse_policy(region)

    def _set_stamp_mode(self, enabled: bool) -> None:
        if enabled and self.draw_action.isChecked():
            self.draw_action.setChecked(False)
        self.viewbox.stamp_mode = enabled
        self.viewbox.draw_mode = False
        if enabled:
            self.plot.setCursor(Qt.CursorShape.CrossCursor)
            self.statusBar().showMessage(
                "Click the trace to mark a sample. Click Draw stamp again to pan."
            )
        else:
            self.plot.unsetCursor()
            self._update_status()
        for region in self.regions:
            self._apply_mouse_policy(region)

    def _hide_preview(self) -> None:
        self.preview.hide()

    def _on_preview(self, start: float, end: float) -> None:
        if self.preview.scene() is None:
            self.plot.addItem(self.preview)
        self.preview.setRegion((start, end))
        self.preview.show()

    def _on_drawn(self, start: float, end: float) -> None:
        self._hide_preview()
        recording = self.recording
        if recording is None:
            return
        if end < start:
            start, end = end, start
        floor = 0.0
        x0, x1 = self.viewbox.viewRange()[0]
        floor = max(floor, abs(x1 - x0) * 1e-4)
        if math.isfinite(recording.dt) and recording.dt > 0:
            floor = max(floor, recording.dt * 0.5)
        if (end - start) < floor:
            self.statusBar().showMessage("Drag a wider search region.")
            return
        self.add_region(start, end)

    def _add_region_on_view(self) -> None:
        recording = self.recording
        if recording is None:
            self.statusBar().showMessage("Open a CSV first.")
            return
        x0, x1 = self.viewbox.viewRange()[0]
        span = x1 - x0
        if span <= 0:
            span = float(recording.time[-1] - recording.time[0]) or 1.0
            x0 = float(recording.time[0])
            x1 = float(recording.time[-1])
        width = span * 0.2
        center = (x0 + x1) / 2.0
        shift = (len(self.regions) % 5) * span * 0.05
        self.add_region(center - width / 2.0 + shift, center + width / 2.0 + shift)

    def add_region(
        self,
        start: float,
        end: float,
        name: str | None = None,
        channel: str | None = None,
    ) -> None:
        if end < start:
            start, end = end, start
        if name is None or not str(name).strip():
            name = self._next_default_name()
        else:
            self._note_region_number(name)
            name = str(name).strip()
        color = REGION_COLORS[self._color_index % len(REGION_COLORS)]
        self._color_index += 1
        region = Region(
            name=name,
            start=float(start),
            end=float(end),
            color=color,
            channel=_normalize_channel(channel),
        )
        self.regions.append(region)
        item = QListWidgetItem(self._region_label(region))
        item.setIcon(self._swatch(color))
        self.region_list.addItem(item)
        if self.recording is not None:
            self._attach(region)
        self.region_list.setCurrentRow(len(self.regions) - 1)
        self.remove_action.setEnabled(True)
        self._mark_stale()
        self._save_regions()

    def remove_selected(self) -> None:
        row = self.region_list.currentRow()
        if row < 0 or row >= len(self.regions):
            return
        region = self.regions.pop(row)
        self.region_list.takeItem(row)
        if region.item is not None:
            self.plot.removeItem(region.item)
            region.item = None
        self._mark_stale()
        self._save_regions()
        if self.regions:
            self.region_list.setCurrentRow(min(row, len(self.regions) - 1))
        else:
            self.remove_action.setEnabled(False)
            self._clear_fields()

    def _add_stamp_on_view(self) -> None:
        recording = self.recording
        if recording is None:
            self.statusBar().showMessage("Open a CSV first.")
            return
        x0, x1 = self.viewbox.viewRange()[0]
        self.add_stamp((x0 + x1) / 2.0)

    def _on_stamp_clicked(self, x: float) -> None:
        self.add_stamp(x)

    def add_stamp(
        self,
        time: float,
        name: str | None = None,
        channel: str | None = None,
    ) -> None:
        if name is None or not str(name).strip():
            name = self._next_stamp_name()
        else:
            self._note_stamp_number(name)
            name = str(name).strip()
        color = REGION_COLORS[self._stamp_color_index % len(REGION_COLORS)]
        self._stamp_color_index += 1
        stamp = Stamp(
            name=name,
            time=self._snap_time(float(time)),
            channel=self._stamp_channel_or_default(channel),
            color=color,
        )
        self.stamps.append(stamp)
        item = QListWidgetItem(self._stamp_label(stamp))
        item.setIcon(self._swatch(color))
        self.stamp_list.addItem(item)
        if self.recording is not None:
            self._attach_stamp(stamp)
        self.stamp_list.setCurrentRow(len(self.stamps) - 1)
        self.remove_stamp_action.setEnabled(True)
        self._refresh_speed_combos()
        self._assign_new_stamp_to_speed(len(self.stamps) - 1)
        self._update_speed_label()
        self._mark_stale()
        self._save_stamps()

    def remove_selected_stamp(self) -> None:
        row = self.stamp_list.currentRow()
        if row < 0 or row >= len(self.stamps):
            return
        stamp = self.stamps.pop(row)
        self.stamp_list.takeItem(row)
        if stamp.item is not None:
            self.plot.removeItem(stamp.item)
            stamp.item = None
        self._refresh_speed_combos()
        self._update_speed_label()
        self._mark_stale()
        self._save_stamps()
        if self.stamps:
            self.stamp_list.setCurrentRow(min(row, len(self.stamps) - 1))
        else:
            self.remove_stamp_action.setEnabled(False)
            self._clear_stamp_fields()

    def _attach_all(self) -> None:
        for region in self.regions:
            self._attach(region)
        for stamp in self.stamps:
            self._attach_stamp(stamp)
        self._restyle()
        self._restyle_stamps()

    def _attach(self, region: Region) -> None:
        if region.item is not None:
            self.plot.removeItem(region.item)
            region.item = None
        red, green, blue = region.color
        item = pg.LinearRegionItem(
            values=(region.start, region.end),
            brush=pg.mkBrush(red, green, blue, 55),
            pen=pg.mkPen(red, green, blue, 230, width=1.25),
            hoverBrush=pg.mkBrush(red, green, blue, 90),
            movable=True,
        )
        item.setZValue(-10)
        self.plot.addItem(item)
        region.item = item
        item.sigRegionChanged.connect(lambda *_args, current=region: self._on_region_moved(current))
        item.sigRegionChangeFinished.connect(lambda *_args: self._save_regions())
        self._apply_mouse_policy(region)
        self._style_item(region, selected=False)

    def _attach_stamp(self, stamp: Stamp) -> None:
        if stamp.item is not None:
            self.plot.removeItem(stamp.item)
            stamp.item = None
        red, green, blue = stamp.color
        line = pg.InfiniteLine(
            pos=stamp.time,
            angle=90,
            movable=True,
            pen=pg.mkPen(red, green, blue, 230, width=2, style=Qt.PenStyle.DashLine),
            hoverPen=pg.mkPen(red, green, blue, 255, width=3, style=Qt.PenStyle.DashLine),
        )
        line.setZValue(12)
        self.plot.addItem(line)
        stamp.item = line
        line.sigPositionChanged.connect(lambda *_args, current=stamp: self._on_stamp_moved(current))
        line.sigPositionChangeFinished.connect(
            lambda *_args, current=stamp: self._on_stamp_move_finished(current)
        )
        self._style_stamp(stamp, selected=False)

    def _apply_mouse_policy(self, region: Region) -> None:
        if region.item is None:
            return
        drawing = self.draw_action.isChecked() or self.draw_stamp_action.isChecked()
        buttons = Qt.MouseButton.NoButton if drawing else Qt.MouseButton.LeftButton
        region.item.setAcceptedMouseButtons(buttons)
        for line in region.item.lines:
            line.setAcceptedMouseButtons(buttons)

    def _style_item(self, region: Region, *, selected: bool) -> None:
        if region.item is None:
            return
        red, green, blue = region.color
        region.item.setBrush(pg.mkBrush(red, green, blue, 120 if selected else 55))
        region.item.setHoverBrush(pg.mkBrush(red, green, blue, 100))
        pen = pg.mkPen(red, green, blue, 230, width=2.6 if selected else 1.25)
        for line in region.item.lines:
            line.setPen(pen)
        region.item.setZValue(-5 if selected else -10)

    def _restyle(self) -> None:
        selected = self._selected_region()
        for region in self.regions:
            self._style_item(region, selected=region is selected)

    def _style_stamp(self, stamp: Stamp, *, selected: bool) -> None:
        if stamp.item is None:
            return
        red, green, blue = stamp.color
        width = 3 if selected else 2
        stamp.item.setPen(pg.mkPen(red, green, blue, 230, width=width, style=Qt.PenStyle.DashLine))
        stamp.item.setZValue(14 if selected else 12)

    def _restyle_stamps(self) -> None:
        selected = self._selected_stamp()
        for stamp in self.stamps:
            self._style_stamp(stamp, selected=stamp is selected)

    def _on_region_moved(self, region: Region) -> None:
        if self._in_sync() or region.item is None:
            return
        lo, hi = region.item.getRegion()
        region.start, region.end = float(lo), float(hi)
        row = self.regions.index(region)
        with self._sync():
            if self.region_list.currentRow() != row:
                self.region_list.setCurrentRow(row)
            self.start_spin.setValue(self._to_display_time(region.start))
            self.end_spin.setValue(self._to_display_time(region.end))
        self._refresh_row(row)
        self._mark_stale()

    def _on_selection(self, _row: int) -> None:
        region = self._selected_region()
        self._restyle()
        if region is None:
            self._clear_fields()
            return
        self._show_fields(region)

    def _show_fields(self, region: Region) -> None:
        with self._sync():
            self.name_edit.setText(region.name)
            self.start_spin.setValue(self._to_display_time(region.start))
            self.end_spin.setValue(self._to_display_time(region.end))
            self._select_channel_combo(region.channel)
        self.name_edit.setEnabled(True)
        self.start_spin.setEnabled(True)
        self.end_spin.setEnabled(True)
        self.channel_combo.setEnabled(True)
        self.remove_action.setEnabled(True)

    def _clear_fields(self) -> None:
        with self._sync():
            self.name_edit.clear()
            self.start_spin.setValue(0.0)
            self.end_spin.setValue(0.0)
            self._select_channel_combo(CHANNEL_ALL)
        self.name_edit.setEnabled(False)
        self.start_spin.setEnabled(False)
        self.end_spin.setEnabled(False)
        self.channel_combo.setEnabled(False)

    def _on_stamp_moved(self, stamp: Stamp) -> None:
        if self._in_sync() or stamp.item is None:
            return
        stamp.time = float(stamp.item.value())
        row = self.stamps.index(stamp)
        with self._sync():
            if self.stamp_list.currentRow() != row:
                self.stamp_list.setCurrentRow(row)
            self.stamp_time_spin.setValue(self._to_display_time(stamp.time))
        self._refresh_stamp_row(row)
        self._update_speed_label()
        self._mark_stale()

    def _on_stamp_move_finished(self, stamp: Stamp) -> None:
        if stamp.item is None:
            return
        snapped = self._snap_time(float(stamp.item.value()))
        stamp.time = snapped
        with self._sync():
            stamp.item.setValue(snapped)
            if self._selected_stamp() is stamp:
                self.stamp_time_spin.setValue(self._to_display_time(snapped))
        self._refresh_stamp_row(self.stamps.index(stamp))
        self._update_speed_label()
        self._save_stamps()

    def _on_stamp_selection(self, _row: int) -> None:
        stamp = self._selected_stamp()
        self._restyle_stamps()
        if stamp is None:
            self._clear_stamp_fields()
            return
        self._show_stamp_fields(stamp)

    def _show_stamp_fields(self, stamp: Stamp) -> None:
        with self._sync():
            self.stamp_name_edit.setText(stamp.name)
            self.stamp_time_spin.setValue(self._to_display_time(stamp.time))
            self._select_stamp_channel_combo(stamp.channel)
        self.stamp_name_edit.setEnabled(True)
        self.stamp_time_spin.setEnabled(True)
        self.stamp_channel_combo.setEnabled(True)
        self.remove_stamp_action.setEnabled(True)

    def _clear_stamp_fields(self) -> None:
        with self._sync():
            self.stamp_name_edit.clear()
            self.stamp_time_spin.setValue(0.0)
        self.stamp_name_edit.setEnabled(False)
        self.stamp_time_spin.setEnabled(False)
        self.stamp_channel_combo.setEnabled(False)

    def _on_stamp_name_changed(self, text: str) -> None:
        stamp = self._selected_stamp()
        if stamp is None or self._in_sync():
            return
        stamp.name = text.strip() or stamp.name
        row = self.stamps.index(stamp)
        self._refresh_stamp_row(row)
        self._refresh_speed_combos()

    def _on_stamp_name_finished(self) -> None:
        stamp = self._selected_stamp()
        if stamp is None or self._in_sync():
            return
        if not self.stamp_name_edit.text().strip():
            with self._sync():
                self.stamp_name_edit.setText(stamp.name)
        self._save_stamps()
        self._refresh_speed_combos()

    def _on_stamp_time_edited(self) -> None:
        if self._in_sync():
            return
        stamp = self._selected_stamp()
        if stamp is None:
            return
        stamp.time = self._snap_time(self._to_file_time(float(self.stamp_time_spin.value())))
        if stamp.item is not None:
            with self._sync():
                stamp.item.setValue(stamp.time)
        with self._sync():
            self.stamp_time_spin.setValue(self._to_display_time(stamp.time))
        self._refresh_stamp_row(self.stamps.index(stamp))
        self._update_speed_label()
        self._mark_stale()
        self._save_stamps()

    def _on_stamp_channel_changed(self) -> None:
        if self._in_sync():
            return
        stamp = self._selected_stamp()
        if stamp is None:
            return
        channel = self.stamp_channel_combo.currentData()
        if not isinstance(channel, str) or not channel:
            return
        stamp.channel = channel
        self._refresh_stamp_row(self.stamps.index(stamp))
        self._refresh_speed_combos()
        self._mark_stale()
        self._save_stamps()

    def _fill_stamp_channel_combo(self) -> None:
        recording = self.recording
        names = list(recording.channel_names) if recording is not None else ["Channel A", "Channel B"]
        selected = self._selected_stamp()
        current = selected.channel if selected is not None else self.stamp_channel_combo.currentData()
        self.stamp_channel_combo.blockSignals(True)
        self.stamp_channel_combo.clear()
        seen: set[str] = set()
        for name in names:
            if name and name not in seen:
                self.stamp_channel_combo.addItem(name, name)
                seen.add(name)
        if isinstance(current, str) and current and current not in seen:
            self.stamp_channel_combo.addItem(f"{current} (not in this file)", current)
        self.stamp_channel_combo.blockSignals(False)
        if selected is not None:
            self._select_stamp_channel_combo(selected.channel)
        elif self.stamp_channel_combo.count():
            self.stamp_channel_combo.setCurrentIndex(0)

    def _select_stamp_channel_combo(self, channel: str) -> None:
        index = self.stamp_channel_combo.findData(channel)
        if index < 0 and channel:
            self.stamp_channel_combo.addItem(f"{channel} (not in this file)", channel)
            index = self.stamp_channel_combo.findData(channel)
        self.stamp_channel_combo.blockSignals(True)
        self.stamp_channel_combo.setCurrentIndex(max(index, 0))
        self.stamp_channel_combo.blockSignals(False)

    def _fill_channel_combo(self) -> None:
        recording = self.recording
        names = list(recording.channel_names) if recording is not None else ["Channel A", "Channel B"]
        selected = self._selected_region()
        current = selected.channel if selected is not None else self.channel_combo.currentData()
        self.channel_combo.blockSignals(True)
        self.channel_combo.clear()
        self.channel_combo.addItem("Both channels", CHANNEL_ALL)
        seen = {CHANNEL_ALL}
        for name in names:
            if name and name not in seen:
                self.channel_combo.addItem(name, name)
                seen.add(name)
        if isinstance(current, str) and current not in seen:
            label = "Both channels" if current == CHANNEL_ALL else f"{current} (not in this file)"
            self.channel_combo.addItem(label, current)
        self.channel_combo.blockSignals(False)
        self._select_channel_combo(current if isinstance(current, str) else CHANNEL_ALL)

    def _select_channel_combo(self, channel: str) -> None:
        channel = _normalize_channel(channel)
        index = self.channel_combo.findData(channel)
        if index < 0:
            label = "Both channels" if channel == CHANNEL_ALL else f"{channel} (not in this file)"
            self.channel_combo.addItem(label, channel)
            index = self.channel_combo.findData(channel)
        self.channel_combo.blockSignals(True)
        self.channel_combo.setCurrentIndex(max(index, 0))
        self.channel_combo.blockSignals(False)

    def _on_channel_changed(self) -> None:
        if self._in_sync():
            return
        region = self._selected_region()
        if region is None:
            return
        channel = self.channel_combo.currentData()
        if not isinstance(channel, str):
            return
        region.channel = _normalize_channel(channel)
        self._refresh_row(self.regions.index(region))
        self._mark_stale()
        self._save_regions()

    def _channel_indices(self, region: Region) -> list[int]:
        recording = self.recording
        if recording is None:
            return []
        if region.channel == CHANNEL_ALL:
            return list(range(recording.n_channels))
        try:
            return [recording.channel_names.index(region.channel)]
        except ValueError:
            return []

    def _on_bounds_edited(self) -> None:
        if self._in_sync():
            return
        region = self._selected_region()
        if region is None:
            return
        start = self._to_file_time(float(self.start_spin.value()))
        end = self._to_file_time(float(self.end_spin.value()))
        if region.item is not None:
            with self._sync():
                region.item.setRegion((start, end))
            lo, hi = region.item.getRegion()
        else:
            lo, hi = (start, end) if start <= end else (end, start)
        region.start, region.end = float(lo), float(hi)
        with self._sync():
            self.start_spin.setValue(self._to_display_time(region.start))
            self.end_spin.setValue(self._to_display_time(region.end))
        row = self.region_list.currentRow()
        if row >= 0:
            self._refresh_row(row)
        self._mark_stale()
        self._save_regions()

    def _on_name_changed(self) -> None:
        if self._in_sync():
            return
        region = self._selected_region()
        if region is None:
            return
        name = self.name_edit.text().strip()
        if not name or name == region.name:
            return
        region.name = name
        self._note_region_number(name)
        row = self.region_list.currentRow()
        if row >= 0:
            self._refresh_row(row)
        self._mark_stale()

    def _on_name_finished(self) -> None:
        region = self._selected_region()
        if region is None or self._in_sync():
            return
        if not self.name_edit.text().strip():
            with self._sync():
                self.name_edit.setText(region.name)
        self._save_regions()

    def _on_measure_toggled(self) -> None:
        self._refresh_table()
        self._refresh_markers()
        self.settings.setValue("want_mean", self.mean_box.isChecked())
        self.settings.setValue("want_max", self.max_box.isChecked())

    def _zoom_to_selected(self) -> None:
        region = self._selected_region()
        recording = self.recording
        if region is None or recording is None or recording.n == 0:
            return
        lo, hi = sorted((region.start, region.end))
        span = hi - lo
        if span <= 0:
            span = recording.dt if math.isfinite(recording.dt) and recording.dt > 0 else 1.0
        pad = span * 0.75
        y0 = float(np.min(recording.values))
        y1 = float(np.max(recording.values))
        y_pad = (y1 - y0) * 0.05 if y1 > y0 else 1.0
        self.viewbox.setXRange(lo - pad, hi + pad, padding=0)
        self.viewbox.setYRange(y0 - y_pad, y1 + y_pad, padding=0)

    def view_all(self) -> None:
        if self.recording is None:
            return
        self.viewbox.enableAutoRange()
        self.viewbox.autoRange()
        self.viewbox.disableAutoRange()

    def analyze(self, output: str | None = None, *, save: bool = True) -> None:
        recording = self.recording
        if recording is None:
            self.statusBar().showMessage("Open a CSV first.")
            return
        speed_ready = self._wave_speed() is not None
        if not self.regions and not speed_ready:
            self.statusBar().showMessage("Add a search region or two moment stamps first.")
            return
        if output is None and self.regions:
            output = self._ask_output_units()
            if output is None:
                return
        if output not in OUTPUT_CHOICES:
            output = OUTPUT_BOTH
        self.output_units = output
        self.settings.setValue("output_units", output)
        rows: list[ResultRow] = []
        skipped: list[str] = []
        for region in self.regions:
            lo, hi = sorted((region.start, region.end))
            indices = self._channel_indices(region)
            if not indices:
                skipped.append(region.name)
                continue
            for index in indices:
                channel = recording.channel_names[index]
                stats = measure_window(
                    recording.time,
                    recording.values[:, index],
                    lo,
                    hi,
                    monotonic=recording.monotonic,
                )
                rows.append(
                    ResultRow(
                        file_name=recording.path.name,
                        region=region.name,
                        channel=channel,
                        channel_index=index,
                        color=region.color,
                        start=lo,
                        end=hi,
                        n=stats.n,
                        mean=stats.mean,
                        maximum=stats.maximum,
                        time_of_max=stats.time_of_max,
                    )
                )
        self.measurements = rows
        self._results_current = True
        self._refresh_table()
        self._refresh_markers()
        self._set_results_enabled(True)
        summary = self._analyze_summary(recording)
        if skipped:
            missing = ", ".join(skipped)
            summary = f"{summary} Not measured (channel not in this file): {missing}."
        if save:
            saved = self._save_analyzed_output(recording)
            if saved is not None:
                summary = f"{summary} Saved {saved.name}."
                self._refresh_file_rail(select=recording.path, expand=recording.path)
        self._set_summary(summary)
        self._update_status()

    def _ask_output_units(self) -> str | None:
        dialog = OutputUnitsDialog(self, self.output_units, self.pressure_unit)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return None
        return dialog.choice()

    def _want_mv(self) -> bool:
        return self.output_units in (OUTPUT_MV, OUTPUT_BOTH)

    def _want_psi(self) -> bool:
        return self.output_units in (OUTPUT_PSI, OUTPUT_BOTH)

    def _analyze_summary(self, recording: Recording) -> str:
        parts: list[str] = []
        if self.measurements:
            parts.append(f"Measured {len(self.measurements)} windows.")
        speed = self._wave_speed()
        if speed is not None and math.isfinite(speed.speed_cm_s):
            parts.append(
                f"Wave speed {format_value(convert_speed(speed.speed_cm_s, self.length_unit))} "
                f"{self._speed_symbol()}."
            )
        if not parts:
            parts.append("No measurements.")
        measured = " ".join(parts)
        if not self.measurements:
            return measured
        if self.output_units == OUTPUT_MV:
            return f"{measured} Results are millivolts."
        k = format_value(self.mv_per_psi)
        symbol = self._pressure_symbol()
        if self.output_units == OUTPUT_PSI:
            return f"{measured} Results are {symbol} using k = {k} mV / PSI."
        return f"{measured} Results are millivolts and {symbol} using k = {k} mV / PSI."

    def _mark_stale(self) -> None:
        if not self._results_current:
            return
        self._results_current = False
        self.markers.setData([], [])
        self._set_summary("Regions or stamps changed. Press Analyze to update.", warning=True)

    def _refresh_markers(self) -> None:
        if not self._results_current or not self.max_box.isChecked():
            self.markers.setData([], [])
            return
        xs: list[float] = []
        ys: list[float] = []
        brushes = []
        symbols = []
        for row in self.measurements:
            if row.n <= 0 or not math.isfinite(row.maximum):
                continue
            xs.append(row.time_of_max)
            ys.append(row.maximum)
            brushes.append(pg.mkBrush(CHANNEL_COLORS[row.channel_index % len(CHANNEL_COLORS)]))
            symbols.append("o" if row.channel_index == 0 else "t")
        if not xs:
            self.markers.setData([], [])
            return
        self.markers.setData(x=xs, y=ys, brush=brushes, symbol=symbols, size=11)

    def _result_matrix(self) -> tuple[list[str], list[list[str]]]:
        recording = self.recording
        speed_headers, speed_values = self._speed_columns()
        if recording is None or (not self.measurements and not speed_values):
            return [], []
        if not self.measurements:
            return ["File", *speed_headers], [[recording.path.name, *speed_values]]
        time_unit = self._time_symbol()
        y_unit = recording.y_unit
        mixed_units = len({unit for unit in recording.signal_units if unit}) > 1
        pressure_unit = self._pressure_symbol()
        headers = [
            "File",
            "Region",
            "Channel",
        ]
        if self._want_psi():
            headers.append("mV / PSI")
        headers.extend(
            [
                _with_unit("Start", time_unit),
                _with_unit("End", time_unit),
                "Samples",
            ]
        )
        if self.mean_box.isChecked():
            if self._want_mv():
                headers.append(_with_unit("Mean", "" if mixed_units else y_unit))
            if self._want_psi():
                headers.append(_with_unit("Mean", pressure_unit))
        if self.max_box.isChecked():
            if self._want_mv():
                headers.append(_with_unit("Max", "" if mixed_units else y_unit))
            if self._want_psi():
                headers.append(_with_unit("Max", pressure_unit))
            headers.append(_with_unit("Time of max", time_unit))
        matrix: list[list[str]] = []
        for row in self.measurements:
            channel = row.channel
            unit = recording.signal_units[row.channel_index]
            if mixed_units and unit:
                channel = f"{channel} ({unit})"
            values = [
                row.file_name,
                row.region,
                channel,
            ]
            if self._want_psi():
                values.append(format_value(self.mv_per_psi))
            values.extend(
                [
                    format_value(self._to_display_time(row.start)),
                    format_value(self._to_display_time(row.end)),
                    str(row.n),
                ]
            )
            if self.mean_box.isChecked():
                if self._want_mv():
                    values.append(format_value(row.mean))
                if self._want_psi():
                    values.append(format_value(convert_pressure(self._psi(row.mean), self.pressure_unit)))
            if self.max_box.isChecked():
                if self._want_mv():
                    values.append(format_value(row.maximum))
                if self._want_psi():
                    values.append(format_value(convert_pressure(self._psi(row.maximum), self.pressure_unit)))
                values.append(format_value(self._to_display_time(row.time_of_max)))
            if speed_values:
                values.extend(speed_values)
            matrix.append(values)
        if speed_headers:
            headers.extend(speed_headers)
        return headers, matrix

    def _refresh_table(self) -> None:
        headers, matrix = self._result_matrix()
        self.results.clear()
        self.results.setColumnCount(len(headers))
        self.results.setHorizontalHeaderLabels(headers)
        self.results.setRowCount(len(matrix))
        for r, row in enumerate(matrix):
            color = self.measurements[r].color if r < len(self.measurements) else (160, 160, 160)
            for c, text in enumerate(row):
                item = QTableWidgetItem(text)
                if c == 1:
                    item.setBackground(QColor(color[0], color[1], color[2], 70))
                self.results.setItem(r, c, item)
        self.results.resizeColumnsToContents()

    def _clear_table(self) -> None:
        self.results.clear()
        self.results.setRowCount(0)
        self.results.setColumnCount(0)

    def _set_results_enabled(self, enabled: bool) -> None:
        self.copy_button.setEnabled(enabled)
        self.export_button.setEnabled(enabled)
        self.export_action.setEnabled(enabled)

    def copy_results(self) -> None:
        rows = self.results.rowCount()
        columns = self.results.columnCount()
        if rows == 0 or columns == 0:
            return
        headers = []
        for column in range(columns):
            item = self.results.horizontalHeaderItem(column)
            headers.append(item.text() if item is not None else "")
        lines = ["\t".join(headers)]
        for row in range(rows):
            values = []
            for column in range(columns):
                item = self.results.item(row, column)
                values.append(item.text() if item is not None else "")
            lines.append("\t".join(values))
        QApplication.clipboard().setText("\n".join(lines))
        if self._results_current:
            self._set_summary(f"Copied {rows} rows.")

    def export_results(self) -> None:
        headers, matrix = self._result_matrix()
        if not headers or self.recording is None:
            return
        default = make_analyzed_path(self.recording.path)
        path, _selected = QFileDialog.getSaveFileName(
            self,
            "Export results",
            str(default),
            "CSV (*.csv)",
        )
        if not path:
            return
        if Path(path).suffix.lower() != ".csv":
            path = path + ".csv"
        if self._write_results_csv(Path(path), headers, matrix) and self._results_current:
            self._set_summary(f"Exported {len(matrix)} rows to {Path(path).name}.")
            self._refresh_file_rail(select=self.recording.path, expand=self.recording.path)

    def compile_summary(self, *, dest: Path | None = None) -> Path | None:
        folder = self.folder
        if folder is None and self.recording is not None:
            folder = self.recording.path.parent
        if folder is None:
            self.statusBar().showMessage("Open a folder first.")
            QMessageBox.information(
                self,
                "Compile summary",
                "Open a folder of recordings, analyze the files, then compile summary data.",
            )
            return None
        sources = list_source_csvs(folder)
        outputs = list_latest_outputs(folder)
        if not outputs:
            QMessageBox.information(
                self,
                "Compile summary",
                "Analyze at least one recording in this folder first. "
                "Compile uses the latest Analyzed CSV for each file.",
            )
            return None
        headers, matrix = compile_summary_table(outputs)
        if not headers:
            QMessageBox.warning(self, "Compile summary", "The analyzed files had no parameters to compile.")
            return None
        path = dest if dest is not None else make_summary_path(folder)
        if not self._write_results_csv(path, headers, matrix):
            return None
        missing = len(sources) - len(outputs)
        summary = f"Compiled {len(matrix)} files into {path.name}."
        if missing:
            summary = f"{summary} {missing} recording(s) have no Analyzed output yet."
        self._show_matrix(headers, matrix, summary)
        return path

    def _save_analyzed_output(self, recording: Recording) -> Path | None:
        headers, matrix = self._result_matrix()
        if not headers:
            return None
        path = make_analyzed_path(recording.path)
        if self._write_results_csv(path, headers, matrix):
            return path
        return None

    def _write_results_csv(
        self,
        path: Path,
        headers: list[str],
        matrix: list[list[str]],
    ) -> bool:
        buffer = StringIO()
        writer = csv.writer(buffer, lineterminator="\r\n")
        writer.writerow(headers)
        writer.writerows(matrix)
        try:
            path.write_text(buffer.getvalue(), encoding="utf-8-sig", newline="")
        except OSError as exc:
            QMessageBox.warning(self, "Could not save output", str(exc))
            return False
        return True

    def _on_mouse_moved(self, pos) -> None:
        recording = self.recording
        if recording is None or recording.n == 0 or not recording.monotonic:
            return
        if not self.plot.sceneBoundingRect().contains(pos):
            return
        x = float(self.viewbox.mapSceneToView(pos).x())
        index = _nearest_index(recording.time, x)
        bits = [f"t = {recording.time[index]:.6f} {recording.time_unit}".rstrip()]
        for channel, unit, value in zip(
            recording.channel_names,
            recording.signal_units,
            recording.values[index],
            strict=True,
        ):
            bits.append(f"{channel} = {value:.4f} {unit}".rstrip())
        self.coord_label.setText("    ".join(bits))

    def _selected_region(self) -> Region | None:
        row = self.region_list.currentRow()
        if row < 0 or row >= len(self.regions):
            return None
        return self.regions[row]

    def _selected_stamp(self) -> Stamp | None:
        row = self.stamp_list.currentRow()
        if row < 0 or row >= len(self.stamps):
            return None
        return self.stamps[row]

    def _region_label(self, region: Region) -> str:
        unit = self._time_symbol()
        assigned = "both channels" if region.channel == CHANNEL_ALL else region.channel
        start = self._to_display_time(region.start)
        end = self._to_display_time(region.end)
        text = f"{region.name}    {start:.6f} to {end:.6f}"
        if unit:
            text = f"{text} {unit}"
        return f"{text}    {assigned}"

    def _refresh_row(self, row: int) -> None:
        item = self.region_list.item(row)
        if item is None or row >= len(self.regions):
            return
        item.setText(self._region_label(self.regions[row]))

    def _stamp_label(self, stamp: Stamp) -> str:
        unit = self._time_symbol()
        time = self._to_display_time(stamp.time)
        text = f"{stamp.name}    {time:.6f}"
        if unit:
            text = f"{text} {unit}"
        return f"{text}    {stamp.channel}"

    def _refresh_stamp_row(self, row: int) -> None:
        item = self.stamp_list.item(row)
        if item is None or row >= len(self.stamps):
            return
        item.setText(self._stamp_label(self.stamps[row]))

    def _next_stamp_name(self) -> str:
        self._next_stamp_number += 1
        return f"Stamp {self._next_stamp_number}"

    def _note_stamp_number(self, name: str) -> None:
        if name.startswith("Stamp "):
            tail = name.removeprefix("Stamp ").strip()
            if tail.isdigit():
                self._next_stamp_number = max(self._next_stamp_number, int(tail))

    def _stamp_channel_or_default(self, channel: str | None) -> str:
        names = self.recording.channel_names if self.recording is not None else ["Channel A", "Channel B"]
        if channel:
            return channel
        used = {stamp.channel for stamp in self.stamps}
        for name in names:
            if name not in used:
                return name
        return names[0] if names else "Channel A"

    def _snap_time(self, time: float) -> float:
        recording = self.recording
        if recording is None or recording.n == 0 or not recording.monotonic:
            return float(time)
        return float(recording.time[_nearest_index(recording.time, time)])

    def _stamp_from_combo(self, combo: QComboBox) -> Stamp | None:
        data = combo.currentData()
        if not isinstance(data, int) or data < 0 or data >= len(self.stamps):
            return None
        return self.stamps[data]

    def _refresh_speed_combos(self) -> None:
        previous_t1 = self._stamp_from_combo(self.t1_stamp_combo)
        previous_t2 = self._stamp_from_combo(self.t2_stamp_combo)
        self.t1_stamp_combo.blockSignals(True)
        self.t2_stamp_combo.blockSignals(True)
        for combo in (self.t1_stamp_combo, self.t2_stamp_combo):
            combo.clear()
            combo.addItem("—", -1)
            for index, stamp in enumerate(self.stamps):
                combo.addItem(f"{stamp.name} ({stamp.channel})", index)
        def _select(combo: QComboBox, stamp: Stamp | None, fallback: int | None) -> None:
            if stamp is not None and stamp in self.stamps:
                combo.setCurrentIndex(self.stamps.index(stamp) + 1)
            elif fallback is not None and 0 <= fallback < len(self.stamps):
                combo.setCurrentIndex(fallback + 1)
            else:
                combo.setCurrentIndex(0)

        _select(self.t1_stamp_combo, previous_t1, 0 if self.stamps else None)
        _select(self.t2_stamp_combo, previous_t2, 1 if len(self.stamps) >= 2 else None)
        self.t1_stamp_combo.blockSignals(False)
        self.t2_stamp_combo.blockSignals(False)

    def _assign_new_stamp_to_speed(self, index: int) -> None:
        t1 = self._stamp_from_combo(self.t1_stamp_combo)
        t2 = self._stamp_from_combo(self.t2_stamp_combo)
        stamp = self.stamps[index]
        if t1 is None:
            self.t1_stamp_combo.blockSignals(True)
            self.t1_stamp_combo.setCurrentIndex(index + 1)
            self.t1_stamp_combo.blockSignals(False)
        elif t2 is None and stamp is not t1:
            self.t2_stamp_combo.blockSignals(True)
            self.t2_stamp_combo.setCurrentIndex(index + 1)
            self.t2_stamp_combo.blockSignals(False)
        self._save_speed_stamp_choices()

    def _on_speed_inputs_changed(self) -> None:
        if self._in_sync():
            return
        sender = self.sender()
        if sender is self.t1_stamp_combo or sender is self.t2_stamp_combo:
            self._save_speed_stamp_choices()
        if sender is self.distance_spin:
            self._spacing_cm = length_to_cm(float(self.distance_spin.value()), self.length_unit)
            self.settings.setValue("transducer_spacing_cm", self._spacing_cm)
        self._update_speed_label()
        self._mark_stale()

    def _wave_speed(self):
        recording = self.recording
        t1 = self._stamp_from_combo(self.t1_stamp_combo)
        t2 = self._stamp_from_combo(self.t2_stamp_combo)
        if recording is None or t1 is None or t2 is None or t1 is t2:
            return None
        return wave_speed(t1.time, t2.time, float(self._spacing_cm), recording.time_unit)

    def _update_speed_label(self) -> None:
        result = self._wave_speed()
        if result is None:
            self.speed_label.setText(
                "Select two stamps and a spacing greater than 0. "
                f"Wave speed = spacing ({self._length_symbol()}) / |t1 − t2| (s)."
            )
            return
        speed = format_value(convert_speed(result.speed_cm_s, self.length_unit))
        delta = format_value(convert_time(result.delta_seconds, "s", self.time_unit))
        self.speed_label.setText(
            f"t1 − t2 = {delta} {self._time_symbol()}. Wave speed = {speed} {self._speed_symbol()} "
            f"(spacing / |t1 − t2|)."
        )

    def _speed_columns(self) -> tuple[list[str], list[str]]:
        result = self._wave_speed()
        t1 = self._stamp_from_combo(self.t1_stamp_combo)
        t2 = self._stamp_from_combo(self.t2_stamp_combo)
        if result is None or t1 is None or t2 is None or self.recording is None:
            return [], []
        time_unit = self._time_symbol()
        headers = [
            "T1 stamp",
            _with_unit("T1 time", time_unit),
            "T2 stamp",
            _with_unit("T2 time", time_unit),
            _with_unit("Δt", time_unit),
            _with_unit("Spacing", self._length_symbol()),
            _with_unit("Wave speed", self._speed_symbol()),
        ]
        values = [
            t1.name,
            format_value(self._to_display_time(t1.time)),
            t2.name,
            format_value(self._to_display_time(t2.time)),
            format_value(convert_time(result.delta_seconds, "s", self.time_unit)),
            format_value(convert_length(result.distance_cm, self.length_unit)),
            format_value(convert_speed(result.speed_cm_s, self.length_unit)),
        ]
        return headers, values

    def _zoom_to_selected_stamp(self) -> None:
        stamp = self._selected_stamp()
        recording = self.recording
        if stamp is None or recording is None or recording.n == 0:
            return
        span = recording.dt if math.isfinite(recording.dt) and recording.dt > 0 else 1.0
        pad = max(span * 50.0, abs(float(recording.time[-1] - recording.time[0])) * 0.05)
        y0 = float(np.min(recording.values))
        y1 = float(np.max(recording.values))
        y_pad = (y1 - y0) * 0.05 if y1 > y0 else 1.0
        self.viewbox.setXRange(stamp.time - pad, stamp.time + pad, padding=0)
        self.viewbox.setYRange(y0 - y_pad, y1 + y_pad, padding=0)

    def _save_speed_stamp_choices(self) -> None:
        t1 = self._stamp_from_combo(self.t1_stamp_combo)
        t2 = self._stamp_from_combo(self.t2_stamp_combo)
        self.settings.setValue("t1_stamp", t1.name if t1 is not None else "")
        self.settings.setValue("t2_stamp", t2.name if t2 is not None else "")

    def _restore_speed_stamp_choices(self) -> None:
        t1_name = str(self.settings.value("t1_stamp", "") or "")
        t2_name = str(self.settings.value("t2_stamp", "") or "")
        names = [stamp.name for stamp in self.stamps]
        self.t1_stamp_combo.blockSignals(True)
        self.t2_stamp_combo.blockSignals(True)
        if t1_name in names:
            self.t1_stamp_combo.setCurrentIndex(names.index(t1_name) + 1)
        if t2_name in names:
            self.t2_stamp_combo.setCurrentIndex(names.index(t2_name) + 1)
        self.t1_stamp_combo.blockSignals(False)
        self.t2_stamp_combo.blockSignals(False)

    def _swatch(self, color: tuple[int, int, int]) -> QIcon:
        pixmap = QPixmap(14, 14)
        pixmap.fill(QColor(*color))
        return QIcon(pixmap)

    def _next_default_name(self) -> str:
        self._next_region_number += 1
        return f"Region {self._next_region_number}"

    def _note_region_number(self, name: str) -> None:
        if name.startswith("Region "):
            tail = name.removeprefix("Region ").strip()
            if tail.isdigit():
                self._next_region_number = max(self._next_region_number, int(tail))

    def _load_saved_regions(self) -> None:
        raw = self.settings.value("regions", "")
        if not raw:
            return
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError:
            return
        if not isinstance(payload, list):
            return
        for entry in payload:
            if not isinstance(entry, dict):
                continue
            try:
                start = float(entry["start"])
                end = float(entry["end"])
            except (KeyError, TypeError, ValueError):
                continue
            name = str(entry.get("name") or "").strip()
            if not name:
                name = self._next_default_name()
            else:
                self._note_region_number(name)
            color = _color_from(entry.get("color"))
            if color is None:
                color = REGION_COLORS[self._color_index % len(REGION_COLORS)]
            self._color_index += 1
            if end < start:
                start, end = end, start
            channel = _normalize_channel(entry.get("channel"))
            region = Region(name=name, start=start, end=end, color=color, channel=channel)
            self.regions.append(region)
            item = QListWidgetItem(self._region_label(region))
            item.setIcon(self._swatch(color))
            self.region_list.addItem(item)
        if self.regions:
            self.region_list.setCurrentRow(0)
            self.remove_action.setEnabled(True)

    def _save_regions(self) -> None:
        if self._in_sync():
            return
        payload = [
            {
                "name": region.name,
                "start": region.start,
                "end": region.end,
                "color": list(region.color),
                "channel": region.channel,
            }
            for region in self.regions
        ]
        self.settings.setValue("regions", json.dumps(payload))

    def _load_saved_stamps(self) -> None:
        raw = self.settings.value("stamps", "")
        if not raw:
            return
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError:
            return
        if not isinstance(payload, list):
            return
        for entry in payload:
            if not isinstance(entry, dict):
                continue
            try:
                time = float(entry["time"])
            except (KeyError, TypeError, ValueError):
                continue
            name = str(entry.get("name") or "").strip()
            if not name:
                name = self._next_stamp_name()
            else:
                self._note_stamp_number(name)
            color = _color_from(entry.get("color"))
            if color is None:
                color = REGION_COLORS[self._stamp_color_index % len(REGION_COLORS)]
            self._stamp_color_index += 1
            channel = str(entry.get("channel") or "").strip() or "Channel A"
            stamp = Stamp(name=name, time=time, channel=channel, color=color)
            self.stamps.append(stamp)
            item = QListWidgetItem(self._stamp_label(stamp))
            item.setIcon(self._swatch(color))
            self.stamp_list.addItem(item)
        if self.stamps:
            self.stamp_list.setCurrentRow(0)
            self.remove_stamp_action.setEnabled(True)

    def _save_stamps(self) -> None:
        if self._in_sync():
            return
        payload = [
            {
                "name": stamp.name,
                "time": stamp.time,
                "channel": stamp.channel,
                "color": list(stamp.color),
            }
            for stamp in self.stamps
        ]
        self.settings.setValue("stamps", json.dumps(payload))

    def dragEnterEvent(self, event) -> None:
        if _csv_paths(event):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event) -> None:
        paths = _csv_paths(event)
        if not paths:
            event.ignore()
            return
        self.load_file(paths[0])
        event.acceptProposedAction()

    def closeEvent(self, event) -> None:
        self._save_regions()
        self._save_stamps()
        self._save_speed_stamp_choices()
        self._save_calibration()
        self.settings.setValue("geometry", self.saveGeometry())
        self.settings.setValue("want_mean", self.mean_box.isChecked())
        self.settings.setValue("want_max", self.max_box.isChecked())
        self.settings.setValue("output_units", self.output_units)
        self.settings.setValue("transducer_spacing_cm", self.distance_spin.value())
        super().closeEvent(event)


def _color_from(value) -> tuple[int, int, int] | None:
    if not isinstance(value, (list, tuple)) or len(value) != 3:
        return None
    try:
        return (int(value[0]), int(value[1]), int(value[2]))
    except (TypeError, ValueError):
        return None


def _nearest_index(time: np.ndarray, x: float) -> int:
    index = int(np.searchsorted(time, x))
    if index <= 0:
        return 0
    if index >= time.size:
        return int(time.size - 1)
    if abs(float(time[index] - x)) < abs(float(time[index - 1] - x)):
        return index
    return index - 1


def _pass_through(region: pg.LinearRegionItem) -> None:
    region.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
    for line in region.lines:
        line.setAcceptedMouseButtons(Qt.MouseButton.NoButton)


def _csv_paths(event) -> list[str]:
    mime = event.mimeData()
    if not mime.hasUrls():
        return []
    paths = []
    for url in mime.urls():
        local = url.toLocalFile()
        if local.lower().endswith(".csv"):
            paths.append(local)
    return paths


def main() -> None:
    if sys.platform == "win32":
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("LaingLab.PyPSI")
    app = QApplication(sys.argv)
    app.setApplicationName("PyPSI")
    app.setOrganizationName("LaingLab")
    window = MainWindow()
    if len(sys.argv) > 1:
        window.load_file(sys.argv[1])
    window.show()
    sys.exit(app.exec())
