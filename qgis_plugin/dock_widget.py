"""
qgis_plugin.dock_widget
==========================

The AADA Explorer dock widget.

Search: a free-text box scoped to a user-selected subset of searchable
fields (checkboxes, from aada_explorer.query.SEARCHABLE_FIELD_OPTIONS --
the default English fields checked by default, Finnish-named variants
available but unchecked). A tip label above the search box explains the
case-insensitive, partial-match search behaviour. The "Search" button
itself is deliberately placed BELOW "Clear all filters" -- search text
still applies live via Enter or any other filter change (search is not
gated on clicking this button), but its position nudges the intended
workflow: set up category/period/area filters first, use search as a
final refinement.

The category selector still drives which extra fields are used as the
FETCHED LAYER's attribute columns (aada_explorer.category_fields), but
that mapping is no longer shown as a separate list in the panel -- see
the module history for why (decluttering / repurposing that UI slot for
search-field selection instead). current_display_fields is still
computed and used internally by _export_columns().

Category selector, temporal timeline (with filter-reactive density and
era shortcut buttons), area filter (selected polygon feature(s) or
current map view), on-demand map layer fetching (new, uniquely-named
layer every fetch), "Clear all filters", and photo browsing (opt-in
checkbox + lazy carousel dialog, GeoNode credentials prompt) are
unchanged from prior revisions -- see each section's own docstring below.

DATA SOURCE RESOLUTION
-------------------------
Prefers a bundled data/master_data.csv, building/caching the runtime
GeoPackage via aada_explorer.runtime_cache, cached under QGIS's profile
settings directory. Falls back to DEV_FALLBACK_GPKG_PATH for dev
checkouts. The photo manifest (data/photo_manifest.json) has no such
fallback -- photo browsing is simply unavailable if it isn't bundled.
"""

import os

from qgis.PyQt.QtWidgets import (
    QDockWidget, QWidget, QVBoxLayout, QHBoxLayout,
    QLabel, QLineEdit, QComboBox, QListWidget, QPushButton, QScrollArea,
    QCheckBox,
)
from qgis.PyQt.QtCore import Qt
from qgis.core import QgsProject, QgsWkbTypes

from .timeline_widget import PeriodTimelineWidget
from .photo_carousel import PhotoCarouselDialog

from qgis.PyQt.QtWidgets import QDialog, QLineEdit as _QLineEdit, QFormLayout, QDialogButtonBox


class _GeonodeCredentialsDialog(QDialog):
    """Small modal prompt for GeoNode username/password, used only to
    call aada_explorer.photos.set_geonode_credentials(). Credentials are
    never persisted by this dialog -- see that function's docstring."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("GeoNode credentials")

        self.username_field = _QLineEdit()
        self.password_field = _QLineEdit()
        self.password_field.setEchoMode(_QLineEdit.Password)

        form = QFormLayout()
        form.addRow("Username:", self.username_field)
        form.addRow("Password:", self.password_field)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout()
        layout.addLayout(form)
        layout.addWidget(buttons)
        self.setLayout(layout)

    def credentials(self):
        return self.username_field.text(), self.password_field.text()


# --- Config: dataset resolution -------------------------------------------
PLUGIN_DIR = os.path.dirname(__file__)
BUNDLED_CSV_PATH = os.path.join(PLUGIN_DIR, "data", "master_data.csv")
BUNDLED_PHOTO_MANIFEST_PATH = os.path.join(PLUGIN_DIR, "data", "photo_manifest.json")

DEV_FALLBACK_GPKG_PATH = os.path.expanduser("~/Documents/gisaada/data/aada_runtime.gpkg")

GPKG_LAYER_NAME = "aada_master"

ALL_CATEGORIES_LABEL = "All categories"

PREVIEW_COLUMNS = ["Site id", "Category", "Type", "Municipality"]

SEARCH_TIP_TEXT = (
    "Search matches partial text, case-insensitively (e.g. 'spea' matches "
    "'spear'). Choose which fields to search below. Database is in English."
)


class AadaExplorerDockWidget(QDockWidget):

    def __init__(self, parent=None):
        super().__init__("AADA Explorer", parent)
        self.setAllowedAreas(Qt.LeftDockWidgetArea | Qt.RightDockWidgetArea)

        self.provider = None
        self.category_options = [ALL_CATEGORIES_LABEL]
        self.selected_periods = []
        self.selected_area = None         # shapely Polygon/MultiPolygon, or None
        self.current_display_fields = []  # kept in sync with category selection
        self.current_result = None        # last computed query result (for the fetch button)
        self.photo_manifest = {}          # {base_photo_id: [PhotoReference, ...]}
        self.search_field_checkboxes = {} # {field_name: QCheckBox}

        self._load_provider()
        self._load_photo_manifest()

        content = QWidget()
        layout = QVBoxLayout()

        # --- Status line (data source state) ---
        self.status_label = QLabel()
        self.status_label.setWordWrap(True)
        layout.addWidget(self.status_label)

        # --- Search (box + tip stay near the top; button moves below
        # "Clear all filters" -- see module docstring) ---
        layout.addWidget(QLabel("Search:"))

        self.search_tip_label = QLabel(SEARCH_TIP_TEXT)
        self.search_tip_label.setWordWrap(True)
        layout.addWidget(self.search_tip_label)

        self.search_box = QLineEdit()
        self.search_box.setPlaceholderText("e.g. kirves, comb ware, riihi ...")
        layout.addWidget(self.search_box)

        layout.addWidget(QLabel("Search fields:"))
        from aada_explorer.query import SEARCHABLE_FIELD_OPTIONS, DEFAULT_SEARCH_FIELDS
        for field in SEARCHABLE_FIELD_OPTIONS:
            checkbox = QCheckBox(field)
            checkbox.setChecked(field in DEFAULT_SEARCH_FIELDS)
            layout.addWidget(checkbox)
            self.search_field_checkboxes[field] = checkbox

        # --- Category selector ---
        layout.addWidget(QLabel("Category:"))
        self.category_selector = QComboBox()
        self.category_selector.addItems(self.category_options)
        layout.addWidget(self.category_selector)

        # --- Temporal timeline ---
        layout.addWidget(QLabel(
            "Time period (marker size reflects your current search/category/area "
            "filters; click markers to filter further, click again to clear):"
        ))
        from aada_explorer.temporal import PERIOD_ORDER, ERA_ORDER
        self.timeline = PeriodTimelineWidget(PERIOD_ORDER)

        timeline_scroll = QScrollArea()
        timeline_scroll.setWidget(self.timeline)
        timeline_scroll.setWidgetResizable(False)
        timeline_scroll.setFixedHeight(90)
        layout.addWidget(timeline_scroll)

        # --- Era shortcut buttons ---
        era_row = QHBoxLayout()
        self.era_buttons = {}
        for era_name in ERA_ORDER:
            button = QPushButton(era_name)
            button.clicked.connect(lambda checked=False, e=era_name: self._on_era_button_clicked(e))
            era_row.addWidget(button)
            self.era_buttons[era_name] = button
        layout.addLayout(era_row)

        self.clear_timeline_button = QPushButton("Clear period selection")
        layout.addWidget(self.clear_timeline_button)

        # --- Area filter ---
        layout.addWidget(QLabel(
            "Area filter: select polygon feature(s) on the active layer, or "
            "use the current map view:"
        ))
        area_row = QHBoxLayout()
        self.use_area_button = QPushButton("Use selected area")
        self.use_map_view_button = QPushButton("Use current map view")
        self.clear_area_button = QPushButton("Clear area filter")
        area_row.addWidget(self.use_area_button)
        area_row.addWidget(self.use_map_view_button)
        area_row.addWidget(self.clear_area_button)
        layout.addLayout(area_row)

        self.area_status_label = QLabel("No area filter applied.")
        self.area_status_label.setWordWrap(True)
        layout.addWidget(self.area_status_label)

        # --- Clear all filters ---
        self.clear_all_button = QPushButton("Clear all filters")
        layout.addWidget(self.clear_all_button)

        # --- Search button (deliberately placed here -- see module docstring) ---
        self.search_button = QPushButton("Search")
        layout.addWidget(self.search_button)

        # --- Results count / empty-state messaging ---
        self.results_count_label = QLabel("Results: -")
        layout.addWidget(self.results_count_label)

        # --- Results preview (lightweight, in-panel, always live) ---
        self.results_list = QListWidget()
        layout.addWidget(self.results_list)

        # --- Photos ---
        self.include_photos_checkbox = QCheckBox("Include photos when fetching")
        layout.addWidget(self.include_photos_checkbox)

        # --- Fetch-to-map-layer button ---
        fetch_row = QHBoxLayout()
        self.fetch_button = QPushButton("Fetch results to map layer")
        self.fetch_status_label = QLabel("")
        fetch_row.addWidget(self.fetch_button)
        fetch_row.addWidget(self.fetch_status_label)
        layout.addLayout(fetch_row)

        view_photos_row = QHBoxLayout()
        self.view_photos_button = QPushButton("View photos for selected feature")
        self.set_credentials_button = QPushButton("Set GeoNode credentials...")
        view_photos_row.addWidget(self.view_photos_button)
        view_photos_row.addWidget(self.set_credentials_button)
        layout.addLayout(view_photos_row)

        self.photos_status_label = QLabel(self._photo_status_text)
        self.photos_status_label.setWordWrap(True)
        layout.addWidget(self.photos_status_label)

        photos_available = bool(self.photo_manifest)
        self.include_photos_checkbox.setEnabled(photos_available)
        self.view_photos_button.setEnabled(photos_available)
        if not photos_available:
            self.include_photos_checkbox.setToolTip(self._photo_status_text)
            self.view_photos_button.setToolTip(self._photo_status_text)

        layout.addStretch()
        content.setLayout(layout)
        self.setWidget(content)

        # --- Wiring ---
        self.search_button.clicked.connect(self._on_search_or_category_changed)
        self.search_box.returnPressed.connect(self._on_search_or_category_changed)
        for checkbox in self.search_field_checkboxes.values():
            checkbox.stateChanged.connect(self._on_search_or_category_changed)
        self.category_selector.currentTextChanged.connect(self._on_category_changed)
        self.timeline.periodSelectionChanged.connect(self._on_period_selection_changed)
        self.clear_timeline_button.clicked.connect(self.timeline.clear_selection)
        self.use_area_button.clicked.connect(self._on_use_selected_area)
        self.use_map_view_button.clicked.connect(self._on_use_map_view)
        self.clear_area_button.clicked.connect(self._clear_area_selection)
        self.clear_all_button.clicked.connect(self.clear_all_filters)
        self.fetch_button.clicked.connect(self.fetch_to_map_layer)
        self.view_photos_button.clicked.connect(self._on_view_photos_clicked)
        self.set_credentials_button.clicked.connect(self._on_set_credentials_clicked)

        # Initialise display fields, timeline density, and run an
        # unfiltered query once, so the panel isn't blank on first open.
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
            return

        try:
            from aada_explorer import LocalCsvProvider
            self.provider = LocalCsvProvider(gpkg_path, layer_name=GPKG_LAYER_NAME)
            real_categories = sorted(self.provider.data["Category"].dropna().unique().tolist())
            self.category_options = [ALL_CATEGORIES_LABEL] + real_categories
            self._status_text = f"{status_prefix}\nLoaded {len(self.provider.data)} rows."
        except Exception as exc:
            self.provider = None
            self.category_options = [ALL_CATEGORIES_LABEL] + sorted(CATEGORY_FIELD_MAP.keys())
            self._status_text = f"Failed to load runtime data:\n{exc}"

    def _resolve_runtime_gpkg_path(self):
        if os.path.isfile(BUNDLED_CSV_PATH):
            try:
                from qgis.core import QgsApplication
                from aada_explorer.runtime_cache import get_or_build_runtime_geopackage

                cache_dir = os.path.join(
                    QgsApplication.qgisSettingsDirPath(), "aada_explorer_cache"
                )
                gpkg_path = get_or_build_runtime_geopackage(
                    BUNDLED_CSV_PATH, cache_dir, layer_name=GPKG_LAYER_NAME, on_missing="drop"
                )
                return str(gpkg_path), f"Using bundled dataset (cached at:\n{gpkg_path})"
            except Exception as exc:
                return None, f"Failed to build runtime data from bundled CSV:\n{exc}"

        if os.path.isfile(DEV_FALLBACK_GPKG_PATH):
            return (
                DEV_FALLBACK_GPKG_PATH,
                f"[DEV MODE] No bundled data/master_data.csv found -- using "
                f"fallback GeoPackage at:\n{DEV_FALLBACK_GPKG_PATH}",
            )

        return None, (
            "No dataset found.\n\n"
            f"Expected bundled CSV at:\n{BUNDLED_CSV_PATH}\n"
            f"or dev fallback GeoPackage at:\n{DEV_FALLBACK_GPKG_PATH}\n\n"
            "Run build_plugin_zip.py or build a dev GeoPackage via the "
            "notebook workflow."
        )

    def _load_photo_manifest(self):
        from aada_explorer.photos import load_photo_manifest

        if not os.path.isfile(BUNDLED_PHOTO_MANIFEST_PATH):
            self.photo_manifest = {}
            self._photo_status_text = (
                f"No photo manifest found at:\n{BUNDLED_PHOTO_MANIFEST_PATH}\n"
                "Photo browsing is unavailable until one is bundled."
            )
            return

        try:
            self.photo_manifest = load_photo_manifest(BUNDLED_PHOTO_MANIFEST_PATH)
            total_photos = sum(len(v) for v in self.photo_manifest.values())
            self._photo_status_text = (
                f"Loaded photo manifest: {len(self.photo_manifest)} artefact(s), "
                f"{total_photos} photo(s)."
            )
        except Exception as exc:
            self.photo_manifest = {}
            self._photo_status_text = f"Failed to load photo manifest:\n{exc}"

    # ------------------------------------------------------------------
    # Search field scoping
    # ------------------------------------------------------------------

    def _current_search_fields(self):
        """Return the list of currently-checked searchable field names.
        May be empty if the user has unchecked every box -- search_text()
        (via query()'s search_fields passthrough) correctly treats an
        explicit empty list as "match nothing", not "use the default"."""
        return [field for field, checkbox in self.search_field_checkboxes.items() if checkbox.isChecked()]

    # ------------------------------------------------------------------
    # Category selector -> Phase 1.3 field mapping (export columns only;
    # no longer shown as a separate list in the panel)
    # ------------------------------------------------------------------

    def _on_category_changed(self, category_text):
        from aada_explorer.category_fields import (
            BASE_FIELDS, get_display_fields_for_category,
        )

        if category_text == ALL_CATEGORIES_LABEL:
            fields = BASE_FIELDS
        else:
            fields = get_display_fields_for_category(category_text)

        self.current_display_fields = list(fields)
        self._on_search_or_category_changed()

    def _on_search_or_category_changed(self):
        self._refresh_timeline_density()
        self.run_query()

    # ------------------------------------------------------------------
    # Timeline -> aada_explorer.temporal.filter_by_period()
    # ------------------------------------------------------------------

    def _current_filtered_data_excluding_periods(self):
        from aada_explorer.query import query as combined_query

        text = self.search_box.text().strip()
        category = self.category_selector.currentText()

        return combined_query(
            self.provider.data,
            text=text if text else None,
            categories=None if category == ALL_CATEGORIES_LABEL else category,
            area=self.selected_area,
            search_fields=self._current_search_fields(),
        )

    def _refresh_timeline_density(self):
        from aada_explorer.temporal import get_period_density, PERIOD_ORDER

        if self.provider is None:
            density = {p: 0 for p in PERIOD_ORDER}
        else:
            filtered = self._current_filtered_data_excluding_periods()
            density_series = get_period_density(filtered, include_unspecified=False)
            density = density_series.to_dict()

        self.timeline.set_density(density)

    def _on_period_selection_changed(self, selected_periods):
        self.selected_periods = selected_periods
        self.run_query()

    def _on_era_button_clicked(self, era_name):
        from aada_explorer.temporal import get_periods_for_era
        periods = get_periods_for_era(era_name)
        self.timeline.select_periods(periods)  # emits periodSelectionChanged -> run_query

    # ------------------------------------------------------------------
    # Area filter -> aada_explorer.spatial.filter_by_area()
    # ------------------------------------------------------------------

    def _on_use_selected_area(self):
        from qgis.utils import iface
        from aada_explorer.crs_config import get_working_epsg

        active_layer = iface.activeLayer()
        if active_layer is None:
            self.area_status_label.setText(
                "No active layer -- select a polygon layer in the Layers "
                "panel first."
            )
            return

        try:
            is_polygon_layer = active_layer.geometryType() == QgsWkbTypes.PolygonGeometry
        except AttributeError:
            is_polygon_layer = False

        if not is_polygon_layer:
            self.area_status_label.setText(
                f"Active layer '{active_layer.name()}' is not a polygon "
                "layer -- select a polygon layer and try again."
            )
            return

        selected_features = list(active_layer.selectedFeatures())
        if not selected_features:
            self.area_status_label.setText(
                f"No features selected on '{active_layer.name()}' -- "
                "select one or more polygon features first."
            )
            return

        working_epsg = get_working_epsg()
        expected_authid = f"EPSG:{working_epsg}"
        layer_crs_authid = active_layer.crs().authid()
        if layer_crs_authid != expected_authid:
            self.area_status_label.setText(
                f"Layer CRS is {layer_crs_authid}, but {expected_authid} is "
                "required. Reproject the layer to EPSG:4326 first, then "
                "try again."
            )
            return

        try:
            from shapely import wkt as shapely_wkt
            from shapely.ops import unary_union

            polygons = [shapely_wkt.loads(f.geometry().asWkt()) for f in selected_features]
            combined_polygon = polygons[0] if len(polygons) == 1 else unary_union(polygons)
        except Exception as exc:
            self.area_status_label.setText(f"Failed to read selected geometry: {exc}")
            return

        self.selected_area = combined_polygon
        self.area_status_label.setText(
            f"Area filter active: {len(selected_features)} feature(s) from "
            f"'{active_layer.name()}'."
        )
        self._on_search_or_category_changed()

    def _on_use_map_view(self):
        from qgis.utils import iface
        from qgis.core import QgsCoordinateTransform, QgsCoordinateReferenceSystem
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

            polygon = shapely_box(
                extent.xMinimum(), extent.yMinimum(),
                extent.xMaximum(), extent.yMaximum(),
            )
        except Exception as exc:
            self.area_status_label.setText(f"Failed to read current map view: {exc}")
            return

        self.selected_area = polygon
        self.area_status_label.setText(
            f"Area filter active: current map view "
            f"({extent.xMinimum():.4f}, {extent.yMinimum():.4f}) to "
            f"({extent.xMaximum():.4f}, {extent.yMaximum():.4f})."
        )
        self._on_search_or_category_changed()

    def _clear_area_selection(self):
        if self.selected_area is None:
            return
        self.selected_area = None
        self.area_status_label.setText("No area filter applied.")
        self._on_search_or_category_changed()

    # ------------------------------------------------------------------
    # Clear all filters
    # ------------------------------------------------------------------

    def clear_all_filters(self):
        from aada_explorer.category_fields import BASE_FIELDS
        from aada_explorer.query import DEFAULT_SEARCH_FIELDS

        self.search_box.blockSignals(True)
        self.search_box.clear()
        self.search_box.blockSignals(False)

        for field, checkbox in self.search_field_checkboxes.items():
            checkbox.blockSignals(True)
            checkbox.setChecked(field in DEFAULT_SEARCH_FIELDS)
            checkbox.blockSignals(False)

        self.category_selector.blockSignals(True)
        self.category_selector.setCurrentIndex(0)  # ALL_CATEGORIES_LABEL is always index 0
        self.category_selector.blockSignals(False)

        self.current_display_fields = list(BASE_FIELDS)

        self.timeline.selected = set()
        self.timeline.update()
        self.selected_periods = []

        self.selected_area = None
        self.area_status_label.setText("No area filter applied.")

        self._refresh_timeline_density()
        self.run_query()

    # ------------------------------------------------------------------
    # Combined search + category + period + area query -> IN-PANEL PREVIEW
    # ------------------------------------------------------------------

    def run_query(self):
        self.status_label.setText(self._status_text)

        if self.provider is None:
            self.current_result = None
            self.results_count_label.setText("Results: - (no data loaded)")
            self.results_list.clear()
            self.fetch_button.setEnabled(False)
            return

        from aada_explorer.query import query as combined_query

        text = self.search_box.text().strip()
        category = self.category_selector.currentText()

        result = combined_query(
            self.provider.data,
            text=text if text else None,
            categories=None if category == ALL_CATEGORIES_LABEL else category,
            periods=self.selected_periods if self.selected_periods else None,
            area=self.selected_area,
            search_fields=self._current_search_fields(),
        )

        self.current_result = result
        self._update_results_preview(result)
        self.fetch_button.setEnabled(len(result) > 0)

    def _update_results_preview(self, result):
        n = len(result)

        if n == 0:
            text = self.search_box.text().strip()
            if text and not self._current_search_fields():
                self.results_count_label.setText(
                    "Results: 0 -- no search fields selected. Check at "
                    "least one field above to search."
                )
            else:
                self.results_count_label.setText(
                    "Results: 0 -- no matching artefacts for the current "
                    "search / category / period / area filters. Try widening "
                    "one of them."
                )
            self.results_list.clear()
            return

        self.results_count_label.setText(f"Results: {n}")
        self.results_list.clear()

        preview_cols = [c for c in PREVIEW_COLUMNS if c in result.columns]
        for _, row in result.head(200).iterrows():
            line = " | ".join(str(row[c]) for c in preview_cols)
            self.results_list.addItem(line)

        if n > 200:
            self.results_list.addItem(f"... and {n - 200} more (preview capped at 200)")

    # ------------------------------------------------------------------
    # Fetch-to-map-layer (on-demand, always creates a NEW layer)
    # ------------------------------------------------------------------

    def fetch_to_map_layer(self):
        if self.current_result is None or len(self.current_result) == 0:
            self.fetch_status_label.setText("Nothing to fetch -- 0 results.")
            return

        from aada_explorer.export import (
            results_to_geodataframe, export_layer, build_result_layer_name,
        )

        gdf = results_to_geodataframe(self.current_result)
        columns = self._export_columns(self.current_result)

        if (
            self.include_photos_checkbox.isChecked()
            and self.photo_manifest
            and "photo_id" in self.current_result.columns
            and "photo_id" not in columns
        ):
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
            f"Fetched {len(self.current_result)} feature(s) as '{layer_name}'."
        )

    def _export_columns(self, result):
        from aada_explorer.export import DEFAULT_ATTRIBUTE_COLUMNS

        columns = [c for c in self.current_display_fields if c in result.columns]
        if not columns:
            columns = [c for c in DEFAULT_ATTRIBUTE_COLUMNS if c in result.columns]
        return columns

    # ------------------------------------------------------------------
    # Photo browsing
    # ------------------------------------------------------------------

    def _on_view_photos_clicked(self):
        from qgis.utils import iface
        from aada_explorer.photos import get_photos_for_artefact

        self.photos_status_label.setText("")

        if not self.photo_manifest:
            self.photos_status_label.setText("No photo manifest available.")
            return

        active_layer = iface.activeLayer()
        if active_layer is None:
            self.photos_status_label.setText("No active layer -- select a fetched AADA layer first.")
            return

        photo_id_field_index = active_layer.fields().indexOf("photo_id")
        if photo_id_field_index == -1:
            self.photos_status_label.setText(
                "Active layer has no 'photo_id' field -- fetch with "
                "'Include photos when fetching' checked first."
            )
            return

        selected_features = list(active_layer.selectedFeatures())
        if len(selected_features) == 0:
            self.photos_status_label.setText("No feature selected -- select exactly one point first.")
            return
        if len(selected_features) > 1:
            self.photos_status_label.setText(
                f"{len(selected_features)} features selected -- select exactly one."
            )
            return

        feature = selected_features[0]
        photo_id = feature.attribute("photo_id")
        if photo_id is None or str(photo_id).strip() == "":
            self.photos_status_label.setText("Selected feature has no photo_id value.")
            return

        photo_refs = get_photos_for_artefact(str(photo_id), self.photo_manifest)
        if not photo_refs:
            self.photos_status_label.setText(f"No photos available for '{photo_id}'.")
            return

        dialog = PhotoCarouselDialog(photo_refs, parent=self)
        dialog.exec_()

    def _on_set_credentials_clicked(self):
        from aada_explorer.photos import set_geonode_credentials

        dialog = _GeonodeCredentialsDialog(parent=self)
        if dialog.exec_() != QDialog.Accepted:
            return

        username, password = dialog.credentials()
        try:
            set_geonode_credentials(username, password)
            self.photos_status_label.setText("GeoNode credentials set for this session.")
        except ValueError as exc:
            self.photos_status_label.setText(f"Could not set credentials: {exc}")