"""
qgis_plugin.dock_widget
==========================

The AADA Explorer dock widget.

Phase 4.2: search box wired to aada_explorer.query.search_text(), and a
category selector wired to aada_explorer.query.filter_by_category().

Phase 4.3: a custom temporal timeline widget (timeline_widget.py) wired
to aada_explorer.temporal.filter_by_period(), with filter-reactive
density (search+category only, not period selection itself) and
zero-count markers rendered invisible.

Phase 4.4: combined query() results can be converted to a real QGIS map
layer via aada_explorer.export.results_to_geodataframe() and
export_layer().

PERFORMANCE REVISION (post-4.4): map layer generation is no longer tied
to every filter change. Building a real QgsVectorLayer with a QgsFeature
per row is comparatively expensive on a large result set, and doing it
on every keystroke/click was hurting responsiveness even on fast
machines. The IN-PANEL preview list + count still update live on every
filter change (cheap -- just short strings for up to 200 rows), but the
CANVAS layer is now only (re)built when the user explicitly clicks
"Fetch results to map layer". A small status line next to that button
tracks whether the current canvas layer (if any) still reflects the
live filters, or has gone stale because filters changed since the last
fetch -- it does NOT auto-refresh; the user decides when a re-fetch is
worth the cost.

"Zoom to results" was deliberately NOT implemented -- QGIS's own
built-in "Zoom to Layer" already covers this once a layer exists on the
canvas.

DATA SOURCE RESOLUTION
-------------------------
Prefers a bundled data/master_data.csv (shipped inside this plugin,
see build_plugin_zip.py), building/caching the runtime GeoPackage via
aada_explorer.runtime_cache.get_or_build_runtime_geopackage(), cached
under QGIS's own profile settings directory. Falls back to
DEV_FALLBACK_GPKG_PATH for running out of a dev checkout before data/
has been bundled.
"""

import os

from qgis.PyQt.QtWidgets import (
    QDockWidget, QWidget, QVBoxLayout, QHBoxLayout,
    QLabel, QLineEdit, QComboBox, QListWidget, QPushButton, QScrollArea,
)
from qgis.PyQt.QtCore import Qt
from qgis.core import QgsProject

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
            "Time period (marker size reflects your current search/category "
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
        self.fetch_button.clicked.connect(self.fetch_to_map_layer)

        # Initialise fields list, timeline density, and run an unfiltered
        # query once, so the panel isn't blank on first open. This does
        # NOT touch the canvas -- the map layer is only ever created via
        # the fetch button, never automatically.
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
        """
        Decide where the runtime GeoPackage comes from, preferring the
        bundled master_data.csv over the dev-only fallback GeoPackage.
        Returns (path_or_None, status_text).
        """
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
        """
        Called whenever search text or category changes. Recomputes the
        timeline density and re-runs the (cheap) preview query. Does NOT
        touch the canvas layer -- see run_query()'s docstring.
        """
        self._refresh_timeline_density()
        self.run_query()

    # ------------------------------------------------------------------
    # Timeline -> aada_explorer.temporal.filter_by_period()
    # ------------------------------------------------------------------

    def _current_text_and_category_filtered_data(self):
        from aada_explorer.query import query as combined_query

        text = self.search_box.text().strip()
        category = self.category_selector.currentText()

        return combined_query(
            self.provider.data,
            text=text if text else None,
            categories=None if category == ALL_CATEGORIES_LABEL else category,
        )

    def _refresh_timeline_density(self):
        from aada_explorer.temporal import get_period_density, PERIOD_ORDER

        if self.provider is None:
            density = {p: 0 for p in PERIOD_ORDER}
        else:
            filtered = self._current_text_and_category_filtered_data()
            density_series = get_period_density(filtered, include_unspecified=False)
            density = density_series.to_dict()

        self.timeline.set_density(density)

    def _on_period_selection_changed(self, selected_periods):
        self.selected_periods = selected_periods
        # Deliberately NOT calling _refresh_timeline_density() here --
        # density is driven by search+category only. Still refreshes
        # the (cheap) preview query; canvas layer stays untouched.
        self.run_query()

    # ------------------------------------------------------------------
    # Combined search + category + period query -> IN-PANEL PREVIEW ONLY
    # ------------------------------------------------------------------

    def run_query(self):
        """
        Run aada_explorer.query.query() with the current filters and
        refresh ONLY the in-panel preview list + count. This is called
        on every filter change and is kept intentionally cheap (no
        QgsFeature construction, no canvas interaction).

        The canvas map layer is a SEPARATE, on-demand action -- see
        fetch_to_map_layer(), triggered only by the "Fetch results to
        map layer" button. Every call here marks the existing map layer
        (if any) as stale, since the live filters have now diverged from
        whatever was last fetched.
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
        )

        self.current_result = result
        self._update_results_preview(result)

        self.fetch_button.setEnabled(len(result) > 0)
        self._mark_map_layer_stale()

    def _update_results_preview(self, result):
        """In-panel preview list + count, including empty-state text."""
        n = len(result)

        if n == 0:
            self.results_count_label.setText(
                "Results: 0 -- no matching artefacts for the current "
                "search / category / period filters. Try widening one "
                "of them."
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
    # Fetch-to-map-layer (on-demand, expensive step -- performance fix)
    # ------------------------------------------------------------------

    def _mark_map_layer_stale(self):
        """
        Called whenever filters change. Does not touch the canvas layer
        itself -- only updates the status text next to the fetch button,
        so the user knows the currently-displayed map layer (if any) no
        longer reflects the live filters.
        """
        if self.output_layer_id is not None:
            self.map_layer_is_stale = True
            self.fetch_status_label.setText(
                "Map layer is out of date with current filters -- click Fetch to update."
            )
        else:
            self.map_layer_is_stale = False
            self.fetch_status_label.setText("")

    def fetch_to_map_layer(self):
        """
        Build (or replace) the single tracked "AADA Explorer results"
        canvas layer from self.current_result -- the LAST computed
        preview query result, i.e. exactly what's currently shown in the
        in-panel preview list/count. This is the only place
        results_to_geodataframe()/export_layer() get called, and only
        runs when the user explicitly clicks the fetch button.
        """
        if self.current_result is None or len(self.current_result) == 0:
            self._remove_output_layer()
            self.fetch_status_label.setText("Nothing to fetch -- 0 results.")
            return

        from aada_explorer.export import results_to_geodataframe, export_layer

        gdf = results_to_geodataframe(self.current_result)
        columns = self._export_columns(self.current_result)
        new_layer = export_layer(gdf, OUTPUT_LAYER_NAME, columns=columns)

        # Remove the previous version of our tracked output layer (if
        # any) BEFORE adding the new one, so there is always exactly one
        # "AADA Explorer results" layer on the canvas.
        self._remove_output_layer()

        QgsProject.instance().addMapLayer(new_layer)
        self.output_layer_id = new_layer.id()
        self.map_layer_is_stale = False
        self.fetch_status_label.setText(
            f"Map layer up to date ({len(self.current_result)} features)."
        )

    def _export_columns(self, result):
        """
        Attribute columns for the exported layer: whatever's currently
        shown in the "Fields shown for this category" list, intersected
        with what's actually present in the result, falling back to
        aada_explorer.export.DEFAULT_ATTRIBUTE_COLUMNS if empty.
        """
        from aada_explorer.export import DEFAULT_ATTRIBUTE_COLUMNS

        columns = [c for c in self.current_display_fields if c in result.columns]
        if not columns:
            columns = [c for c in DEFAULT_ATTRIBUTE_COLUMNS if c in result.columns]
        return columns

    def _remove_output_layer(self):
        """Remove our previously tracked output layer from the project,
        if it still exists there (it may have been removed manually by
        the user in the Layers panel in the meantime, which is fine)."""
        if self.output_layer_id is None:
            return
        project = QgsProject.instance()
        if project.mapLayer(self.output_layer_id) is not None:
            project.removeMapLayer(self.output_layer_id)
        self.output_layer_id = None
        self.map_layer_is_stale = False