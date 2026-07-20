"""
qgis_plugin.dock_widget
==========================

The AADA Explorer dock widget.

Phase 4.2: search box wired to aada_explorer.query.search_text(), and a
category selector wired to aada_explorer.query.filter_by_category().

Phase 4.3: a custom temporal timeline widget (timeline_widget.py) wired
to aada_explorer.temporal.filter_by_period(), with filter-reactive
density (search+category+area, NOT period selection itself) and
zero-count markers rendered invisible.

Phase 4.4: combined query() results can be converted to a real QGIS map
layer via aada_explorer.export.results_to_geodataframe() and
export_layer(), only on demand.

Query by area: aada_explorer.spatial.filter_by_area, populated either by
selecting polygon feature(s) on an active layer ("Use selected area",
which REFUSES on CRS mismatch rather than guessing) or by the current
map canvas extent ("Use current map view", which AUTO-TRANSFORMS to
EPSG:4326 -- see _on_use_map_view()'s docstring for why these two
sources are treated differently).

USABILITY REVISION (this version)
-------------------------------------
- Fetch button: every click creates a GENUINELY NEW QgsVectorLayer,
  named via aada_explorer.export.build_result_layer_name() from the
  active filters, and never removes any previously fetched layer. The
  user manages their own layer cleanup in the Layers panel. This
  replaces the old single-tracked-output-layer / staleness-tracking
  behaviour entirely -- each fetched layer is a permanent, accurate
  snapshot of the filters at the moment it was fetched.
- "Clear all filters" button resets every filter widget's state in one
  action (direct state manipulation, not via signal cascades, to avoid
  redundant intermediate run_query() calls), then queries once.
- "Use current map view" button reads iface.mapCanvas().extent(),
  transforms it to EPSG:4326 if the canvas/project CRS differs, and
  sets it as the area filter the same way a selected polygon would.
- Three era buttons (Stone Age / Bronze Age / Iron Age) call
  aada_explorer.temporal.get_periods_for_era() and
  PeriodTimelineWidget.select_periods() to let less technically-fluent
  users filter by broad era without knowing the fine-grained sub-period
  names.

DATA SOURCE RESOLUTION
-------------------------
Prefers a bundled data/master_data.csv, building/caching the runtime
GeoPackage via aada_explorer.runtime_cache, cached under QGIS's profile
settings directory. Falls back to DEV_FALLBACK_GPKG_PATH for dev
checkouts.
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

        # --- Era shortcut buttons (select whole Stone/Bronze/Iron Age) ---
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

        # --- Fetch-to-map-layer button ---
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
        self.use_map_view_button.clicked.connect(self._on_use_map_view)
        self.clear_area_button.clicked.connect(self._clear_area_selection)
        self.clear_all_button.clicked.connect(self.clear_all_filters)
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

        return None, (
            "No dataset found.\n\n"
            f"Expected bundled CSV at:\n{BUNDLED_CSV_PATH}\n"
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
        Subset matching search text, category, AND area only --
        deliberately excluding self.selected_periods, so timeline
        density reflects "what would each period additionally narrow
        this down to". Area is grouped with text/category here (a
        narrowing filter set once), not with periods (a multi-select OR
        filter clicked repeatedly).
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
        self.run_query()

    def _on_era_button_clicked(self, era_name):
        """
        Replace the timeline's selection with the given era's full set
        of period columns (aada_explorer.temporal.get_periods_for_era),
        so users unfamiliar with fine-grained sub-period names can still
        filter by broad era in one click.
        """
        from aada_explorer.temporal import get_periods_for_era
        periods = get_periods_for_era(era_name)
        self.timeline.select_periods(periods)  # emits periodSelectionChanged -> run_query

    # ------------------------------------------------------------------
    # Area filter -> aada_explorer.spatial.filter_by_area()
    # ------------------------------------------------------------------

    def _on_use_selected_area(self):
        """
        Read the current selection on the active layer, convert to a
        shapely (Multi)Polygon, store as the area filter. Refuses (clear
        message, no crash) on: no active layer, non-polygon layer, no
        selection, or CRS mismatch -- does NOT auto-reproject, since the
        user explicitly chose this layer and a CRS mismatch is a real
        signal worth surfacing rather than silently working around (see
        _on_use_map_view() for the deliberately different treatment of
        canvas extent, which auto-transforms instead).
        """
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
        """
        Use the current map canvas extent as the area filter. UNLIKE
        _on_use_selected_area(), this AUTO-TRANSFORMS the extent to
        EPSG:4326 if the canvas/project CRS differs, rather than
        refusing -- the canvas CRS is implicit project state the user
        didn't consciously pick FOR THIS PURPOSE, so silently handling
        it matches "give me what I'm currently looking at", whereas
        silently reprojecting a user's deliberately-selected data layer
        (the other case) would hide a real, worth-surfacing mismatch.
        """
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
        """
        Reset every filter widget (search, category, timeline, area) to
        its default state in one action, then re-query once. State is
        manipulated directly (not by triggering each widget's own
        change signal in sequence) specifically to avoid several
        redundant intermediate run_query()/density-refresh calls -- the
        UI only needs to reflect the fully-cleared state once, at the
        end.
        """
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
        """
        Run aada_explorer.query.query() with the current filters and
        refresh ONLY the in-panel preview list + count. Called on every
        filter change; kept intentionally cheap. The canvas map layer is
        a SEPARATE, on-demand action -- see fetch_to_map_layer().
        """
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
        """
        Build a genuinely NEW QgsVectorLayer from self.current_result
        and add it to the project. Never replaces or removes a
        previously fetched layer -- the user manages their own layer
        cleanup in the Layers panel. The layer's name is generated from
        the currently active filters via
        aada_explorer.export.build_result_layer_name(), so repeated
        fetches with different filters are distinguishable at a glance.
        """
        if self.current_result is None or len(self.current_result) == 0:
            self.fetch_status_label.setText("Nothing to fetch -- 0 results.")
            return

        from aada_explorer.export import (
            results_to_geodataframe, export_layer, build_result_layer_name,
        )

        gdf = results_to_geodataframe(self.current_result)
        columns = self._export_columns(self.current_result)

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