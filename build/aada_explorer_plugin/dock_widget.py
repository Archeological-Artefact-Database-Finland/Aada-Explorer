"""
qgis_plugin.dock_widget
==========================

The AADA Explorer dock widget.

LAYOUT
-------
A sticky header (data status, ⓘ overview help, "Clear all") sits OUTSIDE
the scroll area, so it stays visible however far the panel is scrolled.
Below it, four QgsCollapsibleGroupBox sections, all expanded by default
(QGIS remembers each user's collapsed/expanded choice between sessions):

  Search         text box (Enter or the magnifier runs it, ✕ clears and
                 re-runs) + checkable dropdown of searched fields + ⓘ syntax
  Filters        category, area (QGIS-style tool buttons), period timeline
                 (one row per era, fits the panel width; era names clickable)
  Results        live preview (double-click = details/photos),
                 "Add results to map"
  Browse a site  site artefact table + ⓘ how-to

Category/area/period changes re-run the query immediately. Text search
runs only on Enter / magnifier / ✕, so half-typed text never triggers a
search over the whole dataset.

Widgets come from qgis.gui (QgsCollapsibleGroupBox, QgsCheckableComboBox,
QgsFilterLineEdit) and icons from the running QGIS theme, so the panel
matches QGIS 3.30+ and 4.x, including dark themes, with no bundled icons.

AREA FILTER
------------
Three checkable tool buttons in an exclusive group: current map view,
selected polygon features, no area filter. The checked button always
shows the filter actually in effect: if an action fails, the previously
active button is re-checked (its filter stays active, and the status text
says so). Clicking an already-checked button re-runs it, e.g. after
changing the polygon selection. Selected polygons in ANY CRS are
transformed to the working CRS.

DROPDOWNS IGNORE THE MOUSE WHEEL
-----------------------------------
Category and search-field dropdowns ignore wheel events, so scrolling the
panel over them scrolls the panel instead of silently changing a filter.

DATA SOURCE RESOLUTION
-------------------------
Prefers a bundled data/master_data.csv (runtime GeoPackage cached under
the QGIS profile), falls back to DEV_FALLBACK_GPKG_PATH. Photo browsing
needs data/photo_manifest.json; without it, artefact details still work.

PHOTO / SITE BROWSING
------------------------
Double-clicking a results row opens PhotoCarouselDialog. "View artefacts
for selected site" accepts one or more selected points as long as they
share one Site id, and lists EVERY artefact at that site. Dialogs are
deleted on close (WA_DeleteOnClose), so browsing hundreds of finds does
not accumulate hidden dialogs and photos in memory.
"""

import os
from html import escape as _html_escape

from qgis.PyQt.QtCore import QFile, Qt
from qgis.PyQt.QtGui import QIcon
from qgis.PyQt.QtWidgets import (
    QButtonGroup, QComboBox, QDockWidget, QFormLayout, QFrame, QHBoxLayout,
    QLabel, QLineEdit, QListWidget, QPushButton, QScrollArea, QSizePolicy,
    QToolButton, QToolTip, QVBoxLayout, QWidget,
)
from qgis.core import Qgis, QgsApplication, QgsProject
from qgis.gui import QgsCheckableComboBox, QgsCollapsibleGroupBox, QgsFilterLineEdit

from .timeline_widget import PeriodTimelineWidget
from .photo_carousel import PhotoCarouselDialog, DETAIL_FIELDS
from .site_artefact_browser import SiteArtefactListDialog


# --- Help texts (shown behind ⓘ buttons) -----------------------------------
OVERVIEW_HELP_TEXT = (
    "Search, Category, Area and Period combine: a find must match all of them.\n"
    "Search runs when you press Enter or click the magnifier; the other filters "
    "apply immediately.\n"
    "Period: marker size shows how many finds match your other filters. Click a "
    "marker to filter by it, Shift+click to select a range, click an era name "
    "(Stone / Bronze / Iron) to select the whole era.\n"
    "Results: double-click a row to see its details and photos. 'Add results to "
    "map' creates a new point layer.\n"
    "Click a section title to collapse or expand it."
)

SEARCH_HELP_TEXT = (
    "Search matches partial text, case-insensitively by default (e.g. 'Axe' "
    "matches 'axe'). Combine terms with AND / OR, use parentheses to group them "
    "(e.g. 'axe AND (bronze OR iron)'), \"quote text\" for an exact "
    "case-sensitive match, and * as a wildcard (e.g. 'kirv*es').\n"
    "A museum number like 'KM 6746_3' or just '6746' searches Collection / Main "
    "number / Subnumber directly, whichever fields are selected."
)

VIEW_ARTEFACTS_HELP_TEXT = (
    "To browse every artefact found at one site:\n"
    "1. Click 'Add results to map' so the finds are on the map.\n"
    "2. Click that layer in the Layers panel to make it the active layer.\n"
    "3. With a QGIS selection tool, select one or more points at the site. "
    "Selecting several points from the same site is fine.\n"
    "4. Click 'View artefacts for selected site'.\n\n"
    "The table lists every artefact recorded at that site, not only those that "
    "matched your search. Click a column header to sort, type in the filter box "
    "to narrow the rows, double-click a row to see its details and photos, and "
    "use 'Export to CSV' to save the rows currently shown."
)

# --- Config: dataset resolution -------------------------------------------
PLUGIN_DIR = os.path.dirname(__file__)
BUNDLED_CSV_PATH = os.path.join(PLUGIN_DIR, "data", "master_data.csv")
BUNDLED_PHOTO_MANIFEST_PATH = os.path.join(PLUGIN_DIR, "data", "photo_manifest.json")
DEV_FALLBACK_GPKG_PATH = os.path.expanduser("~/Documents/gisaada/data/aada_runtime.gpkg")
GPKG_LAYER_NAME = "aada_master"

ALL_CATEGORIES_LABEL = "All categories"
PREVIEW_COLUMNS = ["Site id", "Site name", "Category", "Type", "Municipality"]
PREVIEW_LIMIT = 200

# Short labels drawn under timeline markers (full names stay in tooltips).
PERIOD_SHORT_LABELS = {
    "Mon1": "M1", "Mon2": "M2", "Mon3": "M3", "Mon4": "M4", "Mon5": "M5", "Mon6": "M6",
    "Preroman IA": "PRIA", "Early Roman IA": "ERIA", "Late Roman IA": "LRIA",
    "Migration period": "Mig", "Merovingian period": "Mer", "Viking period": "Vik",
    "Crusade period": "Cru", "1100-1300": "1100", "1400-1500": "1400",
}

# --- Area filter buttons: (mode, icon candidates, fallback text, tooltip) ---
AREA_NONE, AREA_VIEW, AREA_SELECTED = "none", "view", "selected"
AREA_BUTTONS = [
    (AREA_VIEW, ("/mActionZoomFullExtent.svg", "/mActionPan.svg"), "View",
     "Filter to the current map view"),
    (AREA_SELECTED, ("/mActionSelectPolygon.svg", "/mActionSelectRectangle.svg"), "Selected",
     "Filter to the selected polygon feature(s) of the active layer (any CRS)"),
    (AREA_NONE, ("/mActionDeselectAll.svg", "/mActionDeselectActiveLayer.svg"), "None",
     "No area filter"),
]

BUTTON_TEXT_FOLLOWS_PALETTE_STYLESHEET = (
    "QPushButton, QToolButton { color: palette(button-text); }"
)
PANEL_MIN_WIDTH = 240
PANEL_MIN_HEIGHT = 200


# ---------------------------------------------------------------------------
# Small widget helpers
# ---------------------------------------------------------------------------

class _NoWheelMixin:
    """Ignore wheel events so they scroll the panel, not the dropdown."""
    def wheelEvent(self, event):
        event.ignore()


class NoWheelComboBox(_NoWheelMixin, QComboBox):
    pass


class NoWheelCheckableComboBox(_NoWheelMixin, QgsCheckableComboBox):
    pass


def _theme_icon(*names) -> QIcon:
    """First icon from the running QGIS theme that exists; QIcon() if none do
    (icon names differ slightly between QGIS versions)."""
    for name in names:
        if QFile.exists(QgsApplication.iconPath(name)):
            return QgsApplication.getThemeIcon(name)
    return QIcon()


def _help_button(text: str) -> QToolButton:
    """ⓘ button: shows `text` on hover AND on click (tooltips are fiddly on
    touchpads). Wrapped in <p> so Qt word-wraps it."""
    html = "<p>" + _html_escape(text).replace("\n", "<br>") + "</p>"
    button = QToolButton()
    icon = _theme_icon("/mActionHelpContents.svg", "/mActionHelpAbout.svg")
    if icon.isNull():
        button.setText("ⓘ")
    else:
        button.setIcon(icon)
    button.setAutoRaise(True)
    button.setToolTip(html)
    button.clicked.connect(lambda checked=False: QToolTip.showText(
        button.mapToGlobal(button.rect().bottomLeft()), html, button))
    return button


def _section(title: str, object_name: str):
    """Collapsible section whose expanded/collapsed state QGIS remembers."""
    box = QgsCollapsibleGroupBox(title)
    box.setObjectName(object_name)
    box.setSettingGroup("aada_explorer")
    box.setSaveCollapsedState(True)
    layout = QVBoxLayout()
    box.setLayout(layout)
    return box, layout


def _compact_combo(combo):
    """Don't let long item text widen the whole dock."""
    combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    combo.setMinimumContentsLength(10)
    return combo


# ---------------------------------------------------------------------------
# Row -> artefact dict helpers (unchanged)
# ---------------------------------------------------------------------------

def _is_flag_true(value) -> bool:
    """NaN/None-safe, format-tolerant boolean check for a period-flag column."""
    if value is None:
        return False
    try:
        if value != value:  # NaN
            return False
    except Exception:
        pass
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    return str(value).strip().lower() in ("true", "1", "1.0", "yes", "x")


def _derive_sub_period_label(row) -> str:
    """Every flagged PERIOD_ORDER period (with its date range), or the same
    Phase/Ajoitusperuste fallback get_period_density() uses."""
    from aada_explorer.temporal import PERIOD_ORDER, PHASE_LABELS, PERIOD_TIMES

    flagged = [period for period in PERIOD_ORDER if _is_flag_true(row.get(period))]
    if flagged:
        return ", ".join(PERIOD_TIMES.get(period, period) for period in flagged)

    phase_code = row.get("Phase")
    phase_label = PHASE_LABELS.get(phase_code, phase_code or "Unknown phase")
    ajoitusperuste = row.get("Ajoitusperuste")
    if ajoitusperuste is not None:
        text = str(ajoitusperuste).strip()
        if text and text.lower() != "nan":
            return f"{phase_label} — {text}"
    return f"{phase_label} (unspecified)"


def _row_to_artefact_dict(row):
    raw_photo_id = row.get("photo_id")
    photo_id = "" if raw_photo_id is None else str(raw_photo_id).strip()
    if photo_id.lower() == "nan":
        photo_id = ""

    # DETAIL_FIELDS first, so the explicit/derived keys below always win
    # ("Sub-period" is derived, not a real column).
    artefact = {field_name: row.get(field_name) for field_name in DETAIL_FIELDS}
    artefact.update({
        "Site name": row.get("Site name"),
        "Phase": row.get("Phase"),
        "Sub-period": _derive_sub_period_label(row),
        "Category": row.get("Category"),
        "Type": row.get("Type"),
        "Subtype": row.get("Subtype"),
        "photo_id": photo_id,
    })
    return artefact


# ---------------------------------------------------------------------------
# Dock widget
# ---------------------------------------------------------------------------

class AadaExplorerDockWidget(QDockWidget):

    def __init__(self, parent=None):
        super().__init__("AADA Explorer", parent)
        self.setAllowedAreas(Qt.DockWidgetArea.LeftDockWidgetArea | Qt.DockWidgetArea.RightDockWidgetArea)

        self.provider = None
        self.category_options = [ALL_CATEGORIES_LABEL]
        self.selected_periods = []
        self.selected_area = None          # shapely Polygon/MultiPolygon, or None
        self._area_mode = AREA_NONE
        self.current_display_fields = []
        self.current_result = None
        self.photo_manifest = {}
        self._results_list_artefacts = []

        self._load_provider()
        self._load_photo_manifest()

        from aada_explorer.query import SEARCHABLE_FIELD_OPTIONS, DEFAULT_SEARCH_FIELDS
        from aada_explorer.temporal import ERA_ORDER, PERIOD_TIMES, get_periods_for_era

        # ================= Sticky header (outside the scroll area) =========
        self.status_label = QLabel(self._status_short)
        self.status_label.setToolTip(self._status_text)
        self.status_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)

        self.clear_all_button = QPushButton("Clear all")
        self.clear_all_button.setToolTip("Reset search, category, area and period filters")

        header = QHBoxLayout()
        header.addWidget(self.status_label, 1)
        header.addWidget(_help_button(OVERVIEW_HELP_TEXT))
        header.addWidget(self.clear_all_button)

        # ================= Search ==========================================
        search_box, search_layout = _section("Search", "aadaSearchSection")

        self.search_box = QgsFilterLineEdit()
        self.search_box.setShowClearButton(True)
        self.search_box.setPlaceholderText("Type and press Enter, e.g. kirves, comb ware, KM 6746")
        search_row = QHBoxLayout()
        search_row.addWidget(self.search_box, 1)
        search_icon = _theme_icon("/search.svg", "/mActionFilter2.svg")
        if search_icon.isNull():
            search_trigger = QToolButton()
            search_trigger.setText("Search")
            search_trigger.clicked.connect(self._on_search_or_category_changed)
            search_row.addWidget(search_trigger)
        else:
            search_action = self.search_box.addAction(
                search_icon, QLineEdit.ActionPosition.TrailingPosition)
            search_action.setToolTip("Search")
            search_action.triggered.connect(self._on_search_or_category_changed)
        search_layout.addLayout(search_row)

        self.search_feedback_label = QLabel("")
        self.search_feedback_label.setWordWrap(True)
        search_layout.addWidget(self.search_feedback_label)

        fields_row = QHBoxLayout()
        fields_row.addWidget(QLabel("Fields:"))
        self.search_fields_combo = _compact_combo(NoWheelCheckableComboBox())
        self.search_fields_combo.addItems(SEARCHABLE_FIELD_OPTIONS)
        self.search_fields_combo.setCheckedItems(list(DEFAULT_SEARCH_FIELDS))
        self.search_fields_combo.setDefaultText("No fields selected")
        self.search_fields_combo.setToolTip("Columns searched for plain-text terms")
        fields_row.addWidget(self.search_fields_combo, 1)
        fields_row.addWidget(_help_button(SEARCH_HELP_TEXT))
        search_layout.addLayout(fields_row)

        # ================= Filters =========================================
        filters_box, filters_layout = _section("Filters", "aadaFiltersSection")
        form = QFormLayout()

        self.category_selector = _compact_combo(NoWheelComboBox())
        self.category_selector.addItems(self.category_options)
        form.addRow("Category", self.category_selector)

        area_row = QHBoxLayout()
        self.area_button_group = QButtonGroup(self)
        self.area_button_group.setExclusive(True)
        self.area_buttons = {}
        for mode, icon_names, fallback_text, tooltip in AREA_BUTTONS:
            button = QToolButton()
            icon = _theme_icon(*icon_names)
            if icon.isNull():
                button.setText(fallback_text)
            else:
                button.setIcon(icon)
            button.setToolTip(tooltip)
            button.setCheckable(True)
            button.setAutoRaise(True)
            button.clicked.connect(lambda checked=False, m=mode: self._on_area_button_clicked(m))
            self.area_button_group.addButton(button)
            self.area_buttons[mode] = button
            area_row.addWidget(button)
        self.area_buttons[AREA_NONE].setChecked(True)
        area_row.addStretch()
        form.addRow("Area", area_row)

        self.area_status_label = QLabel("No area filter.")
        self.area_status_label.setWordWrap(True)
        form.addRow(self.area_status_label)
        filters_layout.addLayout(form)

        filters_layout.addWidget(QLabel("Period (marker size = matching finds):"))
        self.timeline = PeriodTimelineWidget(
            [(era, get_periods_for_era(era)) for era in ERA_ORDER],
            short_labels=PERIOD_SHORT_LABELS, descriptions=PERIOD_TIMES)
        filters_layout.addWidget(self.timeline)

        clear_period_row = QHBoxLayout()
        clear_period_row.addStretch()
        self.clear_timeline_button = QToolButton()
        self.clear_timeline_button.setText("Clear periods")
        self.clear_timeline_button.setAutoRaise(True)
        clear_period_row.addWidget(self.clear_timeline_button)
        filters_layout.addLayout(clear_period_row)

        # ================= Results =========================================
        self.results_box, results_layout = _section("Results", "aadaResultsSection")

        self.results_count_label = QLabel("")
        self.results_count_label.setWordWrap(True)
        results_layout.addWidget(self.results_count_label)

        self.results_list = QListWidget()
        self.results_list.setMinimumHeight(160)
        self.results_list.setToolTip("Double-click a row (or select it and press Enter) "
                                     "to see its details and photos.")
        results_layout.addWidget(self.results_list)

        self.fetch_button = QPushButton("Add results to map")
        results_layout.addWidget(self.fetch_button)
        self.fetch_status_label = QLabel("")
        self.fetch_status_label.setWordWrap(True)
        results_layout.addWidget(self.fetch_status_label)

        # ================= Browse a site ===================================
        browse_box, browse_layout = _section("Browse a site", "aadaBrowseSection")
        browse_row = QHBoxLayout()
        self.view_photos_button = QPushButton("View artefacts for selected site")
        browse_row.addWidget(self.view_photos_button, 1)
        browse_row.addWidget(_help_button(VIEW_ARTEFACTS_HELP_TEXT))
        browse_layout.addLayout(browse_row)

        self.photos_status_label = QLabel(self._photo_status_text)
        self.photos_status_label.setWordWrap(True)
        browse_layout.addWidget(self.photos_status_label)

        data_available = self.provider is not None
        self.view_photos_button.setEnabled(data_available)
        self.view_photos_button.setToolTip(
            "Select one or more points at a site on the added map layer, then click "
            "to list every artefact found at that site." if data_available
            else "No dataset loaded.")

        # ================= Assemble: header + scrollable sections ==========
        content = QWidget()
        content_layout = QVBoxLayout(content)
        for box in (search_box, filters_box, self.results_box, browse_box):
            content_layout.addWidget(box)
        content_layout.addStretch()

        outer_scroll = QScrollArea()
        outer_scroll.setWidget(content)
        outer_scroll.setWidgetResizable(True)
        outer_scroll.setFrameShape(QFrame.Shape.NoFrame)
        outer_scroll.setMinimumHeight(PANEL_MIN_HEIGHT)

        root = QWidget()
        root_layout = QVBoxLayout(root)
        root_layout.setContentsMargins(4, 4, 4, 0)
        root_layout.addLayout(header)
        root_layout.addWidget(outer_scroll, 1)
        root.setMinimumWidth(PANEL_MIN_WIDTH)
        root.setStyleSheet(BUTTON_TEXT_FOLLOWS_PALETTE_STYLESHEET)
        self.content = root   # kept for introspection/testing
        self.setWidget(root)

        # ================= Wiring ==========================================
        self.search_box.returnPressed.connect(self._on_search_or_category_changed)
        self.search_box.cleared.connect(self._on_search_or_category_changed)
        self.search_fields_combo.checkedItemsChanged.connect(
            lambda items: self._on_search_or_category_changed())
        self.category_selector.currentTextChanged.connect(self._on_category_changed)
        self.timeline.periodSelectionChanged.connect(self._on_period_selection_changed)
        self.clear_timeline_button.clicked.connect(
            lambda checked=False: self.timeline.clear_selection())
        self.clear_all_button.clicked.connect(self.clear_all_filters)
        self.fetch_button.clicked.connect(self.fetch_to_map_layer)
        self.view_photos_button.clicked.connect(self._on_view_photos_clicked)
        self.results_list.itemActivated.connect(self._on_result_item_activated)

        # Initial display fields, timeline density and an unfiltered query.
        self._on_category_changed(self.category_selector.currentText())

    # ------------------------------------------------------------------
    # Data source setup
    # ------------------------------------------------------------------

    def _load_provider(self):
        from aada_explorer.category_fields import CATEGORY_FIELD_MAP

        gpkg_path, status_prefix = self._resolve_runtime_gpkg_path()
        if gpkg_path is None:
            self.provider = None
            self.category_options = [ALL_CATEGORIES_LABEL] + sorted(CATEGORY_FIELD_MAP.keys())
            self._status_text = status_prefix
            self._status_short = "No dataset loaded (hover for details)"
            return

        try:
            from aada_explorer import LocalCsvProvider
            self.provider = LocalCsvProvider(gpkg_path, layer_name=GPKG_LAYER_NAME)
            real_categories = sorted(self.provider.data["Category"].dropna().unique().tolist())
            self.category_options = [ALL_CATEGORIES_LABEL] + real_categories
            n = len(self.provider.data)
            self._status_text = f"{status_prefix}\nLoaded {n} rows."
            self._status_short = f"{n} artefacts loaded"
        except Exception as exc:
            self.provider = None
            self.category_options = [ALL_CATEGORIES_LABEL] + sorted(CATEGORY_FIELD_MAP.keys())
            self._status_text = f"Failed to load runtime data:\n{exc}"
            self._status_short = "Failed to load data (hover for details)"

    def _resolve_runtime_gpkg_path(self):
        if os.path.isfile(BUNDLED_CSV_PATH):
            try:
                from aada_explorer.runtime_cache import get_or_build_runtime_geopackage

                cache_dir = os.path.join(QgsApplication.qgisSettingsDirPath(), "aada_explorer_cache")
                gpkg_path = get_or_build_runtime_geopackage(
                    BUNDLED_CSV_PATH, cache_dir, layer_name=GPKG_LAYER_NAME, on_missing="drop")
                return str(gpkg_path), f"Using bundled dataset (cached at:\n{gpkg_path})"
            except Exception as exc:
                return None, f"Failed to build runtime data from bundled CSV:\n{exc}"

        if os.path.isfile(DEV_FALLBACK_GPKG_PATH):
            return (DEV_FALLBACK_GPKG_PATH,
                    f"[DEV MODE] No bundled data/master_data.csv found -- using "
                    f"fallback GeoPackage at:\n{DEV_FALLBACK_GPKG_PATH}")

        return None, (
            "No dataset found.\n\n"
            f"Expected bundled CSV at:\n{BUNDLED_CSV_PATH}\n"
            f"or dev fallback GeoPackage at:\n{DEV_FALLBACK_GPKG_PATH}\n\n"
            "Run build_plugin_zip.py or build a dev GeoPackage via the notebook workflow.")

    def _load_photo_manifest(self):
        from aada_explorer.photos import load_photo_manifest

        if not os.path.isfile(BUNDLED_PHOTO_MANIFEST_PATH):
            self.photo_manifest = {}
            self._photo_status_text = "Photos unavailable (no photo index bundled)."
            return
        try:
            self.photo_manifest = load_photo_manifest(BUNDLED_PHOTO_MANIFEST_PATH)
            self._photo_status_text = (
                f"Photos available for {len(self.photo_manifest)} artefact(s) "
                f"({self.photo_manifest.photo_count} photos).")
        except Exception as exc:
            self.photo_manifest = {}
            self._photo_status_text = f"Failed to load photo index:\n{exc}"

    # ------------------------------------------------------------------
    # Search / category
    # ------------------------------------------------------------------

    def _current_search_fields(self):
        return list(self.search_fields_combo.checkedItems())

    def _on_category_changed(self, category_text):
        from aada_explorer.category_fields import BASE_FIELDS, get_display_fields_for_category

        fields = BASE_FIELDS if category_text == ALL_CATEGORIES_LABEL \
            else get_display_fields_for_category(category_text)
        self.current_display_fields = list(fields)
        self._on_search_or_category_changed()

    def _on_search_or_category_changed(self):
        self._refresh_timeline_density()
        self.run_query()

    # ------------------------------------------------------------------
    # Timeline
    # ------------------------------------------------------------------

    def _current_filtered_data_excluding_periods(self):
        from aada_explorer.query import query as combined_query, QuerySyntaxError

        text = self.search_box.text().strip()
        category = self.category_selector.currentText()
        try:
            return combined_query(
                self.provider.data,
                text=text if text else None,
                categories=None if category == ALL_CATEGORIES_LABEL else category,
                area=self.selected_area,
                search_fields=self._current_search_fields(),
            )
        except QuerySyntaxError:
            # run_query() reports the error; the timeline just shows zero.
            return self.provider.data.iloc[0:0]

    def _refresh_timeline_density(self):
        from aada_explorer.temporal import get_period_density, PERIOD_ORDER

        if self.provider is None:
            density = {p: 0 for p in PERIOD_ORDER}
        else:
            filtered = self._current_filtered_data_excluding_periods()
            density = get_period_density(filtered, include_unspecified=False).to_dict()
        self.timeline.set_density(density)

    def _on_period_selection_changed(self, selected_periods):
        self.selected_periods = selected_periods
        self.run_query()

    # ------------------------------------------------------------------
    # Area filter
    # ------------------------------------------------------------------

    def _on_area_button_clicked(self, mode):
        """Clicked fires even for the already-checked button, so re-clicking
        'selected' after changing the selection re-runs it."""
        if mode == AREA_NONE:
            self._area_mode = AREA_NONE
            self._clear_area_selection()
            return

        ok = self._on_use_selected_area() if mode == AREA_SELECTED else self._on_use_map_view()
        if ok:
            self._area_mode = mode
            return

        # Failed: re-check the button of the filter that is still in effect.
        self.area_buttons[self._area_mode].setChecked(True)
        if self._area_mode != AREA_NONE:
            self.area_status_label.setText(
                self.area_status_label.text() + " The previous area filter is still active.")

    def _on_use_selected_area(self):
        """True on success; on failure sets area_status_label and returns False."""
        from qgis.utils import iface
        from qgis.core import QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsGeometry
        from aada_explorer.crs_config import get_working_epsg

        layer = iface.activeLayer()
        if layer is None:
            self.area_status_label.setText(
                "No active layer -- select a polygon layer in the Layers panel first.")
            return False

        try:
            is_polygon_layer = layer.geometryType() == Qgis.GeometryType.Polygon
        except AttributeError:
            is_polygon_layer = False
        if not is_polygon_layer:
            self.area_status_label.setText(
                f"'{layer.name()}' is not a polygon layer -- select a polygon layer and try again.")
            return False

        features = [f for f in layer.selectedFeatures() if f.hasGeometry()]
        if not features:
            self.area_status_label.setText(
                f"No polygons selected on '{layer.name()}' -- select one or more first.")
            return False

        if not layer.crs().isValid():
            self.area_status_label.setText(f"'{layer.name()}' has no valid CRS.")
            return False

        try:
            from shapely import wkt as shapely_wkt
            from shapely.ops import unary_union

            target_crs = QgsCoordinateReferenceSystem(f"EPSG:{get_working_epsg()}")
            transform = None
            if layer.crs() != target_crs:
                transform = QgsCoordinateTransform(layer.crs(), target_crs, QgsProject.instance())

            polygons = []
            for feature in features:
                geometry = QgsGeometry(feature.geometry())
                if transform is not None:
                    geometry.transform(transform)
                polygons.append(shapely_wkt.loads(geometry.asWkt()))
            combined = polygons[0] if len(polygons) == 1 else unary_union(polygons)
        except Exception as exc:
            self.area_status_label.setText(f"Failed to read the selected polygons: {exc}")
            return False

        self.selected_area = combined
        self.area_status_label.setText(
            f"Area filter: {len(features)} polygon(s) from '{layer.name()}'.")
        self._on_search_or_category_changed()
        return True

    def _on_use_map_view(self):
        """True on success; on failure sets area_status_label and returns False."""
        from qgis.utils import iface
        from qgis.core import QgsCoordinateReferenceSystem, QgsCoordinateTransform
        from shapely.geometry import box as shapely_box
        from aada_explorer.crs_config import get_working_epsg

        try:
            canvas = iface.mapCanvas()
            extent = canvas.extent()
            canvas_crs = canvas.mapSettings().destinationCrs()
            target_crs = QgsCoordinateReferenceSystem(f"EPSG:{get_working_epsg()}")
            if canvas_crs.authid() != target_crs.authid():
                transform = QgsCoordinateTransform(canvas_crs, target_crs, QgsProject.instance())
                extent = transform.transformBoundingBox(extent)
            polygon = shapely_box(extent.xMinimum(), extent.yMinimum(),
                                  extent.xMaximum(), extent.yMaximum())
        except Exception as exc:
            self.area_status_label.setText(f"Failed to read the current map view: {exc}")
            return False

        self.selected_area = polygon
        self.area_status_label.setText("Area filter: current map view.")
        self.area_status_label.setToolTip(
            f"({extent.xMinimum():.4f}, {extent.yMinimum():.4f}) to "
            f"({extent.xMaximum():.4f}, {extent.yMaximum():.4f})")
        self._on_search_or_category_changed()
        return True

    def _clear_area_selection(self):
        self.area_status_label.setText("No area filter.")
        self.area_status_label.setToolTip("")
        if self.selected_area is None:
            return
        self.selected_area = None
        self._on_search_or_category_changed()

    # ------------------------------------------------------------------
    # Clear all
    # ------------------------------------------------------------------

    def clear_all_filters(self):
        from aada_explorer.category_fields import BASE_FIELDS
        from aada_explorer.query import DEFAULT_SEARCH_FIELDS

        self.search_box.blockSignals(True)
        self.search_box.clear()
        self.search_box.blockSignals(False)

        self.search_fields_combo.blockSignals(True)
        self.search_fields_combo.setCheckedItems(list(DEFAULT_SEARCH_FIELDS))
        self.search_fields_combo.blockSignals(False)

        self.category_selector.blockSignals(True)
        self.category_selector.setCurrentIndex(0)      # ALL_CATEGORIES_LABEL
        self.category_selector.blockSignals(False)
        self.current_display_fields = list(BASE_FIELDS)

        self.timeline.clear_selection(emit=False)      # also resets the Shift+click anchor
        self.selected_periods = []

        self.selected_area = None
        self._area_mode = AREA_NONE
        self.area_buttons[AREA_NONE].setChecked(True)  # setChecked doesn't emit clicked
        self.area_status_label.setText("No area filter.")
        self.area_status_label.setToolTip("")

        self._refresh_timeline_density()
        self.run_query()

    # ------------------------------------------------------------------
    # Combined query -> in-panel preview
    # ------------------------------------------------------------------

    def _show_no_results(self, results_message):
        self.current_result = None
        self.results_box.setTitle("Results")
        self.results_count_label.setText(results_message)
        self.results_list.clear()
        self._results_list_artefacts = []
        self.fetch_button.setEnabled(False)

    def run_query(self):
        if self.provider is None:
            self._show_no_results("No data loaded.")
            self._update_search_feedback()
            return

        from aada_explorer.query import query as combined_query, QuerySyntaxError

        text = self.search_box.text().strip()
        category = self.category_selector.currentText()
        try:
            result = combined_query(
                self.provider.data,
                text=text if text else None,
                categories=None if category == ALL_CATEGORIES_LABEL else category,
                periods=self.selected_periods if self.selected_periods else None,
                area=self.selected_area,
                search_fields=self._current_search_fields(),
            )
        except QuerySyntaxError as exc:
            self._show_no_results("Search query error -- see the Search section.")
            self.search_feedback_label.setText(f"Search query error: {exc}")
            return

        self.current_result = result
        self._update_results_preview(result)
        self.fetch_button.setEnabled(len(result) > 0)
        self._update_search_feedback()

    def _update_search_feedback(self):
        text = self.search_box.text().strip()
        if not text or self.provider is None:
            self.search_feedback_label.setText("")
            return
        n = len(self.current_result) if self.current_result is not None else 0
        if n == 0:
            self.search_feedback_label.setText(f"No artefacts found matching '{text}'.")
        else:
            self.search_feedback_label.setText(
                f"Found {n} artefact{'s' if n != 1 else ''} matching '{text}'.")

    def _update_results_preview(self, result):
        n = len(result)
        self._results_list_artefacts = []
        self.results_list.clear()
        self.results_box.setTitle(f"Results ({n})")

        if n == 0:
            text = self.search_box.text().strip()
            if text and not self._current_search_fields():
                self.results_count_label.setText(
                    "No matches -- no search fields are selected. This only affects "
                    "plain-text terms (a museum number like 'KM 6746' searches "
                    "regardless); select at least one field for a plain-text search.")
            else:
                self.results_count_label.setText(
                    "No matching artefacts for the current search / category / "
                    "area / period filters. Try widening one of them.")
            return

        self.results_count_label.setText(
            f"Showing the first {PREVIEW_LIMIT} of {n}." if n > PREVIEW_LIMIT else "")

        preview_cols = [c for c in PREVIEW_COLUMNS if c in result.columns]
        for _, row in result.head(PREVIEW_LIMIT).iterrows():
            self.results_list.addItem(" | ".join(str(row[c]) for c in preview_cols))
            # Must stay 1:1 with results_list rows (see _on_result_item_activated).
            self._results_list_artefacts.append(_row_to_artefact_dict(row))

        if n > PREVIEW_LIMIT:
            self.results_list.addItem(f"... and {n - PREVIEW_LIMIT} more")

    def _on_result_item_activated(self, item):
        """Open the details/photo dialog for a results row. The trailing
        '... and N more' row has no artefact and is ignored."""
        from aada_explorer.photos import get_photos_for_artefact

        index = self.results_list.row(item)
        if index < 0 or index >= len(self._results_list_artefacts):
            return
        artefact = self._results_list_artefacts[index]
        photo_id = artefact.get("photo_id")
        photo_refs = (get_photos_for_artefact(photo_id, self.photo_manifest)
                      if photo_id and self.photo_manifest else [])

        dialog = PhotoCarouselDialog(
            photo_refs, artefact_info=artefact,
            attribution=getattr(self.photo_manifest, "attribution", ""), parent=self)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.exec()

    # ------------------------------------------------------------------
    # Add results to map (always creates a NEW layer)
    # ------------------------------------------------------------------

    def fetch_to_map_layer(self):
        if self.current_result is None or len(self.current_result) == 0:
            self.fetch_status_label.setText("Nothing to add -- 0 results.")
            return

        from aada_explorer.export import (
            results_to_geodataframe, export_layer, build_result_layer_name,
        )

        gdf = results_to_geodataframe(self.current_result)
        columns = self._export_columns(self.current_result)
        if (self.photo_manifest and "photo_id" in self.current_result.columns
                and "photo_id" not in columns):
            columns = columns + ["photo_id"]

        text = self.search_box.text().strip()
        category = self.category_selector.currentText()
        layer_name = build_result_layer_name(
            text=text if text else None,
            categories=None if category == ALL_CATEGORIES_LABEL else category,
            periods=self.selected_periods if self.selected_periods else None,
            area=self.selected_area,
        )

        new_layer = export_layer(gdf, layer_name, columns=columns)
        QgsProject.instance().addMapLayer(new_layer)

        self.fetch_status_label.setText(
            f"Added {len(self.current_result)} feature(s) as '{layer_name}'. "
            f"{self._photo_coverage_message(self.current_result)}")

    def _export_columns(self, result):
        from aada_explorer.export import DEFAULT_ATTRIBUTE_COLUMNS

        columns = [c for c in self.current_display_fields if c in result.columns]
        if not columns:
            columns = [c for c in DEFAULT_ATTRIBUTE_COLUMNS if c in result.columns]
        return columns

    # ------------------------------------------------------------------
    # Photo / site browsing
    # ------------------------------------------------------------------

    def _get_site_artefacts(self, site_id):
        """Every artefact at `site_id` from the FULL dataset, photographed or not."""
        if self.provider is None:
            return []
        site_rows = self.provider.data[self.provider.data["Site id"].astype(str) == str(site_id)]
        return [_row_to_artefact_dict(row) for _, row in site_rows.iterrows()]

    def _photo_coverage_message(self, result):
        from aada_explorer.photos import get_photos_for_artefact

        if not self.photo_manifest:
            return "Photos unavailable this session."
        if "photo_id" not in result.columns:
            return "Photos unavailable -- the data has no photo_id column."

        photo_ids = result["photo_id"].dropna().astype(str).str.strip()
        photo_ids = photo_ids[photo_ids != ""]
        if len(photo_ids) == 0:
            return "No artefacts in this result have a photo_id recorded."

        covered = sum(1 for pid in photo_ids if get_photos_for_artefact(pid, self.photo_manifest))
        if covered == 0:
            return (f"No photos available for any of the {len(photo_ids)} artefact(s) "
                    "with a recorded photo_id.")
        return f"Photos available for {covered} of {len(photo_ids)} artefact(s) with a photo_id."

    def _on_view_photos_clicked(self):
        """Open the site browser for the single Site id shared by the selected
        feature(s) of the active layer."""
        from qgis.utils import iface

        self.photos_status_label.setText("")
        if self.provider is None:
            self.photos_status_label.setText("No dataset loaded.")
            return

        layer = iface.activeLayer()
        if layer is None:
            self.photos_status_label.setText("No active layer -- select an added AADA layer first.")
            return
        if layer.fields().indexOf("Site id") == -1:
            self.photos_status_label.setText(
                "The active layer has no 'Site id' field -- add results to the map from "
                "this panel first.")
            return

        selected_features = list(layer.selectedFeatures())
        if not selected_features:
            self.photos_status_label.setText(
                "No feature selected -- select one or more points at the site.")
            return

        site_ids = set()
        for feature in selected_features:
            value = feature.attribute("Site id")
            if value is not None and str(value).strip():
                site_ids.add(str(value).strip())

        if not site_ids:
            self.photos_status_label.setText("The selected feature(s) have no Site id value.")
            return
        if len(site_ids) > 1:
            shown = ", ".join(sorted(site_ids)[:6])
            more = f" (+{len(site_ids) - 6} more)" if len(site_ids) > 6 else ""
            self.photos_status_label.setText(
                f"The selection spans {len(site_ids)} sites: {shown}{more} -- select points "
                "from a single site only.")
            return

        site_id = next(iter(site_ids))
        site_artefacts = self._get_site_artefacts(site_id)
        if not site_artefacts:
            self.photos_status_label.setText(f"No artefacts found for site '{site_id}'.")
            return

        dialog = SiteArtefactListDialog(site_id, site_artefacts, self.photo_manifest, parent=self)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.exec()