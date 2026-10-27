"""Desktop window for overlaid transducer traces and Clampfit-style search regions."""

from __future__ import annotations

import csv
import json
import math
import sys
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import QSettings, Qt, Signal
from PySide6.QtGui import QAction, QColor, QIcon, QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QDoubleSpinBox,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QToolBar,
    QVBoxLayout,
    QWidget,
)

from pressure_regions.io_csv import LoadError, Recording, format_sample_rate, load_recording
from pressure_regions.measure import measure_window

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

HELP_TEXT = """\
Open a CSV with time in column A and transducer signals in columns B and C.
Both signals are drawn on one graph.

Search regions are time windows, the same idea as Clampfit cursors.

Add region places a window on the current view. Drag its middle to move it, or drag either edge to resize it.
Draw region: drag across the trace to create a window. Click the button again to pan.
The start and end boxes set the same edges. Double-click a region in the list to zoom to it.

Analyze measures every sample inside each region, on every channel.
Mean is the average of those samples.
Max is the largest sample. The table also lists the time of that sample. If that value occurs more than once, the earliest time is kept.
Samples that land on either edge are included.

Mean and Max can be used together or one at a time. Copy and Export write the table for Excel.
Regions stay in place when you open another file, and they are remembered the next time you start the program.

Ctrl+O opens a file. Ctrl+Enter runs Analyze.\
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

    def __init__(self) -> None:
        super().__init__()
        self.draw_mode = False

    def mouseDragEvent(self, ev, axis=None):
        if not self.draw_mode or axis is not None or not _is_left_button(ev):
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


@dataclass
class Region:
    name: str
    start: float
    end: float
    color: tuple[int, int, int]
    item: pg.LinearRegionItem | None = None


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


class MainWindow(QMainWindow):
    def __init__(self, settings: QSettings | None = None) -> None:
        super().__init__()
        pg.setConfigOptions(antialias=False, background="w", foreground="#222222")
        self.settings = settings or QSettings("LaingLab", "PressureRegions")
        self.recording: Recording | None = None
        self.regions: list[Region] = []
        self.measurements: list[ResultRow] = []
        self.curves: list[pg.PlotDataItem] = []
        self._channel_actions: list[QAction] = []
        self._sync_depth = 0
        self._results_current = False
        self._next_region_number = 0
        self._color_index = 0

        self.setWindowTitle("Pressure Regions")
        self.setAcceptDrops(True)
        self._build_actions()
        self._build_ui()
        self._load_saved_regions()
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

        self.view_all_action = QAction("View all", self)
        self.view_all_action.setEnabled(False)
        self.view_all_action.triggered.connect(self.view_all)

        file_menu = self.menuBar().addMenu("File")
        file_menu.addAction(self.open_action)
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
        toolbar.addAction(self.view_all_action)
        self._channel_separator = toolbar.addSeparator()
        self.toolbar = toolbar

    def _build_ui(self) -> None:
        self.viewbox = DrawViewBox()
        self.viewbox.previewChanged.connect(self._on_preview)
        self.viewbox.drawFinished.connect(self._on_drawn)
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

        form = QFormLayout()
        form.addRow("Name", self.name_edit)
        form.addRow("Start", self.start_spin)
        form.addRow("End", self.end_spin)

        regions_box = QGroupBox("Search regions")
        regions_layout = QVBoxLayout(regions_box)
        hint = QLabel("Drag a shaded region to move it. Drag either edge to resize it.")
        hint.setWordWrap(True)
        regions_layout.addWidget(hint)
        regions_layout.addWidget(self.region_list, stretch=1)
        regions_layout.addLayout(form)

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
        measure_layout.addWidget(self.analyze_button)

        self.summary_label = QLabel("Open a CSV, add a search region, then press Analyze.")
        self.summary_label.setWordWrap(True)
        self.results = QTableWidget(0, 0)
        self.results.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.results.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.results.setAlternatingRowColors(True)
        self.results.horizontalHeader().setStretchLastSection(True)
        self.results.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)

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

        side = QWidget()
        side_layout = QVBoxLayout(side)
        side_layout.setContentsMargins(8, 8, 8, 8)
        side_layout.addWidget(regions_box, stretch=2)
        side_layout.addWidget(measure_box)
        side_layout.addWidget(self.summary_label)
        side_layout.addWidget(self.results, stretch=3)
        side_layout.addLayout(result_buttons)
        side.setMinimumWidth(340)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.addWidget(self.plot)
        splitter.addWidget(side)
        splitter.setStretchFactor(0, 4)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([900, 380])
        self.setCentralWidget(splitter)

        self.coord_label = QLabel("")
        self.coord_label.setMinimumWidth(280)
        self.statusBar().addPermanentWidget(self.coord_label)

    def _make_spin(self) -> QDoubleSpinBox:
        spin = QDoubleSpinBox()
        spin.setRange(-1e12, 1e12)
        spin.setDecimals(6)
        spin.setKeyboardTracking(False)
        spin.setEnabled(False)
        return spin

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

    def _bool_setting(self, key: str, default: bool) -> bool:
        value = self.settings.value(key, default)
        if isinstance(value, str):
            return value.lower() in {"1", "true", "yes"}
        return bool(value)

    def _show_help(self) -> None:
        QMessageBox.information(self, "How to measure", HELP_TEXT)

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

    def load_file(self, path: str | Path) -> bool:
        path = Path(path)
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
        self.settings.setValue("last_dir", str(path.parent))
        return True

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
        self.view_all_action.setEnabled(True)
        self.setWindowTitle(f"Pressure Regions - {recording.path.name}")
        if self.regions:
            self._set_summary("Press Analyze to measure the search regions.")
            if self.region_list.currentRow() < 0:
                self.region_list.setCurrentRow(0)
        else:
            self._set_summary("Add a search region, then press Analyze.")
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
            self._channel_actions.append(self.toolbar.addWidget(box))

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
        step = recording.dt if math.isfinite(recording.dt) and recording.dt > 0 else span / 1000.0
        decimals = 9 if step < 1e-6 else 6
        with self._sync():
            for spin in (self.start_spin, self.end_spin):
                spin.setRange(min(points) - span, max(points) + span)
                spin.setDecimals(decimals)
                spin.setSingleStep(step)

    def _set_summary(self, text: str, *, warning: bool = False) -> None:
        self.summary_label.setText(text)
        color = "#9a3412" if warning else "#333333"
        self.summary_label.setStyleSheet(f"color: {color};")

    def _set_draw_mode(self, enabled: bool) -> None:
        self.viewbox.draw_mode = enabled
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

    def add_region(self, start: float, end: float, name: str | None = None) -> None:
        if end < start:
            start, end = end, start
        if name is None or not str(name).strip():
            name = self._next_default_name()
        else:
            self._note_region_number(name)
            name = str(name).strip()
        color = REGION_COLORS[self._color_index % len(REGION_COLORS)]
        self._color_index += 1
        region = Region(name=name, start=float(start), end=float(end), color=color)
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

    def _attach_all(self) -> None:
        for region in self.regions:
            self._attach(region)
        self._restyle()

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

    def _apply_mouse_policy(self, region: Region) -> None:
        if region.item is None:
            return
        buttons = Qt.MouseButton.NoButton if self.draw_action.isChecked() else Qt.MouseButton.LeftButton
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

    def _on_region_moved(self, region: Region) -> None:
        if self._in_sync() or region.item is None:
            return
        lo, hi = region.item.getRegion()
        region.start, region.end = float(lo), float(hi)
        row = self.regions.index(region)
        with self._sync():
            if self.region_list.currentRow() != row:
                self.region_list.setCurrentRow(row)
            self.start_spin.setValue(region.start)
            self.end_spin.setValue(region.end)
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
            self.start_spin.setValue(region.start)
            self.end_spin.setValue(region.end)
        self.name_edit.setEnabled(True)
        self.start_spin.setEnabled(True)
        self.end_spin.setEnabled(True)
        self.remove_action.setEnabled(True)

    def _clear_fields(self) -> None:
        with self._sync():
            self.name_edit.clear()
            self.start_spin.setValue(0.0)
            self.end_spin.setValue(0.0)
        self.name_edit.setEnabled(False)
        self.start_spin.setEnabled(False)
        self.end_spin.setEnabled(False)

    def _on_bounds_edited(self) -> None:
        if self._in_sync():
            return
        region = self._selected_region()
        if region is None:
            return
        start = float(self.start_spin.value())
        end = float(self.end_spin.value())
        if region.item is not None:
            with self._sync():
                region.item.setRegion((start, end))
            lo, hi = region.item.getRegion()
        else:
            lo, hi = (start, end) if start <= end else (end, start)
        region.start, region.end = float(lo), float(hi)
        with self._sync():
            self.start_spin.setValue(region.start)
            self.end_spin.setValue(region.end)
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

    def analyze(self) -> None:
        recording = self.recording
        if recording is None:
            self.statusBar().showMessage("Open a CSV first.")
            return
        if not self.regions:
            self.statusBar().showMessage("Add a search region first.")
            return
        rows: list[ResultRow] = []
        for region in self.regions:
            lo, hi = sorted((region.start, region.end))
            for index, channel in enumerate(recording.channel_names):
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
        self._set_summary(
            f"Measured {len(self.regions)} regions on {recording.n_channels} channels."
        )
        self._update_status()

    def _mark_stale(self) -> None:
        if not self.measurements or not self._results_current:
            return
        self._results_current = False
        self.markers.setData([], [])
        self._set_summary("Regions changed. Press Analyze to update.", warning=True)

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
        if recording is None or not self.measurements:
            return [], []
        time_unit = recording.time_unit
        y_unit = recording.y_unit
        mixed_units = len({unit for unit in recording.signal_units if unit}) > 1
        headers = [
            "File",
            "Region",
            "Channel",
            _with_unit("Start", time_unit),
            _with_unit("End", time_unit),
            "Samples",
        ]
        if self.mean_box.isChecked():
            headers.append(_with_unit("Mean", "" if mixed_units else y_unit))
        if self.max_box.isChecked():
            headers.append(_with_unit("Max", "" if mixed_units else y_unit))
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
                format_value(row.start),
                format_value(row.end),
                str(row.n),
            ]
            if self.mean_box.isChecked():
                values.append(format_value(row.mean))
            if self.max_box.isChecked():
                values.append(format_value(row.maximum))
                values.append(format_value(row.time_of_max))
            matrix.append(values)
        return headers, matrix

    def _refresh_table(self) -> None:
        headers, matrix = self._result_matrix()
        self.results.clear()
        self.results.setColumnCount(len(headers))
        self.results.setHorizontalHeaderLabels(headers)
        self.results.setRowCount(len(matrix))
        for r, row in enumerate(matrix):
            color = self.measurements[r].color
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
        headers, matrix = self._result_matrix()
        if not headers:
            return
        lines = ["\t".join(headers)]
        lines.extend("\t".join(row) for row in matrix)
        QApplication.clipboard().setText("\n".join(lines))
        if self._results_current:
            self._set_summary(f"Copied {len(matrix)} rows.")

    def export_results(self) -> None:
        headers, matrix = self._result_matrix()
        if not headers or self.recording is None:
            return
        default = self.recording.path.with_name(self.recording.path.stem + "_regions.csv")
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
        from io import StringIO

        buffer = StringIO()
        writer = csv.writer(buffer, lineterminator="\r\n")
        writer.writerow(headers)
        writer.writerows(matrix)
        try:
            Path(path).write_text(buffer.getvalue(), encoding="utf-8-sig", newline="")
        except OSError as exc:
            QMessageBox.warning(self, "Could not export", str(exc))
            return
        if self._results_current:
            self._set_summary(f"Exported {len(matrix)} rows to {Path(path).name}.")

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

    def _region_label(self, region: Region) -> str:
        unit = self.recording.time_unit if self.recording is not None else ""
        text = f"{region.name}    {region.start:.6f} to {region.end:.6f}"
        return f"{text} {unit}".rstrip()

    def _refresh_row(self, row: int) -> None:
        item = self.region_list.item(row)
        if item is None or row >= len(self.regions):
            return
        item.setText(self._region_label(self.regions[row]))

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
            region = Region(name=name, start=start, end=end, color=color)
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
            }
            for region in self.regions
        ]
        self.settings.setValue("regions", json.dumps(payload))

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
        self.settings.setValue("geometry", self.saveGeometry())
        self.settings.setValue("want_mean", self.mean_box.isChecked())
        self.settings.setValue("want_max", self.max_box.isChecked())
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

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("LaingLab.PressureRegions")
    app = QApplication(sys.argv)
    app.setApplicationName("Pressure Regions")
    app.setOrganizationName("LaingLab")
    window = MainWindow()
    if len(sys.argv) > 1:
        window.load_file(sys.argv[1])
    window.show()
    sys.exit(app.exec())
