"""
qgis_plugin.dock_widget
==========================

The AADA Explorer dock widget.

Phase 4.2: search box wired to aada_explorer.query.search_text(), and a
category selector wired to aada_explorer.query.filter_by_category().

Phase 4.3: a custom temporal timeline widget (timeline_widget.py) wired
to aada_explorer.temporal.filter_by_period(), with filter-reactive
density (search+category+area, NOT period selection itself -- see
_refresh_timeline_density()'s docstring) and zero-count markers
rendered invisible.

Phase 4.4: combined query() results can be converted to a real QGIS map
layer via aada_explorer.export.results_to_geodataframe() and
export_layer(), only on demand (see PERFORMANCE REVISION below).

QUERY BY AREA (post-4.4 addition)
------------------------------------
Adds a polygon mask filter, wired to aada_explorer.spatial.filter_by_area
via query()'s `area` parameter. Implementation choice ("Option A" from
the design discussion): rather than a custom canvas drawing tool, the
user selects one or more polygon feature(s) on ANY currently-active
polygon layer in the Layers panel (using QGIS's own mature, native
digitizing/selection tools) and clicks "Use selected area" here. This
reuses QGIS's existing selection tools instead of reimplementing
canvas drawing, and keeps aada_explorer.spatial free of any PyQGIS
dependency -- the QgsGeometry -> shapely conversion happens entirely in
this file, at the same PyQGIS/pure-Python boundary export.py already
established for the reverse direction.

CRS is NOT auto-reprojected here -- per project decision, the user is
responsible for supplying the polygon already in the correct CRS
(EPSG:4326). If the active layer's CRS doesn't match, _on_use_selected_area
refuses with an actionable message rather than guessing or silently
transforming.

PERFORMANCE REVISION (post-4.4): map layer generation is NOT tied to
every filter change. Building a real QgsVectorLayer with a QgsFeature
per row is comparatively expensive on a large result set. The IN-PANEL
preview list + count update live on every filter change (search,
category, period, AND area), but the CANVAS layer is only (re)built when
the user explicitly clicks "Fetch results to map layer".

DATA SOURCE RESOLUTION
-------------------------
Prefers a bundled data/master_data.csv (shipped inside this plugin),
building/caching the runtime GeoPackage via
aada_explorer.runtime_cache.get_or_build_runtime_geopackage(), cached
under QGIS's own profile settings directory. Falls back to
DEV_FALLBACK_GPKG_PATH for running out of a dev checkout.
"""

import os

from qgis.PyQt.QtWidgets import (
    QDockWidget, QWidget, QVBoxLayout, QHBoxLayout,
    QLabel, QLineEdit, QComboBox, QListWidget, QPushButton, QScrollArea,
)
from qgis.PyQt.QtCore import Qt
from qgis.core import QgsProject, QgsWkbTypes

from .timeline_widget import PeriodTimelineWidget

# --- Config: dataset resolution -------------------------------------------
PLUGIN_DIR = os.path.dirname(__file__)
BUNDLED_CSV_PATH = os.path.join(PLUGIN_DIR, "data", "master_data.csv")

DEV_FALLBACK_GPKG_PATH = os.path.expanduser("~/Documents/gisaada/data/aada_runtime.gpkg")

GPKG_LAYER_NAME = "aada_master"

ALL_CATEGORIES_LABEL = "All categories"

PREVIEW_COLUMNS = ["Site id", "Category", "Type", "Municipality"]

# Name used for the single, kept-in-sync output layer on the QGIS canvas.
OUTPUT_LAYER_NAME = "AADA Explorer results"


class AadaExplorerDockWidget(QDockWidget):

    def __init__(self, parent=None):
        super().__init__("AADA Explorer", parent)
        self.setAllowedAreas(Qt.LeftDockWidgetArea | Qt.RightDockWidgetArea)

        self.provider = None
        self.category_options = [ALL_CATEGORIES_LABEL]
        self.selected_periods = []
        self.selected_area = None         # shapely Polygon/MultiPolygon, or None
        self.current_display_fields = []  # kept in sync with fields_list
        self.output_layer_id = None       # QGIS layer id of our tracked output layer
        self.current_result = None        # last computed query result (for the fetch button)
        self.map_layer_is_stale = False   # True once filters changed since last fetch

        self._load_provider()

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

        # --- Temporal timeline (Phase 4.3) ---
        layout.addWidget(QLabel(
            "Time period (marker size reflects your current search/category/area "
            "filters; click markers to filter further, click again to clear):"
        ))
        from aada_explorer.temporal import PERIOD_ORDER
        self.timeline = PeriodTimelineWidget(PERIOD_ORDER)

        timeline_scroll = QScrollArea()
        timeline_scroll.setWidget(self.timeline)
        timeline_scroll.setWidgetResizable(False)
        timeline_scroll.setFixedHeight(90)
        layout.addWidget(timeline_scroll)

        self.clear_timeline_button = QPushButton("Clear period selection")
        layout.addWidget(self.clear_timeline_button)

        # --- Area filter (query by area) ---
        layout.addWidget(QLabel(
            "Area filter: select polygon feature(s) on the active layer in "
            "the Layers panel, then click Use selected area:"
        ))
        area_row = QHBoxLayout()
        self.use_area_button = QPushButton("Use selected area")
        self.clear_area_button = QPushButton("Clear area filter")
        area_row.addWidget(self.use_area_button)
        area_row.addWidget(self.clear_area_button)
        layout.addLayout(area_row)

        self.area_status_label = QLabel("No area filter applied.")
        self.area_status_label.setWordWrap(True)
        layout.addWidget(self.area_status_label)

        # --- Results count / empty-state messaging ---
        self.results_count_label = QLabel("Results: -")
        layout.addWidget(self.results_count_label)

        # --- Results preview (lightweight, in-panel, always live) ---
        self.results_list = QListWidget()
        layout.addWidget(self.results_list)

        # --- Fetch-to-map-layer button (performance fix) ---
        fetch_row = QHBoxLayout()
        self.fetch_button = QPushButton("Fetch results to map layer")
        self.fetch_status_label = QLabel("")
        fetch_row.addWidget(self.fetch_button)
        fetch_row.addWidget(self.fetch_status_label)
        layout.addLayout(fetch_row)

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
        self.clear_area_button.clicked.connect(self._clear_area_selection)
        self.fetch_button.clicked.connect(self.fetch_to_map_layer)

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
        """
        Return the subset of self.provider.data matching the current
        search text, category, AND area selection -- deliberately NOT
        applying self.selected_periods, so the timeline density reflects
        "what would each period additionally narrow this down to",
        rather than collapsing around whichever periods are already
        selected. Area is grouped with text/category here (a single
        narrowing filter the user sets once), not with periods (a
        multi-select OR filter clicked repeatedly) -- see this dock
        widget's module docstring.
        """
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
        # Deliberately NOT calling _refresh_timeline_density() here --
        # density is driven by search+category+area only. Still
        # refreshes the (cheap) preview query; canvas layer stays
        # untouched.
        self.run_query()

    # ------------------------------------------------------------------
    # Area filter -> aada_explorer.spatial.filter_by_area()
    # ------------------------------------------------------------------

    def _on_use_selected_area(self):
        """
        Read the current selection on the active layer in the Layers
        panel, convert it to a shapely (Multi)Polygon, and store it as
        the active area filter. Refuses (with a clear message, no
        crash) if: there's no active layer, it's not a polygon layer,
        nothing is selected on it, or its CRS doesn't match the working
        CRS (EPSG:4326) -- per project decision, this function does NOT
        auto-reproject; the user is expected to reproject the source
        layer first if needed.
        """
        from qgis.utils import iface
        from aada_explorer.geometry import WORKING_EPSG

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

        expected_authid = f"EPSG:{WORKING_EPSG}"
        layer_crs_authid = active_layer.crs().authid()
        if layer_crs_authid != expected_authid:
            self.area_status_label.setText(
                f"Layer CRS is {layer_crs_authid}, but {expected_authid} is "
                "required. Reproject the layer to EPSG:4326 first (Layer "
                "Properties > Source, or 'Reproject Layer' in the "
                "Processing Toolbox), then try again."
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
        self._on_search_or_category_changed()  # refreshes density + preview

    def _clear_area_selection(self):
        if self.selected_area is None:
            return
        self.selected_area = None
        self.area_status_label.setText("No area filter applied.")
        self._on_search_or_category_changed()

    # ------------------------------------------------------------------
    # Combined search + category + period + area query -> IN-PANEL PREVIEW
    # ------------------------------------------------------------------

    def run_query(self):
        """
        Run aada_explorer.query.query() with the current filters and
        refresh ONLY the in-panel preview list + count. This is called
        on every filter change and is kept intentionally cheap.

        The canvas map layer is a SEPARATE, on-demand action -- see
        fetch_to_map_layer().
        """
        self.status_label.setText(self._status_text)

        if self.provider is None:
            self.current_result = None
            self.results_count_label.setText("Results: - (no data loaded)")
            self.results_list.clear()
            self.fetch_button.setEnabled(False)
            self.fetch_status_label.setText("")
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
        self._mark_map_layer_stale()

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
    # Fetch-to-map-layer (on-demand, expensive step)
    # ------------------------------------------------------------------

    def _mark_map_layer_stale(self):
        if self.output_layer_id is not None:
            self.map_layer_is_stale = True
            self.fetch_status_label.setText(
                "Map layer is out of date with current filters -- click Fetch to update."
            )
        else:
            self.map_layer_is_stale = False
            self.fetch_status_label.setText("")

    def fetch_to_map_layer(self):
        if self.current_result is None or len(self.current_result) == 0:
            self._remove_output_layer()
            self.fetch_status_label.setText("Nothing to fetch -- 0 results.")
            return

        from aada_explorer.export import results_to_geodataframe, export_layer

        gdf = results_to_geodataframe(self.current_result)
        columns = self._export_columns(self.current_result)
        new_layer = export_layer(gdf, OUTPUT_LAYER_NAME, columns=columns)

        self._remove_output_layer()

        QgsProject.instance().addMapLayer(new_layer)
        self.output_layer_id = new_layer.id()
        self.map_layer_is_stale = False
        self.fetch_status_label.setText(
            f"Map layer up to date ({len(self.current_result)} features)."
        )

    def _export_columns(self, result):
        from aada_explorer.export import DEFAULT_ATTRIBUTE_COLUMNS

        columns = [c for c in self.current_display_fields if c in result.columns]
        if not columns:
            columns = [c for c in DEFAULT_ATTRIBUTE_COLUMNS if c in result.columns]
        return columns

    def _remove_output_layer(self):
        if self.output_layer_id is None:
            return
        project = QgsProject.instance()
        if project.mapLayer(self.output_layer_id) is not None:
            project.removeMapLayer(self.output_layer_id)
        self.output_layer_id = None
        self.map_layer_is_stale = False