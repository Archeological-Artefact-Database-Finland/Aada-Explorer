"""
qgis_plugin.dock_widget
==========================

The AADA Explorer dock widget.

Phase 4.2/4.3: search box, category selector, temporal timeline
(with filter-reactive density and era shortcut buttons), area filter
(selected polygon feature(s) or current map view).

Phase 4.4 + usability revisions: combined query() results can be
converted to a real QGIS map layer via export_layer(), only on demand
via the "Fetch results to map layer" button -- every click creates a
GENUINELY NEW, uniquely-named QgsVectorLayer (named from active
filters via aada_explorer.export.build_result_layer_name()), never
replacing a previous fetch. "Clear all filters" resets every filter
widget in one action.

PHOTO BROWSING (this version)
---------------------------------
Adds an "Include photos when fetching" checkbox and a "View photos for
selected feature" button. When checked, fetch_to_map_layer() ensures the
'photo_id' schema column is present on the exported layer's attribute
table (in addition to whatever the category-based display fields
specify) -- this is a local, free operation (the column already exists
in self.current_result; nothing is downloaded). Clicking "View photos"
reads the single selected feature on the CURRENT ACTIVE LAYER, looks up
its photo_id against the bundled photo manifest
(aada_explorer.photos.get_photos_for_artefact), and opens
photo_carousel.PhotoCarouselDialog -- which is the only place actual
image bytes are ever fetched, and only for the ONE photo currently
shown in the carousel. See aada_explorer.photos and
qgis_plugin.photo_carousel for the full architecture rationale.

DATA SOURCE RESOLUTION
-------------------------
Prefers a bundled data/master_data.csv, building/caching the runtime
GeoPackage via aada_explorer.runtime_cache, cached under QGIS's profile
settings directory. Falls back to DEV_FALLBACK_GPKG_PATH for dev
checkouts. The photo manifest (data/photo_manifest.json) has NO such
fallback -- photo browsing is simply unavailable (checkbox/button
disabled, with an explanatory status message) if it isn't bundled.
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

# --- Config: dataset resolution -------------------------------------------
PLUGIN_DIR = os.path.dirname(__file__)
BUNDLED_CSV_PATH = os.path.join(PLUGIN_DIR, "data", "master_data.csv")
BUNDLED_PHOTO_MANIFEST_PATH = os.path.join(PLUGIN_DIR, "data", "photo_manifest.json")

DEV_FALLBACK_GPKG_PATH = os.path.expanduser("~/Documents/gisaada/data/aada_runtime.gpkg")

GPKG_LAYER_NAME = "aada_master"

ALL_CATEGORIES_LABEL = "All categories"

PREVIEW_COLUMNS = ["Site id", "Category", "Type", "Municipality"]


class AadaExplorerDockWidget(QDockWidget):

    def __init__(self, parent=None):
        super().__init__("AADA Explorer", parent)
        self.setAllowedAreas(Qt.LeftDockWidgetArea | Qt.RightDockWidgetArea)

        self.provider = None
        self.category_options = [ALL_CATEGORIES_LABEL]
        self.selected_periods = []
        self.selected_area = None         # shapely Polygon/MultiPolygon, or None
        self.current_display_fields = []  # kept in sync with fields_list
        self.current_result = None        # last computed query result (for the fetch button)
        self.photo_manifest = {}          # {base_photo_id: [PhotoReference, ...]}

        self._load_provider()
        self._load_photo_manifest()

        content = QWidget()
        layout = QVBoxLayout()

        # --- Status line (data source state) ---
        self.status_label = QLabel()
        self.status_label.setWordWrap(True)
        layout.addWidget(self.status_label)

        # --- Search box ---
        layout.addWidget(QLabel("Search:"))
        search_row = QHBoxLayout()
        self.search_box = QLineEdit()
        self.search_box.setPlaceholderText("e.g. kirves, comb ware, riihi ...")
        self.search_button = QPushButton("Search")
        search_row.addWidget(self.search_box)
        search_row.addWidget(self.search_button)
        layout.addLayout(search_row)

        # --- Category selector ---
        layout.addWidget(QLabel("Category:"))
        self.category_selector = QComboBox()
        self.category_selector.addItems(self.category_options)
        layout.addWidget(self.category_selector)

        # --- Extra fields shown for the selected category (Phase 1.3 mapping) ---
        layout.addWidget(QLabel("Fields shown for this category (also used as the exported layer's attribute columns):"))
        self.fields_list = QListWidget()
        self.fields_list.setMaximumHeight(100)
        layout.addWidget(self.fields_list)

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
        self.photos_status_label = QLabel(self._photo_status_text)
        self.photos_status_label.setWordWrap(True)
        view_photos_row.addWidget(self.view_photos_button)
        layout.addLayout(view_photos_row)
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
        self.category_selector.currentTextChanged.connect(self._on_category_changed)
        self.timeline.periodSelectionChanged.connect(self._on_period_selection_changed)
        self.clear_timeline_button.clicked.connect(self.timeline.clear_selection)
        self.use_area_button.clicked.connect(self._on_use_selected_area)
        self.use_map_view_button.clicked.connect(self._on_use_map_view)
        self.clear_area_button.clicked.connect(self._clear_area_selection)
        self.clear_all_button.clicked.connect(self.clear_all_filters)
        self.fetch_button.clicked.connect(self.fetch_to_map_layer)
        self.view_photos_button.clicked.connect(self._on_view_photos_clicked)

        # Initialise fields list, timeline density, and run an unfiltered
        # query once, so the panel isn't blank on first open. Does NOT
        # touch the canvas -- the map layer is only ever created via the
        # fetch button, never automatically.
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
        """
        Load the bundled photo manifest, if present. No dev fallback --
        photo browsing is an optional feature that simply stays
        unavailable (checkbox/button disabled) if the manifest isn't
        bundled, unlike the core dataset which the whole plugin depends on.
        """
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
    # Category selector -> Phase 1.3 field mapping
    # ------------------------------------------------------------------

    def _on_category_changed(self, category_text):
        from aada_explorer.category_fields import (
            BASE_FIELDS, get_display_fields_for_category,
        )

        self.fields_list.clear()

        if category_text == ALL_CATEGORIES_LABEL:
            fields = BASE_FIELDS
        else:
            fields = get_display_fields_for_category(category_text)

        self.current_display_fields = list(fields)
        self.fields_list.addItems(fields)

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

        self.search_box.blockSignals(True)
        self.search_box.clear()
        self.search_box.blockSignals(False)

        self.category_selector.blockSignals(True)
        self.category_selector.setCurrentIndex(0)  # ALL_CATEGORIES_LABEL is always index 0
        self.category_selector.blockSignals(False)

        self.fields_list.clear()
        self.current_display_fields = list(BASE_FIELDS)
        self.fields_list.addItems(BASE_FIELDS)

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
        )

        self.current_result = result
        self._update_results_preview(result)
        self.fetch_button.setEnabled(len(result) > 0)

    def _update_results_preview(self, result):
        n = len(result)

        if n == 0:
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

        # Photo browsing: ensure 'photo_id' is on the exported layer if
        # the checkbox is checked -- a free operation (the column
        # already exists in self.current_result; nothing is downloaded
        # here, only the plain schema column is added to the attribute
        # table so the "View photos" button can read it later).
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
        """
        Read the single selected feature on the current active layer,
        look up its photo_id against the bundled manifest, and open
        PhotoCarouselDialog. No image bytes are fetched here -- that
        only happens inside the carousel, lazily, per photo shown.
        """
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