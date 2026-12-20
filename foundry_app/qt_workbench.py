"""PySide6 interface for the Foundry Analysis Workbench.

The UI is deliberately organized around a short, visible job flow. Calculation,
Cast parsing, and solver code remain in the existing non-UI modules.
"""
from __future__ import annotations

import csv
from dataclasses import asdict, replace
from io import BytesIO
import json
import math
import sys
from pathlib import Path

import numpy as np
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.font_manager import FontProperties
from matplotlib.mathtext import math_to_image
from matplotlib.figure import Figure
from PySide6.QtCore import QEasingCurve, QObject, QPointF, QPropertyAnimation, QRectF, QSize, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDoubleSpinBox, QFileDialog, QFormLayout,
    QFrame, QGraphicsOpacityEffect, QGridLayout, QHBoxLayout, QLabel, QLayout, QLineEdit, QMainWindow, QMessageBox,
    QPushButton, QProgressBar, QScrollArea, QSizePolicy, QSlider, QSpinBox,
    QStackedWidget, QTabWidget, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from cast_results import (
    CastTemperatureData, audit_temperature_coverage,
    read_cast_sensor_history_with_locations, read_temperature_files,
)
from foundry_app.cast_materials import discover_cast_material_libraries, interpolate, read_cast_sand_materials
from foundry_app.moisture_solver_1d import MoistureColumnConfig, estimate_moisture_column_steps, simulate_moisture_column
from foundry_app.moisture_solver_3d import MoistureGrid3DConfig, _psat_if97_array, simulate_moisture_grid_3d
from foundry_app.coupled_gas_network import GasFlowEdge, GasNetworkConfig, GasSpecies
from foundry_app.coupled_moisture_gas import CoupledMoistureGasResult, simulate_coupled_moisture_gas
from foundry_app.binder_kinetics import BinderReaction
from foundry_app.richards_flow_3d import RichardsGrid3DConfig
from foundry_app.simulation_data import (
    FIELD_KEYS, CompatibilityCheck, SimulationDataset, dataset_from_moisture_result,
    load_npz_simulation, save_moisture_result_npz,
)
from foundry_app.level1_thermal import (
    LevelOneConfig, read_nodes_csv, read_nodal_temperature_csv,
    read_triangles_csv, run_level_one,
)
from foundry_app.vent_distribution import GasSource, VentDistributionConfig, VentOutlet, solve_vent_distribution
from vent_efficiency_checker import afs_to_perm_m2
from vent_vision_pipeline import build_conditions
from step_geometry import inspect_step
from foundry_app.tetra_fv import read_gmsh_tetra
from foundry_app.tetra_moisture import RichardsMaterial, simulate_tetra_moisture
from foundry_app.field_comparison import compare_tetra_temperature


APP_VERSION = "5.3.0-dev"

COLORS = {
    "bg": "#F5F7F5", "paper": "#FFFFFF", "ink": "#1C3438", "muted": "#52666A",
    "teal": "#126F68", "teal_dark": "#0B514D", "gold": "#D9A72E",
    "line": "#D8E3DF", "mint": "#E9F5F1", "amber": "#FFF4D9",
    "red": "#9A3C32", "blue": "#EAF2F8",
}


class EquationLabel(QLabel):
    """Typeset math that scales to the available card width without distortion."""
    def __init__(self, pixmap: QPixmap, accessible_text: str):
        super().__init__()
        self._source_pixmap = pixmap
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setAccessibleName(accessible_text)
        self.setToolTip(accessible_text)
        self.setMinimumWidth(0)
        self.setMinimumHeight(pixmap.height() + 8)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self._fit_equation()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit_equation()

    def _fit_equation(self):
        width = max(1, self.width() - 8)
        height = max(1, self.height() - 8)
        self.setPixmap(self._source_pixmap.scaled(
            QSize(width, height), Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        ))


def _equation_label(latex: str, accessible_text: str) -> QLabel:
    """Render a math expression as a typeset equation image for the Qt UI."""
    stream = BytesIO()
    math_to_image(
        f"${latex}$", stream, prop=FontProperties(size=13), dpi=160,
        format="png", color=COLORS["ink"],
    )
    pixmap = QPixmap.fromImage(QImage.fromData(stream.getvalue()))
    return EquationLabel(pixmap, accessible_text)


class Card(QFrame):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("Card")


class GlowButton(QPushButton):
    """Rounded button with immediate feedback and a traveling gold edge on hover."""
    def __init__(self, text: str, *, primary=False, parent=None):
        super().__init__(text, parent)
        self.primary = primary
        self._hovering = False
        self._angle = 0
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumHeight(42)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName(text)
        self._timer = QTimer(self)
        self._timer.setInterval(28)
        self._timer.timeout.connect(self._advance_glow)

    def enterEvent(self, event):
        self._hovering = True
        self._timer.start()
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._hovering = False
        self._timer.stop()
        self.update()
        super().leaveEvent(event)

    def _advance_glow(self):
        self._angle = (self._angle + 9) % 360
        self.update()

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect()).adjusted(1.5, 1.5, -1.5, -1.5)
        path = QPainterPath()
        path.addRoundedRect(rect, 13, 13)
        if not self.isEnabled():
            fill = QColor("#E8EEEC")
        elif self.isDown():
            fill = QColor(COLORS["teal_dark"] if self.primary else "#E5EEEB")
        elif self.primary:
            fill = QColor(COLORS["teal"])
        else:
            fill = QColor(COLORS["paper"])
        painter.fillPath(path, fill)
        painter.setPen(QPen(QColor(COLORS["line"]), 1.2))
        painter.drawPath(path)
        if self.hasFocus() and self.isEnabled():
            focus_path = QPainterPath()
            focus_path.addRoundedRect(rect.adjusted(2, 2, -2, -2), 11, 11)
            painter.setPen(QPen(QColor(COLORS["gold"]), 1.5))
            painter.drawPath(focus_path)
        if self._hovering and self.isEnabled():
            arc = QPainterPath()
            count = 42
            for index in range(count + 1):
                t = ((self._angle / 360.0) + index / 220.0) % 1.0
                point = path.pointAtPercent(t)
                if index == 0:
                    arc.moveTo(point)
                else:
                    arc.lineTo(point)
            painter.setPen(QPen(QColor(COLORS["gold"]), 2.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            painter.drawPath(arc)
        painter.setPen(QColor(COLORS["muted"] if not self.isEnabled() else "#FFFFFF" if self.primary else COLORS["ink"]))
        font = painter.font()
        font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(font)
        painter.drawText(self.rect().adjusted(12, 0, -12, 0), Qt.AlignmentFlag.AlignCenter, self.text())


class Worker(QThread):
    succeeded = Signal(object)
    failed = Signal(str)

    def __init__(self, fn, parent=None):
        super().__init__(parent)
        self.fn = fn

    def run(self):
        try:
            self.succeeded.emit(self.fn())
        except Exception as exc:  # surface backend errors in the visible status area
            self.failed.emit(str(exc))


class SimulationLoadWorker(QThread):
    succeeded = Signal(object)
    failed = Signal(str)
    check_changed = Signal(str, str)

    def __init__(self, path: str, parent=None):
        super().__init__(parent)
        self.path = path

    def run(self):
        try:
            result = load_npz_simulation(self.path, self.check_changed.emit)
            self.succeeded.emit(result)
        except Exception as exc:
            self.failed.emit(str(exc))


class GasSliceWidget(QWidget):
    """Interactive Qt slice viewer for fields exposed by SimulationDataset."""

    DISPLAY_FIELDS = {
        "temperature_c": ("Temperature", "°C"),
        "liquid_water_kg_m3": ("Liquid water", "kg/m³"),
        "richards_volumetric_water_content": ("Mobile liquid content (Richards)", "m³/m³"),
        "vapour_water_kg_m3": ("Steam inventory density", "kg/m³"),
        "steam_reference_volume_cm3_per_cell": ("Steam reference volume per cell", "cm³/cell"),
        "vapour_partial_pressure_pa": ("Steam partial pressure", "Pa"),
        "steam_partial_pressure_kpa": ("Steam partial pressure", "kPa"),
        "gas_pressure_pa": ("Total gas pressure", "Pa"),
        "gas_pressure_kpa": ("Total gas pressure", "kPa"),
        "binder_gas_mass_kg_per_cell": ("Binder gas inventory", "kg/cell"),
        "permeability_m2": ("Permeability", "m²"),
    }

    def __init__(self, parent=None):
        super().__init__(parent)
        self.dataset: SimulationDataset | None = None
        self.figure = Figure(figsize=(7.0, 4.8), tight_layout=True)
        self.canvas = FigureCanvasQTAgg(self.figure)
        self.axes = self.figure.add_subplot(111)
        self.field_combo = QComboBox()
        self.plane_combo = QComboBox()
        self.plane_combo.addItem("XY slice", "xy")
        self.plane_combo.addItem("XZ slice", "xz")
        self.plane_combo.addItem("YZ slice", "yz")
        self.time_slider = QSlider(Qt.Orientation.Horizontal)
        self.slice_slider = QSlider(Qt.Orientation.Horizontal)
        self.time_label = QLabel("Time: —")
        self.slice_label = QLabel("Section: —")
        self.status_label = QLabel("Run a 3D model or open a supported simulation archive.")
        self.status_label.setObjectName("Hint")
        self.status_label.setWordWrap(True)
        controls = QGridLayout()
        controls.addWidget(Field("Field", self.field_combo, "Only fields in the selected file are listed."), 0, 0)
        controls.addWidget(Field("Cross-section", self.plane_combo, "Inspect an XY, XZ or YZ slice."), 0, 1)
        controls.addWidget(self.time_label, 1, 0)
        controls.addWidget(self.time_slider, 1, 1)
        controls.addWidget(self.slice_label, 2, 0)
        controls.addWidget(self.slice_slider, 2, 1)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.addLayout(controls)
        layout.addWidget(self.canvas, 1)
        layout.addWidget(self.status_label)
        self.field_combo.currentIndexChanged.connect(self.refresh)
        self.plane_combo.currentIndexChanged.connect(self._update_slider_ranges)
        self.time_slider.valueChanged.connect(self.refresh)
        self.slice_slider.valueChanged.connect(self.refresh)
        self._colorbar = None
        self.refresh()

    def set_dataset(self, dataset: SimulationDataset | None):
        self.dataset = dataset
        self.field_combo.blockSignals(True)
        self.field_combo.clear()
        if dataset is None:
            self.field_combo.blockSignals(False)
            self.time_slider.setRange(0, 0)
            self.slice_slider.setRange(0, 0)
            self.refresh()
            return
        preferred = ("steam_reference_volume_cm3_per_cell", "vapour_water_kg_m3",
                     "gas_pressure_pa", "temperature_c")
        ordered = [key for key in preferred if key in dataset.fields]
        ordered += [key for key in dataset.fields if key not in ordered]
        for key in ordered:
            label, unit = self.DISPLAY_FIELDS.get(key, (key.replace("_", " ").title(), ""))
            self.field_combo.addItem(f"{label} ({unit})" if unit else label, key)
        self.field_combo.blockSignals(False)
        self.time_slider.setRange(0, max(0, len(dataset.times_s) - 1))
        self.time_slider.setValue(max(0, len(dataset.times_s) - 1))
        self._update_slider_ranges()
        self.refresh()

    def _update_slider_ranges(self, *_):
        if self.dataset is None:
            self.slice_slider.setRange(0, 0)
            self.slice_label.setText("Section: —")
            return
        nz, ny, nx = self.dataset.grid_shape
        axis = self.plane_combo.currentData()
        count = {"xy": nz, "xz": ny, "yz": nx}[axis]
        self.slice_slider.setRange(0, max(0, count - 1))
        self.slice_slider.setValue(count // 2)
        self.refresh()

    def refresh(self, *_):
        if self._colorbar is not None:
            try:
                self._colorbar.remove()
            except (KeyError, AttributeError, ValueError):
                pass
            self._colorbar = None
        self.axes.clear()
        if self.dataset is None or self.field_combo.count() == 0:
            self.axes.text(0.5, 0.5, "No compatible 3D field loaded yet.",
                           transform=self.axes.transAxes, ha="center", va="center")
            self.axes.set_axis_off()
            self.canvas.draw_idle()
            return
        self.axes.set_axis_on()
        field_name = self.field_combo.currentData()
        values = self.dataset.fields[field_name]
        time_index = self.time_slider.value()
        frame = values[time_index]
        mask = self.dataset.sand_mask
        axis = self.plane_combo.currentData()
        section_index = self.slice_slider.value()
        if axis == "xy":
            data, mask_slice = frame[section_index, :, :], mask[section_index, :, :]
            x_label, y_label = "X", "Y"
            extent = self._extent((0, 1))
            section_name = f"Z index {section_index + 1}/{mask.shape[0]}"
        elif axis == "xz":
            data, mask_slice = frame[:, section_index, :], mask[:, section_index, :]
            x_label, y_label = "X", "Z"
            extent = self._extent((0, 2))
            section_name = f"Y index {section_index + 1}/{mask.shape[1]}"
        else:
            data, mask_slice = frame[:, :, section_index], mask[:, :, section_index]
            x_label, y_label = "Y", "Z"
            extent = self._extent((1, 2))
            section_name = f"X index {section_index + 1}/{mask.shape[2]}"
        plotted = np.ma.array(data, mask=(~mask_slice) | (~np.isfinite(data)))
        if plotted.count() == 0:
            self.axes.text(0.5, 0.5, "No valid sand cells in this section.",
                           transform=self.axes.transAxes, ha="center", va="center")
            self.axes.set_axis_off()
            self.canvas.draw_idle()
            return
        image = self.axes.imshow(plotted, origin="lower", interpolation="nearest",
                                 aspect="auto", cmap="turbo", extent=extent)
        label, units = self.DISPLAY_FIELDS.get(field_name, (field_name, ""))
        self._colorbar = self.figure.colorbar(image, ax=self.axes, fraction=0.046, pad=0.04)
        self._colorbar.set_label(units)
        self.axes.set_xlabel(f"{x_label} position (m)" if self.dataset.lengths_xyz_m else f"{x_label} cell index")
        self.axes.set_ylabel(f"{y_label} position (m)" if self.dataset.lengths_xyz_m else f"{y_label} cell index")
        self.axes.set_title(f"{label} · {section_name} · t = {self.dataset.times_s[time_index]:.6g} s")
        self.time_label.setText(f"Time: {self.dataset.times_s[time_index]:.6g} s  ({time_index + 1}/{len(self.dataset.times_s)})")
        self.slice_label.setText(f"Section: {section_name}")
        self.status_label.setText(
            "This is a 2D slice of the stored field. Steam reference volume excludes liquid water and binder gas; it is not a gas-pore volume or a porosity verdict."
            if "steam" in field_name or "vapour" in field_name else
            "The plot shows stored simulation data. Missing physical fields are not estimated or substituted."
        )
        self.canvas.draw_idle()

    def _extent(self, coordinate_indices: tuple[int, int]):
        if self.dataset.lengths_xyz_m is None:
            return None
        lengths = self.dataset.lengths_xyz_m
        return (0.0, lengths[coordinate_indices[0]],
                0.0, lengths[coordinate_indices[1]])


class CastDropZone(QFrame):
    """Drop a Cast CSV/TXT directly into the guided import flow."""
    files_dropped = Signal(list)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("DropZone")
        self.setAcceptDrops(True)
        self.setMinimumHeight(82)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 12, 16, 12)
        title = QLabel("Drop the temperature file here")
        title.setObjectName("DropTitle")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hint = QLabel("CSV or TXT · or choose a file above")
        hint.setObjectName("Hint")
        hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(title)
        layout.addWidget(hint)

    def dragEnterEvent(self, event):
        urls = event.mimeData().urls() if event.mimeData().hasUrls() else []
        if urls and all(Path(url.toLocalFile()).suffix.lower() in (".csv", ".txt") for url in urls):
            self.setProperty("dragging", True)
            self.style().unpolish(self)
            self.style().polish(self)
            event.acceptProposedAction()
            return
        event.ignore()

    def dragLeaveEvent(self, event):
        self.setProperty("dragging", False)
        self.style().unpolish(self)
        self.style().polish(self)
        super().dragLeaveEvent(event)

    def dropEvent(self, event):
        paths = [url.toLocalFile() for url in event.mimeData().urls() if url.isLocalFile()]
        self.setProperty("dragging", False)
        self.style().unpolish(self)
        self.style().polish(self)
        if paths and all(Path(path).suffix.lower() in (".csv", ".txt") for path in paths):
            self.files_dropped.emit(paths)
            event.acceptProposedAction()
        else:
            event.ignore()


class Field(QWidget):
    def __init__(self, label: str, control: QWidget, help_text="", parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        layout.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)
        title = QLabel(label)
        title.setObjectName("FieldLabel")
        layout.addWidget(title)
        layout.addWidget(control)
        control.setMinimumHeight(max(control.minimumHeight(), 34))
        if help_text:
            hint = QLabel(help_text)
            hint.setObjectName("Hint")
            hint.setWordWrap(True)
            layout.addWidget(hint)
        self.setMinimumHeight(max(78, layout.sizeHint().height()))


class FlowPage(QWidget):
    changed = Signal()

    def __init__(self, title: str, subtitle: str, parent=None):
        super().__init__(parent)
        self.root = QVBoxLayout(self)
        self.root.setContentsMargins(30, 24, 30, 28)
        self.root.setSpacing(16)
        heading = QLabel(title)
        heading.setObjectName("PageTitle")
        self.root.addWidget(heading)
        intro = QLabel(subtitle)
        intro.setObjectName("PageIntro")
        intro.setWordWrap(True)
        self.root.addWidget(intro)

    def card(self, parent_layout=None):
        card = Card()
        layout = QVBoxLayout(card)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(12)
        (parent_layout or self.root).addWidget(card)
        return card, layout

    def status(self, text="", kind="info"):
        if not hasattr(self, "status_label"):
            self.status_label = QLabel()
            self.status_label.setObjectName("Status")
            self.status_label.setWordWrap(True)
            self.root.addWidget(self.status_label)
        self.status_label.setProperty("kind", kind)
        self.status_label.setText(text)
        self.status_label.style().unpolish(self.status_label)
        self.status_label.style().polish(self.status_label)


class Workbench(QMainWindow):
    PAGE_HOME = 0
    PAGE_CAST = 1
    PAGE_SAND = 2
    PAGE_MOISTURE = 3
    PAGE_RESULTS = 4
    PAGE_VENT = 5
    PAGE_GEOMETRY = 6

    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"Foundry Workbench {APP_VERSION}")
        self.setMinimumSize(1100, 720)
        self.resize(1360, 900)
        self.cast_data: CastTemperatureData | None = None
        self.cast_records = {}
        self.selected_sand_record = None
        self.boundary_history = None
        self.result_1d = None
        self.result_3d = None
        self.result_richards = None
        self.tetra_mesh = None
        self.tetra_result = None
        self.result_coupled_gas: CoupledMoistureGasResult | None = None
        self.gas_dataset: SimulationDataset | None = None
        self.worker = None
        self.simulation_loader = None
        self.vent_report = None
        self.vent_model_inputs = None
        self.vent_allowable_pa = None
        self.vent_geometry_source = "Manual/default inputs"
        self.step_geometry_result = None
        self._applying_step_geometry = False
        self._build_shell()
        self._build_pages()
        self._load_sand_records()
        self._set_page(self.PAGE_HOME, animate=False)
        self._update_progress()

    def _build_shell(self):
        shell = QWidget()
        shell.setObjectName("Shell")
        outer = QHBoxLayout(shell)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self.setCentralWidget(shell)

        self.sidebar = QFrame()
        self.sidebar.setObjectName("Sidebar")
        self.sidebar.setFixedWidth(235)
        side = QVBoxLayout(self.sidebar)
        side.setContentsMargins(16, 22, 16, 18)
        side.setSpacing(7)
        brand = QLabel("⚒  FOUNDRY\n     WORKBENCH")
        brand.setObjectName("Brand")
        side.addWidget(brand)
        side.addSpacing(15)
        self.nav_buttons = []
        for index, (icon, label) in enumerate([
            ("⌂", "Start here"), ("1", "Choose heat history"), ("2", "Confirm the sand"),
            ("3", "Set conditions & run"), ("✓", "See results"), ("◉", "Vent capacity"),
            ("⬡", "Geometry & STEP"),
        ]):
            button = QPushButton(f"{icon}   {label}")
            button.setObjectName("NavButton")
            button.setCheckable(True)
            button.clicked.connect(lambda _checked=False, i=index: self._set_page(i))
            side.addWidget(button)
            self.nav_buttons.append(button)
        side.addStretch(1)
        self.sidebar_hint = QLabel("Follow the numbered steps. The next action unlocks when your current step is ready.")
        self.sidebar_hint.setObjectName("SidebarHint")
        self.sidebar_hint.setWordWrap(True)
        side.addWidget(self.sidebar_hint)
        outer.addWidget(self.sidebar)

        content_shell = QWidget()
        content = QVBoxLayout(content_shell)
        content.setContentsMargins(0, 0, 0, 0)
        content.setSpacing(0)
        self.topbar = QFrame()
        self.topbar.setObjectName("Topbar")
        top = QHBoxLayout(self.topbar)
        top.setContentsMargins(26, 14, 28, 14)
        self.breadcrumb = QLabel("START  /  OVERVIEW")
        self.breadcrumb.setObjectName("Breadcrumb")
        top.addWidget(self.breadcrumb)
        top.addStretch(1)
        self.progress_label = QLabel("0 of 3 steps")
        self.progress_label.setObjectName("ProgressLabel")
        top.addWidget(self.progress_label)
        self.path_progress = QProgressBar()
        self.path_progress.setRange(0, 3)
        self.path_progress.setFixedWidth(170)
        self.path_progress.setTextVisible(False)
        top.addWidget(self.path_progress)
        content.addWidget(self.topbar)
        self.stack = QStackedWidget()
        content.addWidget(self.stack, 1)
        self.toast = QLabel("")
        self.toast.setObjectName("Toast")
        self.toast.setVisible(False)
        self.toast_timer = QTimer(self)
        self.toast_timer.setSingleShot(True)
        self.toast_timer.timeout.connect(lambda: self.toast.setVisible(False))
        content.addWidget(self.toast)
        outer.addWidget(content_shell, 1)
        self.statusBar().showMessage("Ready · Your entries are checked as you go")

    def _build_pages(self):
        self.pages = [self._home_page(), self._cast_page(), self._sand_page(), self._moisture_page(), self._results_page(), self._vent_page(), self._geometry_page()]
        for page in self.pages:
            self.stack.addWidget(page)

    def _page_nav(self, layout, previous, next_text, next_page):
        row = QHBoxLayout()
        row.addStretch(1)
        if previous is not None:
            back = GlowButton("← Back", parent=self)
            back.clicked.connect(lambda _=False, page=previous: self._set_page(page))
            row.addWidget(back)
        if next_text:
            forward = GlowButton(next_text, primary=True, parent=self)
            forward.clicked.connect(lambda _=False, page=next_page: self._set_page(page))
            row.addWidget(forward)
        layout.addLayout(row)
        return forward if next_text else None

    def _home_page(self):
        page = FlowPage("Let’s set up your foundry check", "Follow three steps. The app carries each choice forward, so you only enter what’s needed for the next action.")
        hero, box = page.card()
        hero.setObjectName("Hero")
        kicker = QLabel("YOUR FIRST FOUNDRY REVIEW")
        kicker.setObjectName("Kicker")
        box.addWidget(kicker)
        title = QLabel("Start with the heat history. Finish with a clear result.")
        title.setObjectName("HeroTitle")
        title.setWordWrap(True)
        box.addWidget(title)
        intro = QLabel("Bring in the mould temperature, confirm the sand, then run the check. You can review the details after it finishes.")
        intro.setObjectName("HeroIntro")
        intro.setWordWrap(True)
        box.addWidget(intro)
        self.home_steps = []
        step_row = QHBoxLayout()
        for number, title_text, detail in [
            ("01", "Choose the heat history", "Bring in the mould temperature from Cast"),
            ("02", "Confirm the sand", "The app loads the Cast reference for you"),
            ("03", "Set conditions and run", "Then inspect the result"),
        ]:
            step = Card()
            step.setObjectName("StepCard")
            body = QVBoxLayout(step)
            badge = QLabel(number)
            badge.setObjectName("StepNumber")
            body.addWidget(badge)
            name = QLabel(title_text)
            name.setObjectName("StepTitle")
            body.addWidget(name)
            detail_label = QLabel(detail)
            detail_label.setObjectName("Hint")
            detail_label.setWordWrap(True)
            body.addWidget(detail_label)
            self.home_steps.append((badge, name, number))
            step_row.addWidget(step)
        box.addLayout(step_row)
        actions = QHBoxLayout()
        self.home_primary_button = GlowButton("Start with the heat history  →", primary=True)
        self.home_primary_button.setMinimumWidth(270)
        self.home_primary_button.clicked.connect(lambda: self._set_page(self.PAGE_CAST))
        actions.addWidget(self.home_primary_button)
        vent = GlowButton("Check vent capacity")
        vent.setMinimumWidth(190)
        vent.clicked.connect(lambda: self._set_page(self.PAGE_VENT))
        actions.addWidget(vent)
        geometry = GlowButton("Inspect a STEP model…")
        geometry.clicked.connect(lambda: self._set_page(self.PAGE_GEOMETRY))
        actions.addWidget(geometry)
        actions.addStretch(1)
        box.addLayout(actions)

        note, note_layout = page.card()
        note_layout.addWidget(self._section("What the app does for you"))
        note_text = QLabel("It loads the sand reference from Inspire Cast automatically. You bring in the mould temperature history, confirm which history belongs to the mould, add the conditions you know, and run the check. Moisture results are research estimates, not production decisions.")
        note_text.setObjectName("Body")
        note_text.setWordWrap(True)
        note_layout.addWidget(note_text)
        return self._scrollable(page)

    def _vent_page(self):
        page = FlowPage("Check vent capacity", "Enter the mould, pouring and vent details you already know. The screen responds right away and explains any missing or inconsistent entry.")
        card, box = page.card()
        form = QGridLayout()
        self.vent_fields = {}
        definitions = [
            ("L", "Mould length", 500, "mm"), ("W", "Mould width", 400, "mm"), ("Hb", "Mould height", 300, "mm"),
            ("V_l", "Cavity volume", 2, "L"), ("h_cav", "Cavity height", 80, "mm"), ("H_s", "Basin top above cavity bottom", 180, "mm"),
            ("rho_sand", "Sand bulk density", 1600, "kg/m³"), ("rho_m", "Liquid metal density", 7000, "kg/m³"), ("T_pour", "Pour temperature", 1400, "°C"),
            ("T_amb", "Outside temperature", 25, "°C"), ("t_fill", "Fill time", 8, "s"), ("m_binder", "Binder mass", 2, "kg"),
            ("comb_pct", "Combustible binder", 50, "0–100%"), ("moist_pct", "Sand moisture (dry-sand basis)", 3, "0–15% · typical production 2.5–4%"), ("alpha", "Sand diffusivity", 5e-7, "m²/s"),
            ("M_comb_g", "Binder gas molar mass", 28, "0.1–500 g/mol"), ("theta", "Gas temperature fraction", .3, "0–1 · values outside this range are invalid"),
            ("P_afs", "Sand permeability", 0, "AFS · 0 skips sand venting"),
            ("psi", "Cavity area exposed to sand", .5, "fraction · 0–1"),
            ("L_perm_mm", "Sand vent path", 0, "mm · 0 estimates from box geometry"),
            ("A_cav_cm2", "Cavity area against sand", 0, "cm² · 0 uses cube-equivalent estimate"),
            ("K", "Vent entrance/exit loss K", 1.5, "estimate · replace if known"),
            ("loss_pa", "Gating pressure loss", 0, "Pa · 0 is optimistic if unknown"),
        ]
        vent_bounds = {
            "L": (0.1, 10000), "W": (0.1, 10000), "Hb": (0.1, 10000),
            "V_l": (0.001, 1_000_000), "h_cav": (0.1, 10000), "H_s": (0.1, 20000),
            "rho_sand": (500, 3000), "rho_m": (500, 30000), "T_pour": (0, 2726.85),
            "T_amb": (-100, 100), "t_fill": (0.001, 86400), "m_binder": (0, 1_000_000),
            "comb_pct": (0, 100), "moist_pct": (0, 15), "alpha": (1e-12, 1e-3),
            "M_comb_g": (0.1, 500), "theta": (0, 1), "P_afs": (0, 500),
            "psi": (0, 1), "L_perm_mm": (0, 100000),
            "A_cav_cm2": (0, 10000000), "K": (0, 100), "loss_pa": (0, 1000000),
        }
        for index, (key, name, default, unit) in enumerate(definitions):
            spin = QDoubleSpinBox()
            spin.setRange(*vent_bounds[key])
            spin.setDecimals(12 if key == "alpha" else 6 if abs(float(default)) < .01 else 2)
            spin.setValue(float(default))
            spin.setKeyboardTracking(False)
            self.vent_fields[key] = spin
            spin.valueChanged.connect(
                lambda _value, geometry_key=key: self._invalidate_vent_model_inputs(
                    geometry_key=geometry_key
                )
            )
            form.addWidget(Field(name, spin, unit), index // 3, index % 3)
        box.addLayout(form)
        box.addWidget(self._section("Regional flow paths (research estimate)"))
        regional_row = QHBoxLayout()
        regional_row.addWidget(QLabel("Grid cells per mould axis"))
        self.regional_grid_cells = QSpinBox()
        self.regional_grid_cells.setRange(4, 24)
        self.regional_grid_cells.setValue(12)
        self.regional_grid_cells.setToolTip("A coarser grid runs faster; refine it to check whether the pressure map changes.")
        regional_row.addWidget(self.regional_grid_cells)
        regional_row.addStretch(1)
        box.addLayout(regional_row)
        regional_help = QLabel(
            "After calculating vent capacity, load regional gas-source locations/rates and vent outlet locations. "
            "Source columns: region_id,x_m,y_m,z_m,gas_flow_m3_s. Outlet columns: "
            "vent_id,face,x_m,y_m,z_m,diameter_m,length_m (optional loss_coefficient). "
            "The model solves a 3D steady Darcy pressure field; it does not infer geometry from Cast."
        )
        regional_help.setObjectName("Hint")
        regional_help.setWordWrap(True)
        box.addWidget(regional_help)
        self.regional_flow_button = GlowButton("Map regional flow to vents…")
        self.regional_flow_button.clicked.connect(self._analyze_regional_vents)
        box.addWidget(self.regional_flow_button, alignment=Qt.AlignmentFlag.AlignLeft)
        geometry_import_row = QHBoxLayout()
        geometry_import = GlowButton("Import dimensions from STEP…")
        geometry_import.setToolTip("Read a STEP model, then choose which measurements to apply here.")
        geometry_import.clicked.connect(lambda: self._set_page(self.PAGE_GEOMETRY))
        geometry_import_row.addWidget(geometry_import)
        geometry_import_row.addWidget(QLabel("STEP values are applied only after you choose the model part and confirm the fields."), 1)
        box.addLayout(geometry_import_row)
        box.addWidget(self._section("Vent openings"))
        self.vents_table = QTableWidget(1, 3)
        self.vents_table.setHorizontalHeaderLabels(["Number", "Diameter (mm)", "Height above cavity (mm)"])
        self.vents_table.setItem(0, 0, QTableWidgetItem("4"))
        self.vents_table.setItem(0, 1, QTableWidgetItem("4"))
        self.vents_table.setItem(0, 2, QTableWidgetItem("150"))
        self.vents_table.itemChanged.connect(self._invalidate_vent_model_inputs)
        self.vents_table.horizontalHeader().setStretchLastSection(True)
        self.vents_table.setMaximumHeight(150)
        box.addWidget(self.vents_table)
        vent_actions = QHBoxLayout()
        add_vent = GlowButton("＋ Add opening group")
        add_vent.clicked.connect(lambda: self.vents_table.insertRow(self.vents_table.rowCount()))
        remove_vent = GlowButton("Remove selected")
        remove_vent.clicked.connect(lambda: self.vents_table.removeRow(self.vents_table.currentRow()) if self.vents_table.currentRow() >= 0 else None)
        vent_actions.addWidget(add_vent)
        vent_actions.addWidget(remove_vent)
        vent_actions.addStretch(1)
        box.addLayout(vent_actions)
        result_card, result_layout = page.card()
        result_layout.addWidget(self._section("Your vent check"))
        calculate = GlowButton("Calculate vent capacity", primary=True)
        self.vent_calculate_button = calculate
        calculate.clicked.connect(self._calculate_vent)
        result_layout.addWidget(calculate, alignment=Qt.AlignmentFlag.AlignLeft)
        self.vent_result_label = QLabel("Your result will appear here when you select Calculate.")
        self.vent_result_label.setObjectName("Body")
        self.vent_result_label.setWordWrap(True)
        result_layout.addWidget(self.vent_result_label)
        page.status("Example starting values are shown. Replace them with your process data before using the estimate.", "warn")
        self._page_nav(page.root, self.PAGE_HOME, None, None)
        return self._scrollable(page)

    def _geometry_page(self):
        page = FlowPage(
            "Inspect a mould or ladle STEP file",
            "Choose a STEP model to read its overall size, solid list, surface area and volume. FreeCAD performs the geometry import.",
        )
        card, box = page.card()
        self.step_import_button = GlowButton("Choose a STEP file…", primary=True)
        self.step_import_button.clicked.connect(self._import_step_file)
        box.addWidget(self.step_import_button, alignment=Qt.AlignmentFlag.AlignLeft)
        self.step_file_label = QLabel("No STEP file selected")
        self.step_file_label.setObjectName("Body")
        box.addWidget(self.step_file_label)
        self.step_status_label = QLabel("")
        self.step_status_label.setObjectName("Status")
        self.step_status_label.setWordWrap(True)
        box.addWidget(self.step_status_label)
        self.step_status_label.setText("FreeCAD is checked when you import. If it is not installed, the app will tell you here.")
        self.step_overall_label = QLabel("Overall model measurements will appear here.")
        self.step_overall_label.setObjectName("Body")
        self.step_overall_label.setWordWrap(True)
        box.addWidget(self.step_overall_label)

        apply_card, apply_box = page.card()
        apply_box.addWidget(self._section("Send measurements to the vent calculator"))
        apply_box.addWidget(QLabel(
            "Importing only reads the file. Choose which dimensions to use, then apply them. "
            "The overall envelope fills the mould-size fields; a selected casting/cavity solid "
            "fills cavity volume, height and surface-area fields."
        ))
        solid_row = QHBoxLayout()
        solid_row.addWidget(QLabel("Cavity/casting solid"))
        self.step_solid_selector = QComboBox()
        self.step_solid_selector.setMinimumWidth(220)
        self.step_solid_selector.setEnabled(False)
        solid_row.addWidget(self.step_solid_selector)
        solid_row.addStretch(1)
        apply_box.addLayout(solid_row)
        apply_actions = QHBoxLayout()
        self.step_apply_envelope_button = GlowButton("Use overall size for mould")
        self.step_apply_envelope_button.setEnabled(False)
        self.step_apply_envelope_button.clicked.connect(self._apply_step_envelope_to_vent)
        self.step_apply_cavity_button = GlowButton("Use selected solid for cavity")
        self.step_apply_cavity_button.setEnabled(False)
        self.step_apply_cavity_button.clicked.connect(self._apply_step_solid_to_vent)
        apply_actions.addWidget(self.step_apply_envelope_button)
        apply_actions.addWidget(self.step_apply_cavity_button)
        apply_box.addLayout(apply_actions)
        self.step_apply_note = QLabel(
            "Check the model units and orientation. The solid's full area is used as the cavity-to-sand area estimate."
        )
        self.step_apply_note.setObjectName("Hint")
        self.step_apply_note.setWordWrap(True)
        apply_box.addWidget(self.step_apply_note)
        box.addWidget(apply_card)

        solids_card, solids_box = page.card()
        solids_box.addWidget(self._section("Separate solids found"))
        self.step_solids_table = QTableWidget(0, 6)
        self.step_solids_table.setHorizontalHeaderLabels(
            ["Solid", "X (mm)", "Y (mm)", "Z (mm)", "Volume (cm³)", "Area (cm²)"]
        )
        self.step_solids_table.horizontalHeader().setStretchLastSection(True)
        self.step_solids_table.setMaximumHeight(220)
        solids_box.addWidget(self.step_solids_table)
        box.addWidget(solids_card)

        cylinders_card, cylinders_box = page.card()
        cylinders_box.addWidget(self._section("Vertical cylinder candidates"))
        self.step_cylinders_table = QTableWidget(0, 4)
        self.step_cylinders_table.setHorizontalHeaderLabels(
            ["Solid", "Diameter (mm)", "Height (mm)", "Count"]
        )
        self.step_cylinders_table.horizontalHeader().setStretchLastSection(True)
        self.step_cylinders_table.setMaximumHeight(180)
        cylinders_box.addWidget(self.step_cylinders_table)
        box.addWidget(cylinders_card)
        page.status(
            "The importer reports measurements and candidates. It does not decide which solid is the mould, cavity or ladle; check the source model before using dimensions.",
            "warn",
        )
        return self._scrollable(page)

    def _import_step_file(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Choose a mould or ladle STEP model", "",
            "STEP models (*.step *.stp);;All files (*.*)",
        )
        if not path:
            return
        self.step_geometry_result = None
        self.step_solid_selector.clear()
        self.step_solid_selector.setEnabled(False)
        self.step_apply_envelope_button.setEnabled(False)
        self.step_apply_cavity_button.setEnabled(False)
        self.step_file_label.setText(path)
        self.step_import_button.setEnabled(False)
        self.step_status_label.setText("Reading the STEP model with FreeCAD…")
        self.step_overall_label.setText("Waiting for geometry measurements…")
        self.step_solids_table.setRowCount(0)
        self.step_cylinders_table.setRowCount(0)
        worker = Worker(lambda: inspect_step(path), self)
        self.step_geometry_worker = worker
        worker.succeeded.connect(self._step_import_succeeded)
        worker.failed.connect(self._step_import_failed)
        worker.finished.connect(lambda: self.step_import_button.setEnabled(True))
        worker.start()

    def _step_import_succeeded(self, result):
        self.step_geometry_result = result
        overall = result["overall"]
        self.step_status_label.setText(
            f"Read with FreeCAD {result['freecad_version']} · {result['solid_count']} solid(s) found."
        )
        self.step_overall_label.setText(
            f"Overall bounds: X {overall['x']:.3f} mm × Y {overall['y']:.3f} mm × Z {overall['z']:.3f} mm\n"
            f"Total volume: {result['volume_mm3'] / 1000.0:.3f} cm³ · "
            f"Total surface area: {result['area_mm2'] / 100.0:.3f} cm²"
        )
        solids = result.get("components", [])
        self.step_solid_selector.clear()
        for index, solid in enumerate(solids):
            self.step_solid_selector.addItem(
                f"{solid['name']} · {solid['volume_mm3'] / 1_000_000:.3f} L",
                index,
            )
        has_solids = bool(solids)
        self.step_solid_selector.setEnabled(has_solids)
        self.step_apply_envelope_button.setEnabled(True)
        self.step_apply_cavity_button.setEnabled(has_solids)
        self.step_solids_table.setRowCount(len(solids))
        for row, solid in enumerate(solids):
            bounds = solid["bounds"]
            values = (solid["name"], bounds["x"], bounds["y"], bounds["z"],
                      solid["volume_mm3"] / 1000.0, solid["area_mm2"] / 100.0)
            for column, value in enumerate(values):
                self.step_solids_table.setItem(row, column, QTableWidgetItem(
                    str(value) if column == 0 else f"{value:.3f}"
                ))
        candidates = []
        for cylinders in result.get("vertical_cylinders", []):
            candidates.append((cylinders, cylinders.get("centers", [])))
        self.step_cylinders_table.setRowCount(len(candidates))
        for row, (candidate, centers) in enumerate(candidates):
            solids_for_candidate = sorted({int(center["solid"]) for center in centers})
            values = (", ".join(map(str, solids_for_candidate)) or "—",
                      candidate["diameter_mm"], candidate["height_mm"], candidate["count"])
            for column, value in enumerate(values):
                self.step_cylinders_table.setItem(row, column, QTableWidgetItem(
                    str(value) if column in (0, 3) else f"{value:.3f}"
                ))
        self.show_toast("STEP measurements are ready")

    def _apply_step_envelope_to_vent(self):
        if not self.step_geometry_result:
            return
        bounds = self.step_geometry_result["overall"]
        self._applying_step_geometry = True
        try:
            for key, axis in (("L", "x"), ("W", "y"), ("Hb", "z")):
                self.vent_fields[key].setValue(float(bounds[axis]))
        finally:
            self._applying_step_geometry = False
        self._record_step_geometry_source("overall mould envelope")
        self._invalidate_vent_model_inputs(preserve_geometry_source=True)
        self.show_toast("Mould dimensions copied to vent calculator")

    def _apply_step_solid_to_vent(self):
        if not self.step_geometry_result:
            return
        index = self.step_solid_selector.currentData()
        solids = self.step_geometry_result.get("components", [])
        if index is None or not 0 <= int(index) < len(solids):
            return
        solid = solids[int(index)]
        bounds = solid["bounds"]
        self._applying_step_geometry = True
        try:
            # FreeCAD STEP shape measurements are in mm, mm^3 and mm^2.
            self.vent_fields["V_l"].setValue(float(solid["volume_mm3"]) / 1_000_000.0)
            self.vent_fields["h_cav"].setValue(float(bounds["z"]))
            self.vent_fields["A_cav_cm2"].setValue(float(solid["area_mm2"]) / 100.0)
        finally:
            self._applying_step_geometry = False
        self._record_step_geometry_source(f"{solid['name']} cavity estimate")
        self._invalidate_vent_model_inputs(preserve_geometry_source=True)
        self.show_toast("Cavity inputs copied to vent calculator")

    def _record_step_geometry_source(self, description):
        existing = self.vent_geometry_source
        sources = [] if not existing.startswith("STEP import:") else [
            item.strip() for item in existing.removeprefix("STEP import:").split(";") if item.strip()
        ]
        if description not in sources:
            sources.append(description)
        self.vent_geometry_source = "STEP import: " + "; ".join(sources)

    def _step_import_failed(self, message):
        self.step_geometry_result = None
        self.step_solid_selector.clear()
        self.step_solid_selector.setEnabled(False)
        self.step_apply_envelope_button.setEnabled(False)
        self.step_apply_cavity_button.setEnabled(False)
        self.step_solids_table.setRowCount(0)
        self.step_cylinders_table.setRowCount(0)
        self.step_status_label.setText(f"Could not read this STEP file: {message}")
        self.step_overall_label.setText("No geometry measurements were produced.")
        self.show_toast("STEP import failed · check FreeCAD and the file", "error")

    def _cast_page(self):
        page = FlowPage("1 · Choose the heat history", "Pick a temperature history from your Cast run. Then choose the trace measured on the mould side.")
        card, box = page.card()
        actions = QHBoxLayout()
        import_button = GlowButton("Choose temperature file…", primary=True)
        import_button.clicked.connect(self._import_cast_files)
        actions.addWidget(import_button)
        self.sensor_location_button = GlowButton("Add Cast sensor location file…")
        self.sensor_location_button.setEnabled(False)
        self.sensor_location_button.setToolTip("Join exported sensor XYZ locations to the imported temperature history by matching IDs.")
        self.sensor_location_button.clicked.connect(self._join_cast_sensor_locations)
        actions.addWidget(self.sensor_location_button)
        actions.addStretch(1)
        box.addLayout(actions)
        self.cast_drop_zone = CastDropZone()
        self.cast_drop_zone.files_dropped.connect(self._load_cast_paths)
        box.addWidget(self.cast_drop_zone)
        self.cast_file_label = QLabel("No temperature file loaded yet")
        self.cast_file_label.setObjectName("Body")
        box.addWidget(self.cast_file_label)
        select_row = QHBoxLayout()
        select_row.addWidget(QLabel("Which trace is the mould?"))
        self.series_combo = QComboBox()
        self.series_combo.currentTextChanged.connect(self._select_cast_history)
        select_row.addWidget(self.series_combo, 1)
        box.addLayout(select_row)
        self.cast_summary = QLabel("Import a history to see its time span, temperature range and coverage.")
        self.cast_summary.setObjectName("Status")
        self.cast_summary.setWordWrap(True)
        box.addWidget(self.cast_summary)
        self.cast_preview = QTableWidget(0, 3)
        self.cast_preview.setHorizontalHeaderLabels(["Time (s)", "Temperature (°C)", "Source"])
        self.cast_preview.horizontalHeader().setStretchLastSection(True)
        self.cast_preview.setMaximumHeight(280)
        box.addWidget(self.cast_preview)
        hint, hint_layout = page.card()
        hint_layout.addWidget(self._section("Choose the mould-side trace"))
        hint_text = QLabel("Select the trace taken from the sand/mould side of the cavity. A metal-side trace describes the casting and is not the same input.")
        hint_text.setObjectName("Body")
        hint_text.setWordWrap(True)
        hint_layout.addWidget(hint_text)
        sensor_hint = QLabel("In Cast, export the Sensor locations from Run Analysis → Advanced → Sensors as CSV/TXT. Import the temperature history first, then add that location file here. Matching sensor IDs attach XYZ coordinates; this is a sparse point set, not the full surface mesh needed for Level One.")
        sensor_hint.setObjectName("Hint")
        sensor_hint.setWordWrap(True)
        hint_layout.addWidget(sensor_hint)
        page.status()
        self.cast_next_button = self._page_nav(page.root, self.PAGE_HOME, "Next · Check sand →", self.PAGE_SAND)
        self.cast_next_button.setEnabled(False)
        self.cast_next_button.setToolTip("Import a valid mould temperature history to continue.")
        return self._scrollable(page)

    def _sand_page(self):
        page = FlowPage("2 · Confirm the sand", "We found the sand references in Inspire Cast. Choose the one closest to the mould you are studying.")
        card, box = page.card()
        row = QHBoxLayout()
        row.addWidget(QLabel("Cast sand reference"))
        self.sand_combo = QComboBox()
        self.sand_combo.currentTextChanged.connect(self._select_sand)
        row.addWidget(self.sand_combo)
        reload_button = GlowButton("Refresh Cast library")
        reload_button.clicked.connect(self._load_sand_records)
        row.addWidget(reload_button)
        row.addStretch(1)
        box.addLayout(row)
        self.sand_source_label = QLabel("Checking Inspire Cast…")
        self.sand_source_label.setObjectName("Status")
        self.sand_source_label.setWordWrap(True)
        box.addWidget(self.sand_source_label)
        self.sand_tiles = QGridLayout()
        self.sand_value_labels = {}
        for i, (key, title, unit) in enumerate([
            ("density", "Dry bulk density", "kg/m³"),
            ("cp", "Specific heat", "J/(kg·K)"),
            ("k", "Thermal conductivity", "W/(m·K)"),
            ("range", "Cp / conductivity table", "°C"),
        ]):
            tile = Card()
            tile_layout = QVBoxLayout(tile)
            title_label = QLabel(title)
            title_label.setObjectName("Hint")
            value_label = QLabel("—")
            value_label.setObjectName("Metric")
            unit_label = QLabel(unit)
            unit_label.setObjectName("Hint")
            tile_layout.addWidget(title_label)
            tile_layout.addWidget(value_label)
            tile_layout.addWidget(unit_label)
            self.sand_value_labels[key] = value_label
            self.sand_tiles.addWidget(tile, i // 2, i % 2)
        box.addLayout(self.sand_tiles)
        warning_card, warning_layout = page.card()
        warning_layout.addWidget(self._section("Reference, not recipe"))
        warning = QLabel("Cast’s material entry is a starting reference. It does not know the batch moisture, compaction, binder dosage or permeability in your mould. Keep the database source visible and replace values with measured data when you have them.")
        warning.setObjectName("Body")
        warning.setWordWrap(True)
        warning_layout.addWidget(warning)
        page.status()
        self.sand_next_button = self._page_nav(page.root, self.PAGE_CAST, "Next · Set up the model →", self.PAGE_MOISTURE)
        self.sand_next_button.setToolTip("Complete the Cast temperature step first.")
        return self._scrollable(page)

    def _moisture_page(self):
        page = FlowPage("3 · Add conditions and run", "Your heat history and sand reference are ready. Enter the conditions you know, then start the check.")
        tabs = QTabWidget()
        one_d = QWidget()
        one_layout = QVBoxLayout(one_d)
        card = Card()
        box = QVBoxLayout(card)
        box.setContentsMargins(20, 18, 20, 18)
        box.addWidget(self._section("Sand column and water"))
        form = QGridLayout()
        form.setVerticalSpacing(10)
        self.moisture_fields = {}
        defs = [
            ("thickness", "Sand layer thickness", .10, "m"), ("cells", "Calculation detail", 30, "cells"),
            ("porosity", "Pore space in the sand", .38, "fraction"), ("permeability", "How easily gas passes through sand", 1.5e-11, "m²"),
            ("water", "Free water in the sand", .03, "kg per kg dry sand"), ("initial_temp", "Starting sand temperature", 25, "°C"),
            ("ambient_temp", "Outside temperature", 25, "°C"), ("humidity", "How damp is the outside air?", .5, "%"),
            ("contact_h", "Heat transfer at the metal/sand face", 500, "W/(m²·K)"), ("outside_h", "Heat loss to outside air", 10, "W/(m²·K)"),
        ]
        for i, (key, title, value, unit) in enumerate(defs):
            spin = QSpinBox() if key == "cells" else QDoubleSpinBox()
            if key == "cells":
                spin.setRange(3, 500)
                spin.setValue(int(value))
            else:
                spin.setRange(0, 1e9)
                spin.setDecimals(7 if value < 1e-3 else 4)
                spin.setValue(value)
                spin.setKeyboardTracking(False)
            self.moisture_fields[key] = spin
            control = spin
            if key == "humidity":
                control = QWidget()
                humidity_layout = QHBoxLayout(control)
                humidity_layout.setContentsMargins(0, 0, 0, 0)
                humidity_slider = QSlider(Qt.Orientation.Horizontal)
                humidity_slider.setRange(0, 100)
                humidity_slider.setValue(round(value * 100))
                humidity_slider.setToolTip("Set the outside-air humidity from your measured or chosen conditions.")
                humidity_value = QLabel(f"{round(value * 100)}%")
                humidity_value.setMinimumWidth(42)
                humidity_slider.valueChanged.connect(lambda percent, target=spin, label=humidity_value: (target.setValue(percent / 100), label.setText(f"{percent}%")))
                humidity_layout.addWidget(humidity_slider, 1)
                humidity_layout.addWidget(humidity_value)
                self.humidity_slider = humidity_slider
            row = i // 2
            form.addWidget(Field(title, control, unit), row, i % 2)
            # Keep the label, control and unit/help line apart at Windows
            # display scales where the parent grid can otherwise compress
            # the child Field below its intended height.
            form.setRowMinimumHeight(row, 84)
        box.addLayout(form)
        self.material_echo = QLabel("Sand properties will be filled from Inspire Cast when available.")
        self.material_echo.setObjectName("Status")
        self.material_echo.setWordWrap(True)
        box.addWidget(self.material_echo)
        one_layout.addWidget(card)
        self.moisture_run_button = GlowButton("Run 1D moisture check", primary=True)
        self.moisture_run_button.clicked.connect(lambda: self._run_moisture(1))
        one_layout.addWidget(self.moisture_run_button, alignment=Qt.AlignmentFlag.AlignLeft)
        self.moisture_1d_status = QLabel("Ready when a Cast temperature history is selected.")
        self.moisture_1d_status.setObjectName("Status")
        self.moisture_1d_status.setWordWrap(True)
        one_layout.addWidget(self.moisture_1d_status)
        one_layout.addStretch(1)
        tabs.addTab(self._scrollable(one_d), "Quick check")

        three_d = QWidget()
        three_layout = QVBoxLayout(three_d)
        three_card = Card()
        three_box = QVBoxLayout(three_card)
        three_box.setContentsMargins(20, 18, 20, 18)
        three_box.addWidget(self._section("Experimental 3D block"))
        tform = QGridLayout()
        self.grid_fields = {}
        for i, (key, title, val, unit) in enumerate([
            ("lx", "Block length X", .1, "m"), ("ly", "Block width Y", .1, "m"), ("lz", "Block depth Z", .1, "m"),
        ]):
            spin = QDoubleSpinBox()
            spin.setRange(.001, 10)
            spin.setDecimals(4)
            spin.setValue(val)
            self.grid_fields[key] = spin
            tform.addWidget(Field(title, spin, unit), 0, i)
        self.grid_slider = QSlider(Qt.Orientation.Horizontal)
        self.grid_slider.setRange(2, 16)
        self.grid_slider.setValue(6)
        self.grid_slider.valueChanged.connect(lambda value: self.grid_detail.setText(f"{value} × {value} × {value} cells · drag to adjust detail"))
        self.grid_detail = QLabel("6 × 6 × 6 cells · drag to adjust detail")
        self.grid_detail.setObjectName("Hint")
        tform.addWidget(Field("Grid detail", self.grid_slider, "Coarser runs are faster; finer runs use more memory."), 1, 0, 1, 2)
        tform.addWidget(self.grid_detail, 1, 2)
        self.grid_max_step = QDoubleSpinBox()
        self.grid_max_step.setRange(.001, 60.0)
        self.grid_max_step.setDecimals(3)
        self.grid_max_step.setValue(.1)
        tform.addWidget(Field("Maximum timestep", self.grid_max_step,
                              "Seconds. Larger steps run faster but can miss rapid changes."), 2, 0, 1, 2)
        self.grid_cavity_toggle = QCheckBox("Use an enclosed box cavity")
        self.grid_cavity_toggle.toggled.connect(self._toggle_cavity_fields)
        tform.addWidget(self.grid_cavity_toggle, 3, 0, 1, 3)
        self.cavity_fields = {}
        for i, (key, title, val) in enumerate([
            ("x0", "Cavity X start", .03), ("x1", "Cavity X end", .07),
            ("y0", "Cavity Y start", .03), ("y1", "Cavity Y end", .07),
            ("z0", "Cavity Z start", .03), ("z1", "Cavity Z end", .07),
        ]):
            spin = QDoubleSpinBox()
            spin.setRange(0, 10)
            spin.setDecimals(4)
            spin.setValue(val)
            spin.setEnabled(False)
            self.cavity_fields[key] = spin
            tform.addWidget(Field(title, spin, "m"), 4 + i // 3, i % 3)
        three_box.addLayout(tform)
        note = QLabel("The 3D model uses a Cartesian grid. Geometry and moisture transport remain experimental; curved surfaces are stair-stepped and the model is not a Cast mesh solver.")
        note.setObjectName("Hint")
        note.setWordWrap(True)
        three_box.addWidget(note)
        self.gas_coupling_toggle = QCheckBox("Include transient cavity and vent gas-pressure feedback")
        self.gas_coupling_toggle.toggled.connect(self._toggle_gas_coupling_fields)
        three_box.addWidget(self.gas_coupling_toggle)
        gas_form = QGridLayout()
        self.gas_coupling_fields = {}
        for i, (key, title, unit, tooltip) in enumerate((
            ("sand_cavity_conductance", "Sand-to-cavity flow conductance", "m³/(Pa·s)",
             "Enter a measured flow conductance or calculate K·A/(mu·L) for the represented sand path."),
            ("vent_conductance", "Cavity-to-vent conductance", "m³/(Pa·s)",
             "Enter a measured vent flow conductance. The linear conductance is a low-speed approximation."),
        )):
            spin = QDoubleSpinBox()
            spin.setRange(0.0, 1e6)
            spin.setDecimals(12)
            spin.setValue(0.0)
            spin.setKeyboardTracking(False)
            spin.setToolTip(tooltip)
            spin.setEnabled(False)
            self.gas_coupling_fields[key] = spin
            gas_form.addWidget(Field(title, spin, unit), 0, i)
        cavity_temp = QDoubleSpinBox()
        cavity_temp.setRange(0.0, 2000.0)
        cavity_temp.setDecimals(1)
        cavity_temp.setValue(25.0)
        cavity_temp.setToolTip("Constant cavity-gas temperature for the reduced gas network. Use a measured estimate; this is not the metal temperature.")
        cavity_temp.setEnabled(False)
        self.gas_coupling_fields["cavity_gas_temperature_c"] = cavity_temp
        gas_form.addWidget(Field("Cavity gas temperature", cavity_temp, "°C · constant assumed/measured"), 1, 0)
        iterations = QSpinBox()
        iterations.setRange(1, 40)
        iterations.setValue(12)
        iterations.setEnabled(False)
        self.gas_coupling_fields["outer_iterations"] = iterations
        gas_form.addWidget(Field("Pressure-coupling iterations", iterations, "Stops if the pressure loop does not converge."), 1, 1)
        three_box.addLayout(gas_form)
        gas_note = QLabel("This option iterates steam exchange against a two-node, dry-air/steam cavity-and-vent network. It uses an aggregate sand node; binder species and spatial dry-air pressure are not yet included. Conductances must be measured or derived for your mould/vent.")
        gas_note.setObjectName("Hint")
        gas_note.setWordWrap(True)
        three_box.addWidget(gas_note)
        self.binder_gas_toggle = QCheckBox("Include measured/fitted binder-gas release")
        self.binder_gas_toggle.setEnabled(False)
        self.binder_gas_toggle.toggled.connect(self._toggle_binder_fields)
        three_box.addWidget(self.binder_gas_toggle)
        binder_note = QLabel("Optional single apparent gas product. Enter kinetics fitted to your binder recipe. Total binder mass is spread uniformly across the modeled sand; local release then follows each cell’s temperature. Reaction heat and binder-induced changes to permeability are not included.")
        binder_note.setObjectName("Hint")
        binder_note.setWordWrap(True)
        three_box.addWidget(binder_note)
        binder_form = QGridLayout()
        self.binder_fields = {}
        for i, (key, title, unit, maximum, decimals) in enumerate((
            ("mass", "Binder mass in modeled sand", "kg · measured", 1_000_000.0, 4),
            ("pre_exponential", "Pre-exponential A", "s⁻¹ · fitted", 1e20, 6),
            ("activation", "Activation energy Ea", "kJ/mol · fitted", 10000.0, 4),
            ("yield", "Gas yield", "kg gas/kg binder · fitted", 1.0, 6),
            ("molar_mass", "Gas-product molar mass", "g/mol · measured/fitted", 500.0, 5),
        )):
            spin = QDoubleSpinBox()
            spin.setRange(0.0, maximum)
            spin.setDecimals(decimals)
            spin.setValue(0.0)
            spin.setKeyboardTracking(False)
            spin.setEnabled(False)
            self.binder_fields[key] = spin
            binder_form.addWidget(Field(title, spin, unit), i // 3, i % 3)
        three_box.addLayout(binder_form)
        self.richards_toggle = QCheckBox("Couple 3D mobile-liquid flow to heat and steam")
        self.richards_toggle.toggled.connect(self._toggle_richards_fields)
        three_box.addWidget(self.richards_toggle)
        richards_note = QLabel("Liquid moves between sand cells during each heat/steam step, then participates in local evaporation and condensation. Enter measured retention and hydraulic conductivity values. Liquid heat advection is not included.")
        richards_note.setObjectName("Hint")
        richards_note.setWordWrap(True)
        three_box.addWidget(richards_note)
        richards_form = QGridLayout()
        self.richards_fields = {}
        richards_defs = (
            ("residual", "Residual water content", "fraction"),
            ("alpha", "Retention alpha", "1/m"),
            ("n", "Retention n", "dimensionless"),
            ("kx", "Saturated Kx", "m/s"),
            ("ky", "Saturated Ky", "m/s"),
            ("kz", "Saturated Kz", "m/s"),
        )
        for i, (key, title, unit) in enumerate(richards_defs):
            spin = QDoubleSpinBox()
            spin.setRange(0.0, 1e9)
            spin.setDecimals(9 if key.startswith("k") else 5)
            spin.setValue(0.0)
            spin.setKeyboardTracking(False)
            spin.setEnabled(False)
            self.richards_fields[key] = spin
            richards_form.addWidget(Field(title, spin, unit + " · enter measured value"), i // 3, i % 3)
        three_box.addLayout(richards_form)
        three_layout.addWidget(three_card)
        self.moisture_3d_button = GlowButton("Run experimental 3D model", primary=True)
        self.moisture_3d_button.clicked.connect(lambda: self._run_moisture(3))
        three_layout.addWidget(self.moisture_3d_button, alignment=Qt.AlignmentFlag.AlignLeft)
        self.moisture_3d_status = QLabel("Requires the selected Cast history and a complete sand-property set.")
        self.moisture_3d_status.setObjectName("Status")
        self.moisture_3d_status.setWordWrap(True)
        three_layout.addWidget(self.moisture_3d_status)
        three_layout.addStretch(1)
        tabs.addTab(self._scrollable(three_d), "Advanced · 3D")
        level_one = QWidget()
        level_layout = QVBoxLayout(level_one)
        equation_card = Card()
        equation_box = QVBoxLayout(equation_card)
        equation_box.setContentsMargins(20, 16, 20, 16)
        equation_box.addWidget(self._section("What Level One calculates"))
        area_caption = QLabel("Cavity surface area from each mesh triangle")
        area_caption.setObjectName("Hint")
        equation_box.addWidget(area_caption)
        equation_box.addWidget(_equation_label(
            r"A_e=\frac{1}{2}\left\|(\mathbf{x}_2-\mathbf{x}_1)\times(\mathbf{x}_3-\mathbf{x}_1)\right\|",
            "Triangle area equals one half the magnitude of the cross product of its two edge vectors.",
        ))
        heat_caption = QLabel("Heat conduction with the water-evaporation energy included")
        heat_caption.setObjectName("Hint")
        equation_box.addWidget(heat_caption)
        equation_box.addWidget(_equation_label(
            r"\frac{\partial}{\partial t}\left[\rho_d\int_{T_0}^{T}c_p(\vartheta)\,d\vartheta+\rho_dw_mL_vf(T)\right]=\frac{\partial}{\partial x}\left(k_{\mathrm{eff}}(T,f)\frac{\partial T}{\partial x}\right)",
            "The change in sensible plus latent heat is balanced by one-dimensional conduction.",
        ))
        steam_caption = QLabel("Gross steam released from one triangle during a time step")
        steam_caption.setObjectName("Hint")
        equation_box.addWidget(steam_caption)
        equation_box.addWidget(_equation_label(
            r"\dot m_{v,e}=\frac{A_e}{\Delta t}\sum_j\rho_dw_m\Delta x\left(f_j^{n+1}-f_j^n\right)",
            "Triangle steam rate equals facet area times the evaporated water per depth cell and time step.",
        ))
        level_layout.addWidget(equation_card)
        mesh_card = Card()
        mesh_box = QVBoxLayout(mesh_card)
        mesh_box.setContentsMargins(20, 18, 20, 18)
        mesh_box.addWidget(self._section("Bring in the mould surface mesh and heat history"))
        self.level1_paths = {}
        for key, title, schema in (
            ("nodes", "Surface mesh nodes", "node_id,x_m,y_m,z_m"),
            ("triangles", "Cavity surface triangles", "element_id,region_id,node1_id,node2_id,node3_id"),
            ("temperature", "Mould-side temperature history", "node_id,time_s,temperature_c"),
        ):
            row = QHBoxLayout()
            choose = GlowButton(f"Choose {title.lower()}…")
            label = QLabel("No file selected")
            label.setObjectName("Hint")
            label.setWordWrap(True)
            choose.clicked.connect(lambda _=False, k=key, l=label: self._choose_level1_file(k, l))
            row.addWidget(choose)
            row.addWidget(label, 1)
            mesh_box.addLayout(row)
            hint = QLabel(f"CSV columns: {schema}")
            hint.setObjectName("Hint")
            mesh_box.addWidget(hint)
            self.level1_paths[key] = {"path": None, "label": label}
        level_layout.addWidget(mesh_card)

        property_card = Card()
        property_box = QVBoxLayout(property_card)
        property_box.setContentsMargins(20, 18, 20, 18)
        property_box.addWidget(self._section("Sand and water assumptions"))
        reference_row = QHBoxLayout()
        reference_button = GlowButton("Use selected Cast sand reference")
        reference_button.clicked.connect(self._load_level1_sand_reference)
        reference_row.addWidget(reference_button)
        reference_note = QLabel("Cast provides reference Cp(T) and k(T) tables. Water content and wet/dry conductivity ratio still need your input.")
        reference_note.setObjectName("Hint")
        reference_note.setWordWrap(True)
        reference_row.addWidget(reference_note, 1)
        property_box.addLayout(reference_row)
        self.level1_fields = {}
        level_form = QGridLayout()
        property_box.addLayout(level_form)
        level_defs = [
            ("density", "Dry bulk density", 1600, "kg/m³", 0.01, 10000, 3),
            ("cp", "Fallback specific heat", 900, "J/(kg·K)", 0.01, 100000, 2),
            ("kwet", "Wet conductivity at reference", 0.7, "W/(m·K)", 0.001, 100, 4),
            ("kdry", "Dry conductivity at reference", 0.5, "W/(m·K)", 0.001, 100, 4),
            ("water", "Mobile/free water", 0.03, "kg/kg dry sand", 0, 0.5, 5),
            ("initial", "Initial sand temperature", 25, "°C", 0, 2000, 2),
            ("ambient", "Outside temperature", 25, "°C", 0, 2000, 2),
            ("depth", "Sand depth represented", 0.1, "m", 0.001, 10, 4),
            ("cells", "Depth cells", 30, "cells", 3, 500, 0),
            ("dt", "Maximum internal time step", 0.25, "s", 0.0001, 100, 4),
            ("band_low", "Evaporation band starts", 95, "°C", 0, 374, 2),
            ("band_high", "Evaporation band ends", 105, "°C", 0.1, 374, 2),
            ("outside_h", "Far-side heat transfer", 10, "W/(m²·K)", 0, 100000, 2),
        ]
        for i, (key, title, value, unit, low, high, decimals) in enumerate(level_defs):
            spin = QSpinBox() if key == "cells" else QDoubleSpinBox()
            spin.setRange(int(low), int(high)) if key == "cells" else spin.setRange(low, high)
            if key != "cells":
                spin.setDecimals(decimals)
                spin.setKeyboardTracking(False)
            spin.setValue(int(value) if key == "cells" else value)
            self.level1_fields[key] = spin
            level_form.addWidget(Field(title, spin, unit), i // 3, i % 3)
        assumption_note = QLabel("A 95–105 °C apparent-heat-capacity band, 2.256 MJ/kg latent heat, and adiabatic far boundary are model defaults. Change values above where you have measured data; all values and table coverage are saved with the result.")
        assumption_note.setWordWrap(True)
        assumption_note.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        property_box.addWidget(assumption_note)
        level_layout.addWidget(property_card)

        boundary_row = QHBoxLayout()
        boundary_row.addWidget(QLabel("Far boundary"))
        self.level1_far_boundary = QComboBox()
        self.level1_far_boundary.addItem("Insulated (adiabatic)", "adiabatic")
        self.level1_far_boundary.addItem("Convects to outside air", "ambient_convection")
        boundary_row.addWidget(self.level1_far_boundary)
        boundary_row.addStretch(1)
        level_layout.addLayout(boundary_row)
        self.level1_run_button = GlowButton("Calculate surface area and Level One heat/water release", primary=True)
        self.level1_run_button.clicked.connect(self._run_level_one)
        level_layout.addWidget(self.level1_run_button, alignment=Qt.AlignmentFlag.AlignLeft)
        self.level1_status = QLabel("Level One assumes each triangle is a separate 1D sand column. It estimates gross evaporation; it does not model condensation or gas transport.")
        self.level1_status.setObjectName("Status")
        self.level1_status.setWordWrap(True)
        self.level1_status.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        level_layout.addWidget(self.level1_status)
        level_layout.addStretch(1)
        tabs.addTab(self._scrollable(level_one), "Surface mesh · Level One")
        tetra_page = QWidget()
        tetra_box = QVBoxLayout(tetra_page)
        tetra_card = Card()
        tetra_form = QVBoxLayout(tetra_card)
        tetra_form.setContentsMargins(20, 18, 20, 18)
        tetra_form.addWidget(self._section("Import a volume mesh"))
        tetra_hint = QLabel("Use a Gmsh 2.2 ASCII mesh with linear tetrahedra and physical surface tags. Export the sand volume only. Choose the mesh coordinate units before importing.")
        tetra_hint.setWordWrap(True)
        tetra_form.addWidget(tetra_hint)
        row = QHBoxLayout()
        self.tetra_units = QComboBox()
        self.tetra_units.addItem("Millimetres", 0.001)
        self.tetra_units.addItem("Metres", 1.0)
        row.addWidget(self.tetra_units)
        choose_mesh = GlowButton("Choose Gmsh volume mesh…", primary=True)
        choose_mesh.clicked.connect(self._choose_tetra_mesh)
        row.addWidget(choose_mesh)
        row.addStretch(1)
        tetra_form.addLayout(row)
        self.tetra_mesh_status = QLabel("No volume mesh selected.")
        self.tetra_mesh_status.setWordWrap(True)
        tetra_form.addWidget(self.tetra_mesh_status)
        self.tetra_units.currentIndexChanged.connect(self._clear_tetra_mesh)
        tetra_form.addWidget(self._section("Assign surface tags"))
        self.tetra_tags = {}
        tag_form = QFormLayout()
        for key, title, default in (("hot", "Metal contact tags", "1"),
                                    ("ambient", "Outside air tags", "2"),
                                    ("vapour", "Vapour-open tags", "")):
            edit = QLineEdit(default)
            edit.setPlaceholderText("Comma-separated physical tags")
            self.tetra_tags[key] = edit
            tag_form.addRow(title, edit)
        tetra_form.addLayout(tag_form)
        tetra_form.addWidget(QLabel("Unassigned faces are insulated and sealed. Vapour-open faces use the outside humidity from Quick check."))
        self.tetra_richards_toggle = QCheckBox("Include coupled Richards liquid flow")
        self.tetra_richards_toggle.setChecked(self.richards_toggle.isChecked())
        self.tetra_richards_toggle.toggled.connect(self.richards_toggle.setChecked)
        self.richards_toggle.toggled.connect(self.tetra_richards_toggle.setChecked)
        tetra_form.addWidget(self.tetra_richards_toggle)
        edit_liquid = GlowButton("Edit liquid properties in Advanced")
        edit_liquid.clicked.connect(lambda: tabs.setCurrentIndex(1))
        tetra_form.addWidget(edit_liquid, alignment=Qt.AlignmentFlag.AlignLeft)
        self.tetra_run_button = GlowButton("Run volume mesh model", primary=True)
        self.tetra_run_button.clicked.connect(self._run_tetra_moisture)
        tetra_form.addWidget(self.tetra_run_button, alignment=Qt.AlignmentFlag.AlignLeft)
        self.tetra_export_button = GlowButton("Save volume mesh fields…")
        self.tetra_export_button.setEnabled(False)
        self.tetra_export_button.clicked.connect(self._save_tetra_moisture)
        tetra_form.addWidget(self.tetra_export_button, alignment=Qt.AlignmentFlag.AlignLeft)
        compare_row = QHBoxLayout()
        compare_row.addWidget(QLabel("Maximum sample distance (m)"))
        self.tetra_mapping_distance = QDoubleSpinBox()
        self.tetra_mapping_distance.setDecimals(6)
        self.tetra_mapping_distance.setRange(0.000001, 1000)
        self.tetra_mapping_distance.setValue(.01)
        compare_row.addWidget(self.tetra_mapping_distance)
        self.tetra_compare_button = GlowButton("Compare external temperature CSV…")
        self.tetra_compare_button.setEnabled(False)
        self.tetra_compare_button.clicked.connect(self._compare_tetra_temperature)
        compare_row.addWidget(self.tetra_compare_button)
        compare_row.addStretch(1)
        tetra_form.addLayout(compare_row)
        self.tetra_status = QLabel("Uses the selected Cast heat history and sand reference. Results are experimental.")
        self.tetra_status.setWordWrap(True)
        tetra_form.addWidget(self.tetra_status)
        tetra_box.addWidget(tetra_card)
        tetra_box.addStretch(1)
        tabs.addTab(self._scrollable(tetra_page), "Volume mesh · experimental")
        page.root.addWidget(tabs, 1)
        page.status("Use measured mobile/free water where possible. The model does not treat all measured moisture as mobile water.", "warn")
        self.review_results_button = self._page_nav(page.root, self.PAGE_SAND, "Review results →", self.PAGE_RESULTS)
        self.review_results_button.setEnabled(False)
        self.review_results_button.setToolTip("Run a moisture model to enable results.")
        return self._scrollable(page)

    def _results_page(self):
        page = FlowPage("Your results", "Review the pattern and the input checks. The numbers are research estimates; compare them with measurements before drawing process conclusions.")
        self.result_summary = QLabel("No model has been run yet. Start with Step 1 to bring in a Cast temperature history.")
        self.result_summary.setObjectName("ResultSummary")
        self.result_summary.setWordWrap(True)
        page.root.addWidget(self.result_summary)
        self.result_tabs = QTabWidget()
        self.result_1d_table = QTableWidget(0, 7)
        self.result_1d_table.setHorizontalHeaderLabels(["Time (s)", "Hot face (°C)", "Sand temp (°C)", "Liquid water", "Steam", "Condensation", "Vented water"])
        self.result_1d_table.horizontalHeader().setStretchLastSection(True)
        self.result_tabs.addTab(self.result_1d_table, "1D history")
        self.result_3d_summary = QLabel("No 3D run yet.")
        self.result_3d_summary.setObjectName("Body")
        self.result_3d_summary.setWordWrap(True)
        self.result_tabs.addTab(self.result_3d_summary, "3D summary")
        gas_tab = QWidget()
        gas_layout = QVBoxLayout(gas_tab)
        source_row = QHBoxLayout()
        open_simulation = GlowButton("Open saved simulation…")
        open_simulation.clicked.connect(self._open_simulation_npz)
        source_row.addWidget(open_simulation)
        save_simulation = GlowButton("Save current 3D fields…")
        save_simulation.clicked.connect(self._save_current_simulation)
        source_row.addWidget(save_simulation)
        source_row.addStretch(1)
        gas_layout.addLayout(source_row)
        self.gas_compatibility_status = QLabel("Choose a saved 3D simulation or run the 3D model to check its fields.")
        self.gas_compatibility_status.setObjectName("Status")
        self.gas_compatibility_status.setWordWrap(True)
        gas_layout.addWidget(self.gas_compatibility_status)
        self.gas_compatibility_table = QTableWidget(0, 3)
        self.gas_compatibility_table.setHorizontalHeaderLabels(["Check", "Status", "What was found"])
        self.gas_compatibility_table.horizontalHeader().setStretchLastSection(True)
        self.gas_compatibility_table.setMinimumHeight(230)
        self.gas_check_rows = {}
        for check_name in (
            "Simulation metadata", "Time steps", "Grid coordinates", "Spatial mask",
            "Temperature", "Liquid water", "Steam inventory density", "Steam reference volume",
            "Steam partial pressure", "Total gas pressure", "Binder gas inventory",
            "Gas species inventory", "Permeability", "Richards liquid-water content",
        ):
            row = self.gas_compatibility_table.rowCount()
            self.gas_compatibility_table.insertRow(row)
            self.gas_check_rows[check_name] = row
            self.gas_compatibility_table.setItem(row, 0, QTableWidgetItem(check_name))
            self.gas_compatibility_table.setItem(row, 1, QTableWidgetItem("Waiting"))
            self.gas_compatibility_table.setItem(row, 2, QTableWidgetItem("Not checked"))
        gas_layout.addWidget(self.gas_compatibility_table)
        self.gas_slice_view = GasSliceWidget()
        gas_layout.addWidget(self.gas_slice_view, 1)
        gas_scroll = self._scrollable(gas_tab)
        self.result_tabs.addTab(gas_scroll, "Gas field")
        page.root.addWidget(self.result_tabs, 1)
        bottom = QHBoxLayout()
        export = GlowButton("Export visible result…")
        export.clicked.connect(self._export_result)
        bottom.addWidget(export)
        bottom.addStretch(1)
        another = GlowButton("Adjust inputs")
        another.clicked.connect(lambda: self._set_page(self.PAGE_MOISTURE))
        bottom.addWidget(another)
        page.root.addLayout(bottom)
        self.result_status = QLabel("Waiting for a run")
        self.result_status.setObjectName("Status")
        self.result_status.setWordWrap(True)
        page.root.addWidget(self.result_status)
        return page

    def _scrollable(self, page):
        layout = page.layout()
        if layout is not None:
            # Preserve enough height for the page's content while allowing it
            # to shrink to the viewport width. Applying SetMinimumSize here
            # also pins the page's width to its widest child, creating a
            # horizontal scrollbar on high-DPI displays.
            page.setMinimumSize(0, layout.sizeHint().height())
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidget(page)
        return scroll

    @staticmethod
    def _section(text):
        label = QLabel(text)
        label.setObjectName("SectionTitle")
        return label

    def _set_page(self, index: int, animate=True):
        if index < 0 or index >= self.stack.count():
            return
        changed = self.stack.currentIndex() != index
        if changed:
            self.stack.setCurrentIndex(index)
        page_names = ["START HERE", "1 · HEAT HISTORY", "2 · SAND", "3 · CONDITIONS", "RESULTS", "VENT CAPACITY"]
        page_names.append("GEOMETRY & STEP")
        self.breadcrumb.setText("WORKBENCH   /   " + page_names[index])
        for number, button in enumerate(self.nav_buttons):
            button.setChecked(number == index)
        if animate and changed:
            page = self.stack.currentWidget()
            effect = QGraphicsOpacityEffect(page)
            page.setGraphicsEffect(effect)
            animation = QPropertyAnimation(effect, b"opacity", page)
            animation.setDuration(150)
            animation.setStartValue(.70)
            animation.setEndValue(1.0)
            animation.setEasingCurve(QEasingCurve.Type.OutCubic)
            animation.finished.connect(lambda p=page: p.setGraphicsEffect(None))
            animation.start()
            page._fade_animation = animation
        self._update_progress()

    def _update_progress(self):
        has_cast = bool(self.boundary_history)
        has_sand = bool(self.selected_sand_record)
        has_run = self.result_1d is not None or self.result_3d is not None
        done = 0 if not has_cast else 1 if not has_sand else 2 if not has_run else 3
        self.path_progress.setValue(done)
        self.progress_label.setText(f"{done} of 3 steps")
        if hasattr(self, "cast_next_button"):
            self.cast_next_button.setEnabled(has_cast)
        if hasattr(self, "sand_next_button"):
            self.sand_next_button.setEnabled(has_cast and has_sand)
        if hasattr(self, "review_results_button"):
            self.review_results_button.setEnabled(has_run)
        if hasattr(self, "home_primary_button"):
            home_actions = [
                ("Start with the heat history  →", self.PAGE_CAST),
                ("Next: confirm the sand  →", self.PAGE_SAND),
                ("Next: add conditions  →", self.PAGE_MOISTURE),
                ("Open your results  →", self.PAGE_RESULTS),
            ]
            label, destination = home_actions[done]
            self.home_primary_button.setText(label)
            try:
                self.home_primary_button.clicked.disconnect()
            except TypeError:
                pass
            self.home_primary_button.clicked.connect(lambda _=False, page=destination: self._set_page(page))
        if len(self.nav_buttons) > self.PAGE_RESULTS:
            self.nav_buttons[self.PAGE_RESULTS].setEnabled(has_run)
        if hasattr(self, "home_steps"):
            for (badge, _title, number), complete in zip(self.home_steps, (has_cast, has_cast and has_sand, has_cast and has_sand and has_run)):
                badge.setText("✓" if complete else number)
                badge.setProperty("complete", complete)
                badge.style().unpolish(badge)
                badge.style().polish(badge)
        next_hint = (
            "Next: choose the mould temperature history."
            if not has_cast else "Next: confirm the sand reference."
            if not has_sand else "Next: add conditions and run the check."
            if not has_run else "Your check is ready. Open Results to review the run."
        )
        self.sidebar_hint.setText(next_hint + " Your entries stay in place as you move around.")

    def _load_sand_records(self):
        try:
            libraries = discover_cast_material_libraries()
            self.cast_records = read_cast_sand_materials(libraries[0] if libraries else None)
            self.cast_library_path = str(libraries[0]) if libraries else ""
        except (OSError, ValueError, TypeError) as exc:
            self.cast_records = {}
            self.cast_library_path = ""
            self.sand_source_label.setText(f"Could not read the Cast material library: {exc}")
            self.sand_source_label.setProperty("kind", "error")
        self.sand_combo.blockSignals(True)
        self.sand_combo.clear()
        order = ("Green-Sand", "Silica-Sand", "Furan-Sand")
        names = [name for name in order if name in self.cast_records]
        if not names:
            self.cast_records = {"Green-Sand": {
                "name": "Green-Sand",
                "density_kg_m3": ((20.0, 1550.0), (200.0, 1550.0)),
                "specific_heat_j_kgk": ((25.0, 917.0), (200.0, 917.0), (400.0, 1025.0), (700.0, 1063.0), (1000.0, 1100.0)),
                "conductivity_w_mk": ((25.0, 0.5), (200.0, 0.5), (400.0, 0.51), (700.0, 0.59), (1000.0, 0.77)),
                "source_path": "Published Inspire Cast Green-Sand reference values; local Cast library not found; Metals 2023, 13(10), 1777; doi:10.3390/met13101777",
            }}
            self.sand_combo.addItem("Green-Sand · published reference")
            self.sand_combo.setItemData(0, "Green-Sand", Qt.ItemDataRole.UserRole)
            self.sand_source_label.setText("Local Cast library not found. A published Inspire Cast Green-Sand reference is available as a starting estimate.")
            self.sand_source_label.setProperty("kind", "warn")
            self.selected_sand_record = None
        else:
            self.sand_combo.addItems(names)
            self.sand_combo.setCurrentText("Green-Sand" if "Green-Sand" in names else names[0])
            self.selected_sand_record = None
        self.sand_combo.blockSignals(False)
        self._select_sand(self.sand_combo.currentText())
        self._update_progress()

    def _select_sand(self, name):
        key = self.sand_combo.currentData(Qt.ItemDataRole.UserRole) or name
        record = self.cast_records.get(key)
        if record is None:
            self.selected_sand_record = None
            self.current_sand = None
            self._update_progress()
            return
        prior_sand = getattr(self, "current_sand", None)
        prior_signature = ((prior_sand.get("name"), prior_sand.get("source_path"))
                           if prior_sand else None)
        new_signature = (key, record.get("source_path"))
        if prior_signature is not None and prior_signature != new_signature:
            self._invalidate_results("Sand selection changed. Run the model again to update the results.")
        self.selected_sand_record = record
        ref_t = max(25.0, record["density_kg_m3"][0][0], record["specific_heat_j_kgk"][0][0], record["conductivity_w_mk"][0][0])
        rho = interpolate(record["density_kg_m3"], ref_t)
        cp = interpolate(record["specific_heat_j_kgk"], ref_t)
        conductivity = interpolate(record["conductivity_w_mk"], ref_t)
        cp_rows, k_rows = record["specific_heat_j_kgk"], record["conductivity_w_mk"]
        low, high = max(cp_rows[0][0], k_rows[0][0]), min(cp_rows[-1][0], k_rows[-1][0])
        self.current_sand = {"name": key, "source_path": record.get("source_path"), "temperature_c": ref_t, "density": rho, "cp": cp, "k": conductivity,
                             "property_table": self._cast_table(record)}
        self.sand_value_labels["density"].setText(f"{rho:,.0f}")
        self.sand_value_labels["cp"].setText(f"{cp:,.0f}")
        self.sand_value_labels["k"].setText(f"{conductivity:.3f}")
        self.sand_value_labels["range"].setText(f"{low:g}–{high:g}")
        source_label = (f"Loaded automatically from Inspire Cast at {ref_t:g} °C"
                        if self.cast_library_path else f"Loaded published reference at {ref_t:g} °C")
        self.sand_source_label.setText(f"{source_label}. Full Cp/k(T) table: {len(self.current_sand['property_table'])} rows. Source: {record['source_path']}. These are reference values, not measurements of your mould batch.")
        self.sand_source_label.setProperty("kind", "ok" if self.cast_library_path else "warn")
        self.material_echo.setText(f"Using {key} reference: density {rho:,.0f} kg/m³, Cp {cp:,.0f} J/(kg·K), conductivity {conductivity:.3f} W/(m·K).")
        if hasattr(self, "level1_fields"):
            self._load_level1_sand_reference()
        if prior_signature is not None and prior_signature != new_signature:
            self.show_toast("Sand reference changed · rerun to refresh results", "warn")
        self._update_progress()

    @staticmethod
    def _cast_table(record):
        cp, conductivity = record["specific_heat_j_kgk"], record["conductivity_w_mk"]
        low, high = max(cp[0][0], conductivity[0][0]), min(cp[-1][0], conductivity[-1][0])
        temps = sorted({low, high, *(t for t, _ in cp if low <= t <= high), *(t for t, _ in conductivity if low <= t <= high)})
        return tuple((t, interpolate(cp, t), interpolate(conductivity, t)) for t in temps)

    def _choose_level1_file(self, key, label):
        path, _ = QFileDialog.getOpenFileName(self, "Choose Level One input CSV", "", "CSV files (*.csv);;All files (*.*)")
        if path:
            self.level1_paths[key]["path"] = path
            label.setText(path)
            self.level1_status.setText("Input file selected. Check that node IDs, coordinates, component and physical times all refer to the same mould mesh/run.")

    def _load_level1_sand_reference(self):
        sand = self.current_sand
        if not sand:
            self.level1_status.setText("No sand reference is loaded. Select a sand on the Confirm the sand page first.")
            return
        fields = self.level1_fields
        fields["density"].setValue(sand["density"])
        fields["cp"].setValue(sand["cp"])
        fields["kwet"].setValue(sand["k"])
        fields["kdry"].setValue(sand["k"])
        self.level1_status.setText(
            f"Loaded {sand['name']} at {sand['temperature_c']:g} °C from {sand['source_path']}. "
            "This reference is not a measurement of this mould batch. Cp(T) and k(T) tables will be used; "
            "wet and dry conductivity are equal until you enter a measured ratio. Mobile water remains the separate user-entered assumption."
        )

    def _run_level_one(self):
        missing = [key for key, file_data in self.level1_paths.items() if not file_data["path"]]
        if missing:
            names = {"nodes": "surface nodes", "triangles": "cavity triangles", "temperature": "mould temperature history"}
            self.level1_status.setText("Choose all three input files first: " + ", ".join(names[key] for key in missing) + ".")
            return
        output_dir = QFileDialog.getExistingDirectory(self, "Choose a folder for Level One result files")
        if not output_dir:
            return
        f = self.level1_fields
        config = LevelOneConfig(
            dry_density_kg_m3=f["density"].value(),
            sand_cp_j_kgk=f["cp"].value(),
            conductivity_wet_w_mk=f["kwet"].value(),
            conductivity_dry_w_mk=f["kdry"].value(),
            mobile_water_kg_per_kg_dry=f["water"].value(),
            initial_sand_temperature_c=f["initial"].value(),
            ambient_temperature_c=f["ambient"].value(),
            depth_m=f["depth"].value(), cells=int(f["cells"].value()),
            evaporation_band_low_c=f["band_low"].value(),
            evaporation_band_high_c=f["band_high"].value(),
            outside_heat_transfer_w_m2k=f["outside_h"].value(),
            max_internal_step_s=f["dt"].value(),
            far_boundary=self.level1_far_boundary.currentData(),
            specific_heat_table=tuple((row[0], row[1]) for row in (self.current_sand or {}).get("property_table", ())),
            conductivity_table=tuple((row[0], row[2]) for row in (self.current_sand or {}).get("property_table", ())),
        )
        paths = {key: data["path"] for key, data in self.level1_paths.items()}
        sand = self.current_sand or {}
        provenance = {
            "sand_reference_name": sand.get("name", "No selected Cast material"),
            "sand_reference_source": sand.get("source_path", "User-entered values only"),
            "input_files": paths,
            "selected_component": "User-selected mould component must be isolated before export; this CSV workflow cannot identify it automatically.",
        }
        table_note = (f"Cast/reference Cp and k tables: {len(config.specific_heat_table)} paired rows; endpoints are held outside the common table range."
                      if config.specific_heat_table and config.conductivity_table
                      else "No selected Cast/reference Cp/k tables: constant fallback Cp and k inputs will be used.")
        assumptions_text = (
            "Review the run assumptions\n\n"
            f"Dry density: {config.dry_density_kg_m3:g} kg/m³\n"
            f"Cp fallback/reference: {config.sand_cp_j_kgk:g} J/(kg·K)\n"
            f"Wet/dry conductivity: {config.conductivity_wet_w_mk:g} / {config.conductivity_dry_w_mk:g} W/(m·K)\n"
            f"Mobile/free water: {config.mobile_water_kg_per_kg_dry:g} kg/kg dry sand (assumed uniform through {config.depth_m:g} m)\n"
            f"Evaporation band and latent heat: {config.evaporation_band_low_c:g}–{config.evaporation_band_high_c:g} °C; {config.latent_heat_j_kg:g} J/kg\n"
            f"Depth mesh and timestep limit: {config.cells} cells; {config.max_internal_step_s:g} s\n"
            f"Initial/outside temperatures: {config.initial_sand_temperature_c:g} / {config.ambient_temperature_c:g} °C\n"
            f"Far boundary: {config.far_boundary}; outside h = {config.outside_heat_transfer_w_m2k:g} W/(m²·K)\n"
            f"Thermal property table: {table_note}\n\n"
            "Every triangle is a separate 1D column. Water vapor is removed immediately; condensation, lateral transfer, binder gas, and vent flow are not calculated."
        )
        if QMessageBox.question(
                self, "Confirm Level One assumptions", assumptions_text,
                QMessageBox.StandardButton.Ok | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel) != QMessageBox.StandardButton.Ok:
            self.level1_status.setText("Run cancelled. Adjust any assumed or reference values before calculating.")
            return

        def run_and_export():
            nodes = read_nodes_csv(paths["nodes"])
            triangles = read_triangles_csv(paths["triangles"])
            times, histories = read_nodal_temperature_csv(paths["temperature"])
            result = run_level_one(nodes, triangles, times, histories, config)
            self._export_level_one_result(result, output_dir, provenance)
            return result, output_dir

        self.level1_run_button.setEnabled(False)
        self.level1_status.setText("Checking the mesh and time-step budget, then running implicit heat conduction…")
        self._start_worker(run_and_export, self._finish_level_one, self._fail_level_one)

    @staticmethod
    def _export_level_one_result(result, output_dir, provenance):
        base = Path(output_dir)
        with (base / "level1_element_history.csv").open("w", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle)
            writer.writerow(("time_s", "element_id", "region_id", "facet_area_m2", "centroid_x_m", "centroid_y_m", "centroid_z_m",
                             "surface_temperature_c", "net_boundary_heat_rate_w_into_sand", "cumulative_net_boundary_heat_j",
                             "gross_steam_rate_kg_s", "cumulative_gross_steam_kg"))
            for frame, time_s in enumerate(result.times_s):
                for element, element_id in enumerate(result.element_ids):
                    writer.writerow((time_s, element_id, result.region_ids[element], result.areas_m2[element],
                                     *result.centroids_m[element], result.surface_temperature_c[frame, element],
                                     result.net_boundary_heat_rate_w[frame, element],
                                     result.cumulative_net_boundary_heat_j[frame, element],
                                     result.steam_rate_kg_s[frame, element], result.cumulative_steam_kg[frame, element]))
        regions = sorted(set(result.region_ids))
        with (base / "level1_region_history.csv").open("w", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle)
            writer.writerow(("time_s", "region_id", "facet_area_m2", "net_boundary_heat_rate_w_into_sand",
                             "cumulative_net_boundary_heat_j", "gross_steam_rate_kg_s", "cumulative_gross_steam_kg"))
            for frame, time_s in enumerate(result.times_s):
                for region in regions:
                    indexes = np.asarray(result.region_ids) == region
                    writer.writerow((time_s, region, float(np.sum(result.areas_m2[indexes])),
                                     float(np.sum(result.net_boundary_heat_rate_w[frame, indexes])),
                                     float(np.sum(result.cumulative_net_boundary_heat_j[frame, indexes])),
                                     float(np.sum(result.steam_rate_kg_s[frame, indexes])),
                                     float(np.sum(result.cumulative_steam_kg[frame, indexes]))))
        assumptions = {
            "status": "Level One research estimate; not experimentally validated and not for production decisions.",
            "configuration": asdict(result.config),
            "property_table_coverage": result.property_table_status,
            "provenance": provenance,
            "geometry": {
                "surface_area_m2": float(np.sum(result.areas_m2)),
                "method": "Sum of exact planar triangle facet areas computed from the provided mesh vertices using 0.5*|cross(b-a,c-a)|.",
                "limits": "Area is exact for the supplied piecewise-planar mesh. Curved CAD area and meshing error are not recoverable from these triangles alone.",
            },
            "model_assumptions": [
                "Each selected surface triangle is an independent 1D sand column driven by the arithmetic mean of its three nodal temperatures.",
                "Thermal properties are constant density with piecewise-linear Cast/reference Cp(T) and k(T), held at nearest endpoint outside their table range; user wet/dry conductivity ratio scales k(T) linearly with evaporated fraction.",
                "Mobile water is uniform through the represented sand depth and is the only water allowed to evaporate.",
                "Evaporation is spread across the configured apparent-heat-capacity temperature band using the configured latent heat; vapour is removed immediately and cannot condense or flow between elements.",
                "Far boundary is the selected adiabatic or ambient-convection condition; no lateral heat transfer, radiation, binder decomposition, pressure feedback, permeability or gas transport is solved.",
                "Mesh triangles, region names, node identity, component selection, units and physical-time mapping are assumed correct as supplied by the user.",
            ],
            "energy_balance_residual_j": result.energy_residual_j,
            "integrated_net_boundary_heat_j": result.integrated_net_boundary_heat_j,
            "estimated_internal_steps": result.estimated_internal_steps,
            "work_budget_cell_steps": result.estimated_internal_steps * len(result.element_ids) * result.config.cells,
        }
        with (base / "level1_assumptions.json").open("w", encoding="utf-8") as handle:
            json.dump(assumptions, handle, indent=2)

    def _finish_level_one(self, payload):
        self.level1_run_button.setEnabled(True)
        result, output_dir = payload
        self.level1_status.setText(
            f"Level One finished: exact facet area {float(np.sum(result.areas_m2)):.6g} m² across {len(result.element_ids):,} triangles; "
            f"{len(result.times_s)} frames and {result.estimated_internal_steps:,} internal steps. "
            f"Net energy ledger residual {result.energy_residual_j:.4g} J. {result.property_table_status}\n"
            f"Element history, region totals and assumptions saved in {output_dir}. Gross steam is an estimate; condensation and transport are not modelled."
        )
        self.show_toast("Level One results exported")

    def _fail_level_one(self, message):
        self.level1_run_button.setEnabled(True)
        self.level1_status.setText(f"Level One stopped: {message}")
        self.show_toast("Level One stopped · see the message below", "error")

    def _import_cast_files(self):
        paths, _ = QFileDialog.getOpenFileNames(self, "Choose Cast temperature export", "", "Temperature exports (*.csv *.txt);;All files (*.*)")
        if not paths:
            return
        self._load_cast_paths(paths)

    def _load_cast_paths(self, paths):
        if not paths:
            return
        self.cast_file_label.setText("Reading Cast export…")
        self.cast_drop_zone.setEnabled(False)
        self.statusBar().showMessage("Checking temperature rows and time coverage…")
        self._start_worker(lambda: read_temperature_files(paths), self._finish_cast_import, self._fail_cast_import)

    def _finish_cast_import(self, data):
        self.cast_drop_zone.setEnabled(True)
        self.sensor_location_button.setEnabled(bool(data.samples))
        if self.cast_data is not None:
            self._invalidate_results("Cast data changed. Select a history and run the model again to refresh results.")
        self.cast_data = data
        names = sorted(data.grouped())
        self.series_combo.blockSignals(True)
        self.series_combo.clear()
        self.series_combo.addItems(names)
        self.series_combo.blockSignals(False)
        self.cast_file_label.setText("Loaded: " + ", ".join(Path(p).name for p in data.files))
        self._select_cast_history(self.series_combo.currentText())
        if data.assumptions:
            self.show_toast("Import complete · review the data notes below", "warn")
        else:
            self.show_toast("Cast temperature history imported")
        self.statusBar().showMessage("Cast history ready · choose the mould-side series you want to use")

    def _fail_cast_import(self, error):
        self.cast_drop_zone.setEnabled(True)
        self.sensor_location_button.setEnabled(bool(self.cast_data and self.cast_data.samples))
        self.cast_file_label.setText("Import or sensor-location join could not be completed. Existing imported data is kept.")
        self.cast_summary.setText(error)
        self.cast_summary.setProperty("kind", "error")
        self.cast_summary.style().unpolish(self.cast_summary)
        self.cast_summary.style().polish(self.cast_summary)
        self.show_toast("Import needs attention · see the message above", "error")

    def _join_cast_sensor_locations(self):
        if not self.cast_data or not self.cast_data.samples:
            self.cast_summary.setText("Import a sensor temperature history before adding its location file.")
            return
        path, _ = QFileDialog.getOpenFileName(
            self, "Choose Cast sensor locations", "", "Cast sensor files (*.csv *.txt);;All files (*.*)")
        if not path:
            return
        self.sensor_location_button.setEnabled(False)
        self.cast_file_label.setText("Joining sensor history to Cast locations…")
        self._start_worker(
            lambda: read_cast_sensor_history_with_locations(self.cast_data, path),
            self._finish_cast_import,
            self._fail_cast_import,
        )

    def _select_cast_history(self, series):
        prior_source = self.boundary_history[2] if self.boundary_history else None
        if not self.cast_data or not series:
            self.boundary_history = None
            self.cast_preview.setRowCount(0)
            self.cast_summary.setText("No temperature history selected yet.")
            if prior_source:
                self._invalidate_results("Temperature history changed. Select a valid history and rerun the model.")
            self._update_progress()
            return
        samples = sorted(self.cast_data.grouped().get(series, []), key=lambda s: s.time_s)
        unique = []
        by_time = {}
        conflicting_times = []
        for sample in samples:
            previous = by_time.get(sample.time_s)
            if previous is None:
                by_time[sample.time_s] = sample
                unique.append(sample)
            elif (sample.temperature_c, sample.entity_id, sample.component, sample.region,
                  sample.x_mm, sample.y_mm, sample.z_mm) != (
                  previous.temperature_c, previous.entity_id, previous.component, previous.region,
                  previous.x_mm, previous.y_mm, previous.z_mm):
                conflicting_times.append(sample.time_s)
        if conflicting_times:
            self.boundary_history = None
            shown = ", ".join(f"{time:g}" for time in sorted(set(conflicting_times))[:6])
            suffix = "…" if len(set(conflicting_times)) > 6 else ""
            self.cast_summary.setText(
                f"This history has conflicting rows at the same time ({shown}{suffix} s). "
                "Resolve the duplicate samples in the source data before using this boundary."
            )
            self.cast_summary.setProperty("kind", "error")
            self.cast_summary.style().unpolish(self.cast_summary)
            self.cast_summary.style().polish(self.cast_summary)
            if prior_source:
                self._invalidate_results("Selected Cast history has conflicting duplicate timestamps; previous results were cleared.")
            self._update_progress()
            return
        if len(unique) >= 2 and all(b.time_s > a.time_s for a, b in zip(unique, unique[1:])):
            self.boundary_history = ([s.time_s for s in unique], [s.temperature_c for s in unique], series)
        else:
            self.boundary_history = None
        if prior_source and prior_source != series:
            self._invalidate_results("Temperature history changed. Run the model again to refresh results.")
        audit = audit_temperature_coverage(self.cast_data)
        has_coordinates = sum(1 for s in samples if all(v is not None for v in (s.x_mm, s.y_mm, s.z_mm)))
        temps = [s.temperature_c for s in samples]
        times = [s.time_s for s in samples]
        if self.boundary_history:
            duplicate_count = len(samples) - len(unique)
            duplicate_note = (f" · collapsed {duplicate_count} identical duplicate row(s) in this history"
                              if duplicate_count else "")
            self.cast_summary.setText(f"Ready · {len(unique)} timestamps · {min(times):g}–{max(times):g} s · {min(temps):.1f}–{max(temps):.1f} °C · {has_coordinates}/{len(samples)} rows have XYZ coordinates{duplicate_note}")
            self.cast_summary.setProperty("kind", "ok")
        else:
            self.cast_summary.setText("Need at least two distinct, increasing times in this history. Check the selected series and source file.")
            self.cast_summary.setProperty("kind", "error")
        self.cast_summary.style().unpolish(self.cast_summary)
        self.cast_summary.style().polish(self.cast_summary)
        self.cast_preview.setRowCount(min(120, len(samples)))
        for row, sample in enumerate(samples[:120]):
            for col, value in enumerate((f"{sample.time_s:g}", f"{sample.temperature_c:.3f}", sample.source_file)):
                item = QTableWidgetItem(value)
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                self.cast_preview.setItem(row, col, item)
        self._update_progress()

    def _invalidate_results(self, message):
        self.result_1d = None
        self.result_3d = None
        self.result_richards = None
        self.result_coupled_gas = None
        self.gas_dataset = None
        if hasattr(self, "gas_slice_view"):
            self.gas_slice_view.set_dataset(None)
        if hasattr(self, "result_1d_table"):
            self.result_1d_table.setRowCount(0)
        if hasattr(self, "result_3d_summary"):
            self.result_3d_summary.setText("No 3D run yet.")
        if hasattr(self, "result_summary"):
            self.result_summary.setText(message)
        if hasattr(self, "result_status"):
            self.result_status.setText("Waiting for a run with the current inputs")
        self._update_progress()

    def _calculate_vent(self):
        try:
            v = {key: spin.value() for key, spin in self.vent_fields.items()}
            vents = []
            for row in range(self.vents_table.rowCount()):
                values = [self.vents_table.item(row, col).text().strip() if self.vents_table.item(row, col) else "" for col in range(3)]
                if not all(values):
                    raise ValueError(f"Vent group {row + 1} needs a count, diameter and height.")
                n = int(values[0]); d = float(values[1]); h = float(values[2])
                if n <= 0 or d <= 0 or h <= 0:
                    raise ValueError(f"Vent group {row + 1} values must all be above zero.")
                vents.append((n, d / 1000, h / 1000))
            p = {
                "L": v["L"] / 1000, "W": v["W"] / 1000, "Hb": v["Hb"] / 1000,
                "V_cav": v["V_l"] / 1000, "h_cav": v["h_cav"] / 1000, "H_s": v["H_s"] / 1000,
                "rho_sand": v["rho_sand"], "rho_m": v["rho_m"], "T_pour": v["T_pour"] + 273.15,
                "T_amb": v["T_amb"] + 273.15, "t_fill": v["t_fill"], "m_binder": v["m_binder"],
                "comb_pct": v["comb_pct"], "moist_pct": v["moist_pct"], "alpha": v["alpha"],
                "M_comb": v["M_comb_g"] / 1000, "theta": v["theta"], "K": v["K"], "loss": v["loss_pa"],
                "P_afs": v["P_afs"], "perm": afs_to_perm_m2(v["P_afs"]) if v["P_afs"] > 0 else 0,
                "A_cav": (v["A_cav_cm2"] * 1e-4 if v["A_cav_cm2"] > 0
                          else 6 * (v["V_l"] / 1000) ** (2 / 3)),
                "A_perm": (v["A_cav_cm2"] * 1e-4 if v["A_cav_cm2"] > 0
                           else 6 * (v["V_l"] / 1000) ** (2 / 3)) * v["psi"],
                "L_perm": (v["L_perm_mm"] / 1000 if v["L_perm_mm"] > 0 else
                           max((min(v["L"], v["W"], v["Hb"]) - (v["V_l"] / 1000) ** (1 / 3)) / 2, 0.005)),
                "vents": vents,
                "geometry_source": self.vent_geometry_source,
            }
            c, details = build_conditions(p)
            self.vent_model_inputs = p.copy()
            self.vent_allowable_pa = c.dP_all
            vent_capacity = c.vent_flow(vents, c.dP_all)
            sand_capacity = c.Cp * c.dP_all
            capacity = vent_capacity + sand_capacity
            ratio = 0.0 if c.Q_req <= 0 else capacity / c.Q_req
            eta = min(1.0, ratio)
            required = c.required_dP(vents)
            safety_margin = (
                c.dP_all / required
                if required is not None and required > 0
                else None
            )
            self.vent_report = {"efficiency": eta, "ratio": ratio, "capacity": capacity,
                                "vent_capacity": vent_capacity, "sand_capacity": sand_capacity, "required": c.Q_req,
                                "gas_flow": c.Q_g, "gas_mass": details["m_gas"], "steam": details["m_moist"],
                                "binder": details["m_comb"], "allowable_pa": c.dP_all, "required_pa": required,
                                "safety_margin": safety_margin}
            status = "Capacity meets the estimated average gas load." if eta >= 1 else "Estimated average gas demand is above the available vent capacity."
            required_text = (
                "Above model limit" if required is None
                else "0 Pa (no added pressure required)" if required == 0
                else f"{required:,.1f} Pa"
            )
            margin_text = (
                f"{safety_margin:.2f}×" if safety_margin is not None
                else "Not resolved (required pressure is zero or above model limit)"
            )
            self.vent_result_label.setText(
                f"{eta*100:.1f}% evacuation efficiency  ·  {status}\n"
                f"Safety margin / factor of safety: {margin_text}\n\n"
                f"Allowable back-pressure: {c.dP_all:,.1f} Pa\n"
                f"Required back-pressure: {required_text}\n\n"
                f"Total capacity at allowable pressure: {capacity:.3e} m³/s\n"
                f"  Vent openings: {vent_capacity:.3e} m³/s · Sand path: {sand_capacity:.3e} m³/s\n"
                f"Estimated total load: {c.Q_req:.3e} m³/s (metal {c.Q_m:.3e} + gas {c.Q_g:.3e})\n"
                f"Estimated steam mass: {details['m_moist']:.4g} kg · binder gas: {details['m_comb']:.4g} kg\n\n"
                f"Cavity area used: {p['A_cav']:.4g} m² ({'user-entered' if v['A_cav_cm2'] > 0 else 'cube-equivalent estimate'}). "
                f"Gating loss entered: {v['loss_pa']:,.1f} Pa; vent loss coefficient K: {v['K']:g}.\n"
                f"Geometry source: {p['geometry_source']}. Verify the solid selection, units and orientation before relying on these values.\n"
                "Safety margin is allowable divided by required back-pressure. This average-rate screen does not predict gas-release timing or immediate cavity pressure. "
                "A zero gating-loss value is optimistic when the actual loss is unknown."
            )
            self.show_toast("Vent check updated")
        except (ValueError, TypeError, OverflowError) as exc:
            self.vent_result_label.setText(f"Check this entry: {exc}")
            self.vent_result_label.setProperty("kind", "error")
            self.vent_result_label.style().unpolish(self.vent_result_label)
            self.vent_result_label.style().polish(self.vent_result_label)
            self.show_toast("One or more entries need attention", "error")
        except Exception as exc:
            self.vent_result_label.setText(
                f"The vent calculation could not finish: {type(exc).__name__}: {exc}. "
                "Check the entries and try again. If it repeats, send the input values with this message."
            )
            self.vent_result_label.setProperty("kind", "error")
            self.vent_result_label.style().unpolish(self.vent_result_label)
            self.vent_result_label.style().polish(self.vent_result_label)
            self.show_toast("Vent calculation stopped · see the message below", "error")

    def _invalidate_vent_model_inputs(
        self, *_args, preserve_geometry_source=False, geometry_key=None
    ):
        if self._applying_step_geometry:
            return
        if not preserve_geometry_source and geometry_key in {
            "L", "W", "Hb", "V_l", "h_cav", "A_cav_cm2"
        }:
            self.vent_geometry_source = "User-entered or edited geometry"
        if self.vent_model_inputs is not None:
            self.vent_model_inputs = None
            self.vent_allowable_pa = None
            if hasattr(self, "vent_result_label"):
                self.vent_result_label.setText(
                    "Vent inputs changed. Recalculate vent capacity before running the regional flow screen."
                )

    def _analyze_regional_vents(self):
        if self.vent_model_inputs is None or self.vent_allowable_pa is None:
            QMessageBox.information(self, "Calculate vent capacity first",
                                    "Run the main vent calculation first. Its mould dimensions, permeability and allowable pressure are used by the regional flow screen.")
            return
        p = self.vent_model_inputs
        if p["perm"] <= 0:
            QMessageBox.warning(self, "Permeability is required",
                                "Enter a positive measured or documented sand permeability before calculating pressure-driven regional flow.")
            return
        source_path, _ = QFileDialog.getOpenFileName(
            self, "Choose regional gas-source CSV", "",
            "CSV files (*.csv);;All files (*.*)")
        if not source_path:
            return
        vent_path, _ = QFileDialog.getOpenFileName(
            self, "Choose vent-outlet location CSV", str(Path(source_path).parent),
            "CSV files (*.csv);;All files (*.*)")
        if not vent_path:
            return
        try:
            def records(path, required):
                with open(path, "r", newline="", encoding="utf-8-sig") as handle:
                    reader = csv.DictReader(handle)
                    if not reader.fieldnames or not set(required) <= set(reader.fieldnames):
                        raise ValueError(f"{Path(path).name} must include columns: {', '.join(required)}.")
                    return list(reader)

            source_rows = records(source_path, ("region_id", "x_m", "y_m", "z_m", "gas_flow_m3_s"))
            outlet_rows = records(vent_path, ("vent_id", "face", "x_m", "y_m", "z_m", "diameter_m", "length_m"))
            sources = [GasSource(row["region_id"].strip(), *(float(row[key]) for key in ("x_m", "y_m", "z_m", "gas_flow_m3_s")))
                       for row in source_rows]
            vents = [VentOutlet(
                row["vent_id"].strip(), row["face"].strip().lower(),
                float(row["x_m"]), float(row["y_m"]), float(row["z_m"]),
                float(row["diameter_m"]), float(row["length_m"]),
                float(row.get("loss_coefficient") or 0.0),
            ) for row in outlet_rows]
            n = self.regional_grid_cells.value()
            config = VentDistributionConfig(
                lengths_m=(p["L"], p["W"], p["Hb"]), cells_xyz=(n, n, n),
                permeability_xyz_m2=(p["perm"],) * 3,
                allowable_gauge_pressure_pa=self.vent_allowable_pa,
            )
            result = solve_vent_distribution(config, sources, vents)
            output_path, _ = QFileDialog.getSaveFileName(
                self, "Save regional-to-vent allocation", "regional_vent_allocation.csv",
                "CSV files (*.csv)")
            if not output_path:
                return
            with open(output_path, "w", newline="", encoding="utf-8") as handle:
                writer = csv.writer(handle)
                writer.writerow(("region_id", "source_flow_m3_s", "vent_id", "flow_to_vent_m3_s",
                                 "fraction_of_region_flow", "max_source_cell_gauge_pressure_pa",
                                 "source_weighted_mean_gauge_pressure_pa", "pressure_margin_allowable_over_peak"))
                for region, outlets in result.region_to_vent_flow_m3_s.items():
                    source_rate = result.region_source_flow_m3_s[region]
                    for vent_id, flow in outlets.items():
                        writer.writerow((region, source_rate, vent_id, flow, flow / source_rate,
                                         result.region_pressure_max_pa[region], result.region_pressure_mean_pa[region],
                                         result.region_margin[region]))
                writer.writerow(())
                writer.writerow(("TOTAL", sum(result.region_source_flow_m3_s.values()), "ALL OUTLETS",
                                 sum(result.vent_flow_m3_s.values()), "", "", "",
                                 f"source_outlet_balance_error_m3_s={result.source_balance_error_m3_s:.8g}"))
            pressure_path = str(Path(output_path).with_name(Path(output_path).stem + "_pressure_field.csv"))
            with open(pressure_path, "w", newline="", encoding="utf-8") as handle:
                writer = csv.writer(handle)
                writer.writerow(("x_m", "y_m", "z_m", "gauge_pressure_pa"))
                x, y, z = result.cell_center_xyz_m
                nz, ny, nx = result.pressure_pa.shape
                for iz in range(nz):
                    for iy in range(ny):
                        for ix in range(nx):
                            writer.writerow((x[ix], y[iy], z[iz], result.pressure_pa[iz, iy, ix]))
            hottest = max(result.region_pressure_max_pa, key=result.region_pressure_max_pa.get)
            self.vent_result_label.setText(
                self.vent_result_label.text() +
                f"\n\nRegional Darcy screen saved. Peak source-zone pressure: "
                f"{result.region_pressure_max_pa[hottest]:,.2f} Pa at {hottest}; "
                f"pressure margin: {result.region_margin[hottest]:.2f}×. "
                f"Flow balance residual: {result.source_balance_error_m3_s:.2g} m³/s."
            )
            QMessageBox.information(self, "Regional flow map saved",
                                    f"Vent allocation: {output_path}\nPressure field: {pressure_path}\n\n"
                                    "This is a steady, incompressible single-gas Darcy screening result. Check grid refinement and validate against measured pressure/flow before engineering use.")
        except (OSError, ValueError, TypeError, OverflowError, ArithmeticError) as exc:
            QMessageBox.warning(self, "Regional flow map could not be calculated", str(exc))

    def _toggle_cavity_fields(self, enabled):
        for control in self.cavity_fields.values():
            control.setEnabled(enabled)

    def _toggle_gas_coupling_fields(self, enabled):
        for control in self.gas_coupling_fields.values():
            control.setEnabled(enabled)
        self.binder_gas_toggle.setEnabled(enabled)
        if not enabled:
            self.binder_gas_toggle.setChecked(False)

    def _toggle_binder_fields(self, enabled):
        for control in self.binder_fields.values():
            control.setEnabled(enabled)

    def _toggle_richards_fields(self, enabled):
        for control in self.richards_fields.values():
            control.setEnabled(enabled)

    def _clear_tetra_mesh(self, *_args):
        self.tetra_mesh = self.tetra_result = None
        self.tetra_export_button.setEnabled(False)
        self.tetra_compare_button.setEnabled(False)
        self.tetra_mesh_status.setText("Choose the mesh again using the selected units.")

    def _choose_tetra_mesh(self):
        path, _ = QFileDialog.getOpenFileName(self, "Choose a Gmsh volume mesh", "", "Gmsh mesh (*.msh)")
        if not path:
            return
        self._clear_tetra_mesh()
        scale = float(self.tetra_units.currentData())
        self.tetra_mesh_status.setText("Reading volume mesh…")
        self.tetra_units.setEnabled(False)
        def loaded(mesh):
            self.tetra_mesh = mesh
            q = mesh.quality()
            self.tetra_mesh_status.setText(
                f"{Path(path).name} · {q['cells']:,} tetrahedra · {q['volume_m3']:.5g} m³ · "
                f"maximum nonorthogonality {q['max_nonorthogonality_deg']:.1f}° · tags {q['boundary_tags']}"
            )
            self.tetra_units.setEnabled(True)
        def failed(message):
            self.tetra_mesh_status.setText(f"Mesh import failed: {message}")
            self.tetra_units.setEnabled(True)
        self._start_worker(lambda: read_gmsh_tetra(path, length_scale_m=scale), loaded, failed)

    def _run_tetra_moisture(self):
        if self.tetra_mesh is None or not self.boundary_history or not self.current_sand:
            self.tetra_status.setText("Import a volume mesh, select a Cast heat history, and load a sand reference first.")
            return
        try:
            def tags(key):
                text = self.tetra_tags[key].text().strip()
                return {int(value.strip()) for value in text.split(",")} if text else set()
            hot, ambient, vapour = tags("hot"), tags("ambient"), tags("vapour")
            times, temperatures, _source = self.boundary_history
            if np.asarray(temperatures).shape != np.asarray(times).shape:
                raise ValueError("Choose a single Cast temperature history for the metal-contact faces.")
            common = {key: control.value() for key, control in self.moisture_fields.items()}
            sand = self.current_sand
            config = MoistureGrid3DConfig(
                length_x_m=1, length_y_m=1, length_z_m=1, cells_x=2, cells_y=2, cells_z=2,
                dry_bulk_density_kg_m3=sand["density"], sand_cp_j_kgk=sand["cp"], sand_k_w_mk=sand["k"],
                porosity=common["porosity"], intrinsic_permeability_m2=common["permeability"],
                initial_moisture_kg_per_kg_dry_sand=common["water"], initial_temperature_c=common["initial_temp"],
                ambient_temperature_c=common["ambient_temp"], ambient_relative_humidity=common["humidity"],
                hot_face_contact_w_m2k=common["contact_h"], outside_heat_transfer_w_m2k=common["outside_h"],
                max_time_step_s=self.grid_max_step.value(), max_steps=250000, sand_property_table=sand["property_table"],
            )
            config.validate()
            richards = None
            if self.tetra_richards_toggle.isChecked():
                values = {key: control.value() for key, control in self.richards_fields.items()}
                if not np.allclose([values["kx"], values["ky"]], values["kz"], rtol=1e-6, atol=0):
                    raise ValueError("Volume mesh Richards flow currently requires equal Kx, Ky and Kz.")
                richards = RichardsMaterial(config.porosity, values["residual"], values["alpha"], values["n"],
                                            values["kx"], max_time_step_s=config.max_time_step_s)
                richards.validate()
            ambient_p = config.ambient_relative_humidity * float(_psat_if97_array(np.asarray(config.ambient_temperature_c + 273.15)))
            pressures = {tag: ambient_p for tag in vapour}
        except (ValueError, TypeError) as exc:
            self.tetra_status.setText(f"Check inputs: {exc}")
            return
        self.tetra_run_button.setEnabled(False)
        self.tetra_export_button.setEnabled(False)
        self.tetra_compare_button.setEnabled(False)
        self.tetra_result = None
        self.tetra_status.setText("Running the volume mesh model…")
        def done(result):
            self.tetra_result = result
            self.tetra_run_button.setEnabled(True)
            self.tetra_export_button.setEnabled(True)
            self.tetra_compare_button.setEnabled(True)
            self.tetra_status.setText(
                f"Completed {result.internal_steps:,} steps. Water residual {result.water_balance_error_kg:.4g} kg. "
                f"Energy residual {result.energy_balance_error_j:.4g} J. Richards steps {result.richards_internal_steps:,}."
            )
        def failed(message):
            self.tetra_run_button.setEnabled(True)
            self.tetra_status.setText(f"Run stopped: {message}")
        mesh = self.tetra_mesh
        self._start_worker(lambda: simulate_tetra_moisture(
            mesh, times, temperatures, config, hot_tags=hot, ambient_tags=ambient,
            vapour_pressure_by_tag=pressures, richards=richards,
        ), done, failed)

    def _compare_tetra_temperature(self):
        if self.tetra_mesh is None or self.tetra_result is None:
            return
        path, _ = QFileDialog.getOpenFileName(self, "Choose external temperature samples", "", "CSV files (*.csv)")
        if not path:
            return
        try:
            metrics = compare_tetra_temperature(path, self.tetra_mesh, self.tetra_result,
                                                self.tetra_mapping_distance.value())
            self.tetra_status.setText(
                f"Compared {metrics['samples']:,} samples. Bias {metrics['bias_c']:.4g} °C, "
                f"MAE {metrics['mae_c']:.4g} °C, RMSE {metrics['rmse_c']:.4g} °C, "
                f"maximum error {metrics['max_abs_error_c']:.4g} °C. "
                f"Maximum mapping distance {metrics['max_distance_m']:.4g} m."
            )
        except (OSError, ValueError) as exc:
            self.tetra_status.setText(f"Comparison stopped: {exc}")

    def _save_tetra_moisture(self):
        if self.tetra_result is None or self.tetra_mesh is None:
            return
        path, _ = QFileDialog.getSaveFileName(self, "Save volume mesh fields", "", "NumPy archive (*.npz)")
        if not path:
            return
        result, mesh = self.tetra_result, self.tetra_mesh
        try:
            np.savez_compressed(path, points_m=mesh.points, tetrahedra=mesh.cells, cell_centres_m=mesh.centres,
                                cell_volumes_m3=mesh.volumes, times_s=result.times_s,
                                temperature_c=result.temperature_c, liquid_water_kg_m3=result.liquid_water_kg_m3,
                                vapour_water_kg_m3=result.vapour_water_kg_m3,
                                vapour_partial_pressure_pa=result.vapour_partial_pressure_pa,
                                evaporation_kg_m3_s=result.evaporation_kg_m3_s,
                                condensation_kg_m3_s=result.condensation_kg_m3_s,
                                water_balance_error_kg=result.water_balance_error_kg,
                                energy_balance_error_j=result.energy_balance_error_j)
            self.tetra_status.setText(f"Saved volume fields to {path}.")
        except (OSError, ValueError) as exc:
            self.tetra_status.setText(f"Could not save fields: {exc}")

    def _make_coupled_gas_config(self, moisture_config, common):
        if moisture_config.cavity_bounds_m is None:
            raise ValueError("Turn on the enclosed box cavity before enabling cavity/vent pressure coupling.")
        conductance_sc = self.gas_coupling_fields["sand_cavity_conductance"].value()
        conductance_vent = self.gas_coupling_fields["vent_conductance"].value()
        if conductance_sc <= 0 or conductance_vent <= 0:
            raise ValueError("Enter positive measured or geometry-derived conductances for both the sand-to-cavity path and the vent.")
        n = moisture_config.cells_x
        dx, dy, dz = moisture_config.spacing
        x = (np.arange(n) + 0.5) * dx
        y = (np.arange(n) + 0.5) * dy
        z = (np.arange(n) + 0.5) * dz
        x0, x1, y0, y1, z0, z1 = moisture_config.cavity_bounds_m
        cavity_mask = ((x[None, None, :] >= x0) & (x[None, None, :] < x1)
                       & (y[None, :, None] >= y0) & (y[None, :, None] < y1)
                       & (z[:, None, None] >= z0) & (z[:, None, None] < z1))
        cavity_cells = int(np.count_nonzero(cavity_mask))
        sand_cells = cavity_mask.size - cavity_cells
        if cavity_cells < 1 or sand_cells < 1:
            raise ValueError("The selected grid must contain both cavity and sand cells; adjust cavity size or grid detail.")
        cell_volume = dx * dy * dz
        cavity_volume = cavity_cells * cell_volume
        sand_bulk_volume = sand_cells * cell_volume
        initial_liquid_volume = (moisture_config.dry_bulk_density_kg_m3
                                 * moisture_config.initial_moisture_kg_per_kg_dry_sand
                                 * sand_bulk_volume / 1000.0)
        initial_sand_gas_volume = (moisture_config.porosity * sand_bulk_volume
                                   - initial_liquid_volume)
        if initial_sand_gas_volume <= 0:
            raise ValueError("Initial mobile liquid leaves no gas pore volume in the aggregate sand node.")
        ambient_temp_k = moisture_config.ambient_temperature_c + 273.15
        water_pressure = (moisture_config.ambient_relative_humidity
                          * float(_psat_if97_array(np.asarray(ambient_temp_k))))
        water_fraction = min(0.999999, water_pressure / 101325.0)
        ambient_composition = (1.0 - water_fraction, water_fraction)
        binder_enabled = self.binder_gas_toggle.isChecked()
        binder_reaction = None
        if binder_enabled:
            binder_values = {key: field.value() for key, field in self.binder_fields.items()}
            if any(value <= 0 for value in binder_values.values()):
                raise ValueError("Enter positive, measured/fitted values for binder mass, A, Ea, gas yield, and product molar mass.")
            binder_reaction = BinderReaction(
                name="lumped binder product",
                pre_exponential_s=binder_values["pre_exponential"],
                activation_energy_j_mol=binder_values["activation"] * 1000.0,
                gas_yield_kg_per_kg_binder=binder_values["yield"],
                gas_molar_mass_kg_mol=binder_values["molar_mass"] / 1000.0,
            )
            binder_reaction.validate()
            ambient_composition = (*ambient_composition, 0.0)
        self._active_binder_reaction = binder_reaction
        binder_species = ((GasSpecies("lumped binder product", binder_reaction.gas_molar_mass_kg_mol),)
                          if binder_reaction is not None else ())
        transported_sand_species = (0, 2) if binder_reaction is not None else (0,)
        cavity_temp_k = self.gas_coupling_fields["cavity_gas_temperature_c"].value() + 273.15
        return GasNetworkConfig(
            node_names=("Aggregate mould sand", "Mould cavity"),
            gas_volume_m3_by_node=(initial_sand_gas_volume, cavity_volume),
            initial_temperature_k_by_node=(moisture_config.initial_temperature_c + 273.15,
                                           cavity_temp_k),
            initial_pressure_pa_by_node=(101325.0, 101325.0),
            # Steam inventory is already represented by the heat/steam model.
            # Start the reduced sand node as dry air and pass only dry air on
            # the sand/cavity edge; water vapour crosses via cavity_exchange.
            initial_mole_fractions_by_node=((1.0, 0.0, 0.0) if binder_reaction is not None else (1.0, 0.0),
                                            ambient_composition),
            species=(GasSpecies("dry air", 0.028965),
                     GasSpecies("water vapour", 0.01801528), *binder_species),
            edges=(
                GasFlowEdge("aggregate sand to cavity", 0, 1, conductance_sc,
                            species_transport_indices=transported_sand_species),
                GasFlowEdge("cavity to vent outlet", 1, None, conductance_vent),
            ),
            ambient_pressure_pa=101325.0,
            ambient_temperature_k=ambient_temp_k,
            ambient_mole_fractions=ambient_composition,
            max_time_step_s=self.grid_max_step.value(),
        )

    def _make_richards_config(self, moisture_config):
        values = {key: control.value() for key, control in self.richards_fields.items()}
        config = RichardsGrid3DConfig(
            length_x_m=moisture_config.length_x_m,
            length_y_m=moisture_config.length_y_m,
            length_z_m=moisture_config.length_z_m,
            cells_x=moisture_config.cells_x,
            cells_y=moisture_config.cells_y,
            cells_z=moisture_config.cells_z,
            porosity=moisture_config.porosity,
            residual_water_content=values["residual"],
            van_genuchten_alpha_per_m=values["alpha"],
            van_genuchten_n=values["n"],
            saturated_hydraulic_conductivity_xyz_m_s=(values["kx"], values["ky"], values["kz"]),
            max_time_step_s=self.grid_max_step.value(),
        )
        config.validate()
        return config

    def _run_moisture(self, dimension):
        if not self.boundary_history:
            self.moisture_1d_status.setText("First import a Cast history with at least two timestamps, then select the mould-side series.")
            self.moisture_3d_status.setText("First import a Cast history with at least two timestamps, then select the mould-side series.")
            self._set_page(self.PAGE_CAST)
            return
        if not self.current_sand:
            QMessageBox.warning(self, "Sand properties missing", "Load an Inspire Cast sand reference before running the model.")
            self._set_page(self.PAGE_SAND)
            return
        times, temperatures, source = self.boundary_history
        sand = self.current_sand
        common = {key: spin.value() for key, spin in self.moisture_fields.items()}
        if dimension == 1:
            try:
                config = MoistureColumnConfig(
                    thickness_m=common["thickness"], cell_count=int(common["cells"]),
                    dry_bulk_density_kg_m3=sand["density"], sand_cp_j_kgk=sand["cp"], sand_k_w_mk=sand["k"],
                    porosity=common["porosity"], intrinsic_permeability_m2=common["permeability"],
                    initial_moisture_kg_per_kg_dry_sand=common["water"], initial_temperature_c=common["initial_temp"],
                    ambient_temperature_c=common["ambient_temp"], ambient_relative_humidity=common["humidity"],
                    contact_heat_transfer_w_m2k=common["contact_h"], outside_heat_transfer_w_m2k=common["outside_h"],
                    sand_property_table=sand["property_table"],
                )
                config.validate()
                estimated_steps, estimated_dt = estimate_moisture_column_steps(times, config)
            except (ValueError, TypeError) as exc:
                self.moisture_1d_status.setText(f"Check the model inputs: {exc}")
                return
            if estimated_steps > config.max_steps:
                self.moisture_1d_status.setText(
                    f"This setup needs {estimated_steps:,} implicit time steps; the solver limit is "
                    f"{config.max_steps:,}. Increase the maximum timestep or shorten the imported time range. "
                    "A larger timestep may reduce time accuracy."
                )
                return
            if estimated_steps > 50_000:
                answer = QMessageBox.question(
                    self, "Long run estimate",
                    f"This run needs {estimated_steps:,} implicit time steps at a maximum timestep of "
                    f"{estimated_dt:.3g} s. The run could take a while.\n\nContinue?",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No,
                )
                if answer != QMessageBox.StandardButton.Yes:
                    self.moisture_1d_status.setText(
                        f"Run not started. Estimated minimum: {estimated_steps:,} steps; adjust the cell count or time range if needed."
                    )
                    return
            self._set_busy(True, "Running the 1D moisture model…")
            self._start_worker(lambda: simulate_moisture_column(times, temperatures, config), self._finish_1d, self._fail_1d)
        else:
            try:
                g = {key: control.value() for key, control in self.grid_fields.items()}
                n = self.grid_slider.value()
                cavity = None
                if self.grid_cavity_toggle.isChecked():
                    c = {key: control.value() for key, control in self.cavity_fields.items()}
                    cavity = (c["x0"], c["x1"], c["y0"], c["y1"], c["z0"], c["z1"])
                config = MoistureGrid3DConfig(
                    length_x_m=g["lx"], length_y_m=g["ly"], length_z_m=g["lz"],
                    cells_x=n, cells_y=n, cells_z=n,
                    dry_bulk_density_kg_m3=sand["density"], sand_cp_j_kgk=sand["cp"], sand_k_w_mk=sand["k"],
                    porosity=common["porosity"], intrinsic_permeability_m2=common["permeability"],
                    initial_moisture_kg_per_kg_dry_sand=common["water"], initial_temperature_c=common["initial_temp"],
                    ambient_temperature_c=common["ambient_temp"], ambient_relative_humidity=common["humidity"],
                    hot_face_contact_w_m2k=common["contact_h"], outside_heat_transfer_w_m2k=common["outside_h"],
                    max_time_step_s=self.grid_max_step.value(), max_steps=250000,
                    cavity_bounds_m=cavity, sand_property_table=sand["property_table"],
                )
                config.validate()
                estimated_steps = sum(int(math.ceil(float(interval) / config.max_time_step_s))
                                      for interval in np.diff(times))
                if estimated_steps > config.max_steps:
                    self.moisture_3d_status.setText(
                        f"This run needs about {estimated_steps:,} time steps; the limit is {config.max_steps:,}. "
                        "Increase the maximum timestep or shorten the imported time range."
                    )
                    return
                if estimated_steps > 10000:
                    answer = QMessageBox.question(
                        self, "Long 3D run estimate",
                        f"This 3D run needs about {estimated_steps:,} implicit time steps. "
                        "Sparse solves at each step may take a while. Continue?",
                        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                        QMessageBox.StandardButton.No,
                    )
                    if answer != QMessageBox.StandardButton.Yes:
                        self.moisture_3d_status.setText(
                            f"Run not started. Estimated time steps: {estimated_steps:,}. Adjust the timestep or imported time range."
                        )
                        return
            except (ValueError, TypeError) as exc:
                self.moisture_3d_status.setText(f"Check the model inputs: {exc}")
                return
            coupled_gas = self.gas_coupling_toggle.isChecked()
            include_richards = self.richards_toggle.isChecked()
            gas_config = None
            cavity_temperature_k = None
            max_iterations = 0
            richards_config = None
            try:
                if coupled_gas:
                    gas_config = self._make_coupled_gas_config(config, common)
                    cavity_temperature_k = np.full(
                        len(times), self.gas_coupling_fields["cavity_gas_temperature_c"].value() + 273.15
                    )
                    max_iterations = int(self.gas_coupling_fields["outer_iterations"].value())
                if include_richards:
                    richards_config = self._make_richards_config(config)
            except (ValueError, TypeError) as exc:
                self.moisture_3d_status.setText(f"Check the transport inputs: {exc}")
                return

            def run_3d_pipeline():
                if coupled_gas:
                    heat_result = simulate_coupled_moisture_gas(
                        times, temperatures, config, gas_config, cavity_temperature_k,
                        sand_node_index=0, cavity_node_index=1,
                        water_vapour_species_index=1,
                        max_outer_iterations=max_iterations,
                        binder_reaction=self._active_binder_reaction,
                        binder_total_mass_kg=(self.binder_fields["mass"].value()
                                              if self._active_binder_reaction is not None else 0.0),
                        binder_gas_species_index=(2 if self._active_binder_reaction is not None else None),
                        richards_config=richards_config,
                    )
                else:
                    heat_result = simulate_moisture_grid_3d(
                        times, temperatures, config, richards_config=richards_config,
                    )
                return heat_result

            message = ("Running heat/steam, cavity-pressure and mobile-liquid analyses…"
                       if coupled_gas and include_richards else
                       "Running heat/steam with cavity/vent pressure feedback…"
                       if coupled_gas else
                       "Running heat/steam and mobile-liquid analyses…"
                       if include_richards else "Running the experimental 3D grid…")
            self._set_busy(True, message)
            self._start_worker(run_3d_pipeline, self._finish_3d, self._fail_3d)

    def _set_busy(self, busy, message):
        self.moisture_run_button.setEnabled(not busy)
        self.moisture_3d_button.setEnabled(not busy)
        for label in (self.moisture_1d_status, self.moisture_3d_status):
            label.setText(message if busy else label.text())
        self.statusBar().showMessage(message)
        self.show_toast(message, "info")

    def _start_worker(self, fn, on_success, on_failure=None):
        self.worker = Worker(fn, self)
        self.worker.succeeded.connect(on_success)
        self.worker.failed.connect(on_failure or self._worker_failed)
        self.worker.finished.connect(lambda: self.statusBar().showMessage("Ready"))
        self.worker.start()

    def _finish_1d(self, result):
        self._set_busy(False, "")
        self.result_1d = result
        self._populate_1d_result(result)
        self.result_summary.setText(f"1D research estimate · {len(result.samples)} output points · {result.config.cell_count} cells · water balance residual {result.water_balance_error_kg_m2:.3g} kg/m². Conservation is a bookkeeping check, not proof of physical accuracy.")
        self.result_status.setText(f"Boundary source: {self.boundary_history[2]} · sand reference: {self.sand_combo.currentText()} · review the limitations before use.")
        self._set_page(self.PAGE_RESULTS)
        self._update_progress()
        self.show_toast("Run complete · your history is ready to review")

    def _fail_1d(self, error):
        self._set_busy(False, "")
        self.moisture_1d_status.setText(f"Run stopped: {error}")
        self.show_toast("Run stopped · see the message on the setup page", "error")

    def _finish_3d(self, result):
        self._set_busy(False, "")
        self.result_richards = None
        if isinstance(result, tuple) and len(result) == 2:
            result, self.result_richards = result
        self.result_coupled_gas = result if isinstance(result, CoupledMoistureGasResult) else None
        if self.result_coupled_gas is not None:
            result = self.result_coupled_gas.moisture
        self.result_3d = result
        dataset = dataset_from_moisture_result(result)
        if self.result_richards is not None:
            dataset.fields["richards_volumetric_water_content"] = self.result_richards.volumetric_water_content
            dataset = replace(dataset, checks=dataset.checks + (
                CompatibilityCheck(
                    "Richards liquid-water content", "passed",
                    "Available as a separate isothermal 3D companion calculation; it does not feed back into phase change.",
                ),
            ))
        self._set_gas_dataset(dataset)
        summary = (
            f"3D research estimate\nGrid: {result.grid_shape[2]} × {result.grid_shape[1]} × {result.grid_shape[0]} cells\n"
            f"Saved times: {len(result.times_s)} · internal steps: {result.internal_steps:,}\n"
            f"Water balance residual: {result.water_balance_error_kg:.3g} kg\n"
            f"Energy balance residual: {result.energy_balance_error_j:.3g} J\n\n"
            "These residuals describe bookkeeping for included terms. The thermal-moisture grid is experimental; it does not solve metal flow or casting."
        )
        if self.result_coupled_gas is not None:
            coupled = self.result_coupled_gas
            cavity_node = coupled.cavity_node_index
            max_total_kpa = float(np.max(coupled.gas.pressure_pa[:, cavity_node]) / 1000.0)
            vent_edge = next((i for i, edge in enumerate(coupled.gas.config.edges)
                              if edge.node_j is None and edge.node_i == cavity_node), None)
            water_index = next((i for i, species in enumerate(coupled.gas.config.species)
                                if species.name.lower() in ("water vapour", "water vapor", "steam")), None)
            vented_water_kg = (float(coupled.gas.edge_species_transfer_mol[-1, vent_edge, water_index]
                                     * coupled.gas.config.species[water_index].molar_mass_kg_mol)
                               if vent_edge is not None and water_index is not None else 0.0)
            binder_index = next((i for i, species in enumerate(coupled.gas.config.species)
                                 if "binder" in species.name.lower()), None)
            vented_binder_kg = (float(coupled.gas.edge_species_transfer_mol[-1, vent_edge, binder_index]
                                      * coupled.gas.config.species[binder_index].molar_mass_kg_mol)
                                if vent_edge is not None and binder_index is not None else None)
            summary += (
                f"\n\nCavity pressure loop converged in {coupled.outer_iterations} iterations; "
                f"final pressure mismatch {coupled.pressure_residual_pa:.3g} Pa.\n"
                f"Peak reduced-network cavity pressure: {max_total_kpa:.4g} kPa absolute.\n"
                f"Water vapour discharged through the configured vent: {vented_water_kg:.6g} kg.\n"
                "The gas network has one aggregate sand node and one cavity node. It has no spatial gas-pressure field."
            )
            if vented_binder_kg is not None:
                summary += (f"\nLumped binder product discharged through the configured vent: "
                            f"{vented_binder_kg:.6g} kg. Binder source is a user-fitted, single-reaction estimate.")
            self.result_summary.setText("The 3D heat/steam solve and reduced cavity/vent pressure loop completed. Review the field slices and compatibility report.")
        else:
            self.result_summary.setText("3D run complete. Review its grid and balance checks in the 3D summary tab.")
        if result.richards_coupled:
            summary += (f"\n\nRichards liquid transport is coupled to phase change by sequential steps. "
                        f"Liquid solver steps: {result.richards_internal_steps:,}. "
                        "Liquid sensible-heat advection is omitted.")
            self.result_summary.setText(self.result_summary.text() + " Coupled liquid flow is included in the liquid-water field.")
        self.result_3d_summary.setText(summary)
        self.result_status.setText(f"Boundary source: {self.boundary_history[2]} · sand reference: {self.sand_combo.currentText()} · research estimate only.")
        self.result_tabs.setCurrentIndex(1)
        self._set_page(self.PAGE_RESULTS)
        self._update_progress()
        self.show_toast("3D run complete · summary is ready")

    def _fail_3d(self, error):
        self._set_busy(False, "")
        self.moisture_3d_status.setText(f"Run stopped: {error}")
        self.show_toast("Run stopped · see the message on the setup page", "error")

    def _open_simulation_npz(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Open a saved 3D simulation", "",
            "NumPy simulation archives (*.npz);;All files (*.*)",
        )
        if not path:
            return
        for row in self.gas_check_rows.values():
            self.gas_compatibility_table.item(row, 1).setText("Waiting")
            self.gas_compatibility_table.item(row, 2).setText("Not checked")
        self.gas_compatibility_status.setText(f"Checking fields in {Path(path).name}…")
        self.simulation_loader = SimulationLoadWorker(path, self)
        self.simulation_loader.check_changed.connect(self._show_simulation_check_progress)
        self.simulation_loader.succeeded.connect(self._simulation_loaded)
        self.simulation_loader.failed.connect(self._simulation_load_failed)
        self.simulation_loader.start()

    def _show_simulation_check_progress(self, name: str, status: str):
        row = self.gas_check_rows.get(name)
        if row is not None:
            self.gas_compatibility_table.item(row, 1).setText(
                "Checking…" if status == "checking" else status.replace("_", " ").title()
            )
            self.gas_compatibility_table.item(row, 2).setText(
                "Reading and validating this field…" if status == "checking" else "Check finished."
            )

    def _simulation_loaded(self, dataset: SimulationDataset):
        self._set_gas_dataset(dataset)
        self.gas_compatibility_status.setText(
            f"Checked {Path(dataset.path).name}: {dataset.grid_shape[2]} × {dataset.grid_shape[1]} × "
            f"{dataset.grid_shape[0]} cells, {len(dataset.times_s)} time samples. "
            "Only fields confirmed in this file are available to plot."
        )
        self.result_tabs.setCurrentIndex(2)
        self.show_toast("Simulation fields checked")

    def _simulation_load_failed(self, message: str):
        self.gas_compatibility_status.setText(f"Could not use this simulation file: {message}")
        row = self.gas_check_rows["Simulation metadata"]
        self.gas_compatibility_table.item(row, 1).setText("Failed")
        self.gas_compatibility_table.item(row, 2).setText(message)
        self.show_toast("Simulation file could not be read", "error")

    def _set_gas_dataset(self, dataset: SimulationDataset):
        self.gas_dataset = dataset
        for row in self.gas_check_rows.values():
            self.gas_compatibility_table.item(row, 1).setText("Unavailable")
            self.gas_compatibility_table.item(row, 2).setText("Not present in this result.")
        aliases = {"Steam inventory": "Steam inventory density"}
        for check in dataset.checks:
            name = aliases.get(check.name, check.name)
            row = self.gas_check_rows.get(name)
            if row is None:
                continue
            label = {"passed": "Passed", "warning": "Warning", "unavailable": "Unavailable",
                     "failed": "Failed", "checking": "Checking…"}.get(check.status, check.status.title())
            self.gas_compatibility_table.item(row, 1).setText(label)
            self.gas_compatibility_table.item(row, 2).setText(check.detail)
        self.gas_slice_view.set_dataset(dataset)

    def _save_current_simulation(self):
        if self.result_3d is None:
            self.show_toast("Run the 3D heat/steam model first", "warn")
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "Save 3D simulation fields", "foundry_3d_fields.npz",
            "NumPy simulation archives (*.npz)",
        )
        if not path:
            return
        if not path.lower().endswith(".npz"):
            path += ".npz"
        try:
            extras = ({"richards_volumetric_water_content": self.result_richards.volumetric_water_content}
                      if self.result_richards is not None else None)
            save_moisture_result_npz(self.result_3d, path, extra_fields=extras)
        except (OSError, ValueError, TypeError) as exc:
            self.gas_compatibility_status.setText(f"Could not save the simulation fields: {exc}")
            self.show_toast("Save failed", "error")
            return
        self.gas_compatibility_status.setText(f"Saved portable 3D field archive: {path}")
        self.show_toast("3D simulation fields saved")

    def _worker_failed(self, error):
        self.show_toast(error, "error")

    def _populate_1d_result(self, result):
        samples = result.samples
        self.result_1d_table.setRowCount(len(samples))
        for row, sample in enumerate(samples):
            import numpy as np
            hot_face = float(np.interp(sample.time_s, self.boundary_history[0], self.boundary_history[1]))
            vals = (sample.time_s, hot_face, sample.temperature_c,
                    sample.liquid_water_kg_m3, sample.vapour_water_kg_m3,
                    sample.local_condensation_kg_m3_s, sample.vented_net_water_kg_m2_s)
            for col, value in enumerate(vals):
                item = QTableWidgetItem(f"{value:.6g}")
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                self.result_1d_table.setItem(row, col, item)

    def _export_result(self):
        if self.result_tabs.currentIndex() == 0 and self.result_1d is not None:
            path, _ = QFileDialog.getSaveFileName(self, "Save 1D model history", "moisture_history_1d.csv", "CSV files (*.csv)")
            if not path:
                return
            with open(path, "w", newline="", encoding="utf-8") as stream:
                writer = csv.writer(stream)
                writer.writerow(("time_s", "x_m", "temperature_c", "liquid_water_kg_m3", "vapour_water_kg_m3", "vapour_partial_pressure_pa", "evaporation_kg_m3_s", "condensation_kg_m3_s", "vented_net_water_kg_m2_s", "cumulative_vented_net_water_kg_m2"))
                writer.writerows((s.time_s, s.x_m, s.temperature_c, s.liquid_water_kg_m3, s.vapour_water_kg_m3,
                                  s.vapour_partial_pressure_pa, s.local_evaporation_kg_m3_s, s.local_condensation_kg_m3_s,
                                  s.vented_net_water_kg_m2_s, s.cumulative_vented_net_water_kg_m2) for s in self.result_1d.samples)
            self.show_toast("CSV saved")
        elif self.result_3d is not None:
            path, _ = QFileDialog.getSaveFileName(self, "Save 3D field", "moisture_field_3d.npz", "NumPy archive (*.npz)")
            if not path:
                return
            if not path.lower().endswith(".npz"):
                path += ".npz"
            extras = ({"richards_volumetric_water_content": self.result_richards.volumetric_water_content}
                      if self.result_richards is not None else None)
            save_moisture_result_npz(self.result_3d, path, extra_fields=extras)
            self.show_toast("3D field archive saved")
        else:
            self.show_toast("Run a model before exporting", "warn")

    def show_toast(self, text, kind="ok"):
        self.toast.setText(text)
        self.toast.setProperty("kind", kind)
        self.toast.setVisible(True)
        self.toast.style().unpolish(self.toast)
        self.toast.style().polish(self.toast)
        self.toast_timer.start(2600)

    def _apply_style(self):
        self.setStyleSheet(f"""
            QWidget {{ background: {COLORS['bg']}; color: {COLORS['ink']}; font-family: 'Segoe UI'; font-size: 10.5pt; }}
            QLabel {{ background: transparent; }}
            #Sidebar {{ background: {COLORS['teal_dark']}; }}
            #Brand {{ color: white; font-size: 17pt; font-weight: 800; letter-spacing: 1px; padding: 4px 3px; }}
            #SidebarHint {{ color: #D5E9E5; font-size: 9pt; padding: 10px 5px; }}
            #NavButton {{ text-align: left; padding: 12px 13px; color: #E5F2EF; background: transparent; border: 1px solid transparent; border-radius: 12px; font-weight: 600; }}
            #NavButton:hover {{ background: #1A6862; border-color: #D9A72E; }}
            #NavButton:checked {{ background: #E9F5F1; color: #0B514D; border-color: #D9A72E; }}
            #Topbar {{ background: {COLORS['paper']}; border-bottom: 1px solid {COLORS['line']}; }}
            #Breadcrumb {{ font-size: 9pt; letter-spacing: 1.1px; color: {COLORS['muted']}; font-weight: 700; }}
            #ProgressLabel {{ color: {COLORS['muted']}; font-size: 9pt; }}
            QProgressBar {{ background: #E7EFEC; border: 0; border-radius: 5px; height: 9px; }}
            QProgressBar::chunk {{ background: {COLORS['gold']}; border-radius: 5px; }}
            #PageTitle {{ font-size: 25pt; font-weight: 750; }}
            #PageIntro {{ font-size: 11.5pt; color: {COLORS['muted']}; }}
            #Hero {{ background: #0F605A; border: 0; border-radius: 20px; }}
            #Hero QLabel {{ color: white; background: transparent; }}
            #Hero #StepTitle {{ color: {COLORS['ink']}; }}
            #Hero #Hint {{ color: {COLORS['muted']}; }}
            #Kicker {{ color: #F2D583; font-size: 9pt; font-weight: 750; letter-spacing: 1.2px; }}
            #HeroTitle {{ font-size: 23pt; font-weight: 750; }}
            #HeroIntro {{ font-size: 11pt; color: #E5F2EF; }}
            #Card {{ background: {COLORS['paper']}; border: 1px solid {COLORS['line']}; border-radius: 16px; }}
            #DropZone {{ background: #F7FBFA; border: 2px dashed #8EB8AE; border-radius: 14px; }}
            #DropZone[dragging="true"] {{ background: {COLORS['mint']}; border: 2px solid {COLORS['gold']}; }}
            #DropTitle {{ color: {COLORS['teal_dark']}; font-size: 11pt; font-weight: 700; }}
            #StepCard {{ background: #F8FBFA; border: 1px solid #B8D2CC; border-radius: 14px; }}
            #StepNumber {{ color: {COLORS['teal']}; background: {COLORS['mint']}; border-radius: 16px; padding: 5px 9px; font-size: 12pt; font-weight: 800; max-width: 36px; }}
            #StepNumber[complete="true"] {{ color: #FFFFFF; background: {COLORS['teal']}; }}
            #StepTitle {{ font-size: 12pt; font-weight: 700; }}
            #SectionTitle {{ font-size: 13pt; font-weight: 700; }}
            #FieldLabel {{ font-size: 9.5pt; font-weight: 650; }}
            #Hint {{ color: {COLORS['muted']}; font-size: 9pt; }}
            #Body {{ font-size: 10.5pt; }}
            #Metric {{ color: {COLORS['teal_dark']}; font-size: 18pt; font-weight: 750; }}
            #Status {{ background: {COLORS['blue']}; padding: 10px 12px; border-radius: 10px; color: {COLORS['ink']}; }}
            #Status[kind="ok"] {{ background: {COLORS['mint']}; }}
            #Status[kind="warn"] {{ background: {COLORS['amber']}; }}
            #Status[kind="error"] {{ background: #FBEAE7; color: {COLORS['red']}; }}
            #Toast {{ margin: 8px 20px; padding: 10px 14px; border-radius: 10px; background: {COLORS['mint']}; font-weight: 650; }}
            #Toast[kind="warn"] {{ background: {COLORS['amber']}; }}
            #Toast[kind="error"] {{ background: #FBEAE7; color: {COLORS['red']}; }}
            #ResultSummary {{ background: {COLORS['mint']}; padding: 18px; border-radius: 14px; font-size: 12pt; font-weight: 650; }}
            QLineEdit, QComboBox, QDoubleSpinBox, QSpinBox {{ background: white; border: 1px solid #C4D4D0; border-radius: 8px; padding: 8px 9px; min-height: 22px; selection-background-color: {COLORS['teal']}; }}
            QLineEdit:focus, QComboBox:focus, QDoubleSpinBox:focus, QSpinBox:focus {{ border: 2px solid {COLORS['teal']}; padding: 7px 8px; }}
            QCheckBox {{ spacing: 9px; }}
            QCheckBox::indicator {{ width: 18px; height: 18px; }}
            QSlider::groove:horizontal {{ background: #D6E4E0; height: 7px; border-radius: 3px; }}
            QSlider::handle:horizontal {{ background: {COLORS['teal']}; border: 2px solid white; width: 19px; height: 19px; margin: -7px 0; border-radius: 10px; }}
            QSlider::handle:horizontal:hover {{ background: {COLORS['gold']}; }}
            QTableWidget {{ background: white; border: 1px solid {COLORS['line']}; border-radius: 10px; gridline-color: #E9EFED; }}
            QHeaderView::section {{ background: #EFF5F3; border: 0; border-bottom: 1px solid {COLORS['line']}; padding: 9px; font-weight: 700; }}
            QTabBar::tab {{ padding: 10px 18px; margin-right: 4px; background: #E7EFEC; border-radius: 9px; }}
            QTabBar::tab:selected {{ background: {COLORS['teal']}; color: white; }}
            QScrollArea {{ border: 0; }}
            QStatusBar {{ background: white; color: {COLORS['muted']}; }}
        """)


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("Foundry Analysis Workbench")
    app.setOrganizationName("Foundry Workbench")
    window = Workbench()
    window._apply_style()
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
