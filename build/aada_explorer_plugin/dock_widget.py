"""
qgis_plugin.dock_widget
==========================

The AADA Explorer dock widget.

Phase 4.2: search box wired to aada_explorer.query.search_text(), and a
category selector wired to aada_explorer.query.filter_by_category().

Phase 4.3: a custom temporal timeline widget (timeline_widget.py) wired
to aada_explorer.temporal.filter_by_period(), with filter-reactive
density (search+category only, not period selection itself -- see that
section's docstring below) and zero-count markers rendered invisible.

Phase 4.4: combined query() results are now converted to a real QGIS
map layer via aada_explorer.export.results_to_geodataframe() and
export_layer(), added to the current QGIS project/canvas, and kept in
sync (replaced in place) on every filter change. Results count /
empty-state messaging covers both the preview list and the map layer's
presence. "Zoom to results" was deliberately NOT implemented here --
QGIS's own built-in "Zoom to Layer" (right-click the layer in the Layers
panel, or the toolbar button) already does this once the layer exists on
the canvas; adding a custom equivalent would just duplicate existing
QGIS functionality.

ATTRIBUTE COLUMNS FOR THE EXPORTED LAYER
-------------------------------------------
The exported layer's attribute columns are taken from whatever is
currently shown in the "Fields shown for this category" list (see
_on_category_changed), rather than a separate hardcoded choice. This
keeps the UI's stated field list and the actual exported layer's
attribute table in agreement -- what you're told you'll see is what you
get. Falls back to aada_explorer.export.DEFAULT_ATTRIBUTE_COLUMNS if,
for any reason, the fields list is empty.

TIMELINE DENSITY IS FILTER-REACTIVE (post-4.3 revision)
----------------------------------------------------------
The timeline's marker sizes (density) are recomputed from the rows
matching the CURRENT search text + category selection -- NOT the full
dataset, and NOT including the current period selection itself. See
_refresh_timeline_density()'s docstring for the full rationale.

DATA SOURCE CONFIG
--------------------
GPKG_PATH below points at the Phase 1.4 runtime GeoPackage. Edit this
constant to match wherever you've built that file via your notebook.
"""

import os

from qgis.PyQt.QtWidgets import (
    QDockWidget, QWidget, QVBoxLayout, QHBoxLayout,
    QLabel, QLineEdit, QComboBox, QListWidget, QPushButton, QScrollArea,
)
from qgis.PyQt.QtCore import Qt
from qgis.core import QgsProject

from .timeline_widget import PeriodTimelineWidget

# --- Config: edit this to point at your actual runtime GeoPackage --------
GPKG_PATH = os.path.expanduser("~/Documents/gisaada/data/aada_runtime.gpkg")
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

        # --- Results count / empty-state messaging (Phase 4.4) ---
        self.results_count_label = QLabel("Results: -")
        layout.addWidget(self.results_count_label)

        # --- Results preview (lightweight, in-panel; the real output
        #     lives on the canvas as a QGIS layer, see run_query()) ---
        self.results_list = QListWidget()
        layout.addWidget(self.results_list)

        layout.addStretch()
        content.setLayout(layout)
        self.setWidget(content)

        # --- Wiring ---
        self.search_button.clicked.connect(self._on_search_or_category_changed)
        self.search_box.returnPressed.connect(self._on_search_or_category_changed)
        self.category_selector.currentTextChanged.connect(self._on_category_changed)
        self.timeline.periodSelectionChanged.connect(self._on_period_selection_changed)
        self.clear_timeline_button.clicked.connect(self.timeline.clear_selection)

        # Initialise fields list, timeline density, and run an unfiltered
        # query once, so the panel (and the canvas layer) isn't blank/
        # stale on first open.
        self._on_category_changed(self.category_selector.currentText())

    # ------------------------------------------------------------------
    # Data source setup
    # ------------------------------------------------------------------

    def _load_provider(self):
        from aada_explorer.category_fields import CATEGORY_FIELD_MAP

        if not os.path.isfile(GPKG_PATH):
            self.provider = None
            self.category_options = [ALL_CATEGORIES_LABEL] + sorted(CATEGORY_FIELD_MAP.keys())
            self._status_text = (
                f"No runtime GeoPackage found at:\n{GPKG_PATH}\n\n"
                "Build it first via notebooks/explore_master_data.ipynb "
                "(aada_explorer.geometry.save_runtime_geopackage), then "
                "reopen this panel."
            )
            return

        try:
            from aada_explorer import LocalCsvProvider
            self.provider = LocalCsvProvider(GPKG_PATH, layer_name=GPKG_LAYER_NAME)
            real_categories = sorted(self.provider.data["Category"].dropna().unique().tolist())
            self.category_options = [ALL_CATEGORIES_LABEL] + real_categories
            self._status_text = f"Loaded {len(self.provider.data)} rows from:\n{GPKG_PATH}"
        except Exception as exc:
            self.provider = None
            self.category_options = [ALL_CATEGORIES_LABEL] + sorted(CATEGORY_FIELD_MAP.keys())
            self._status_text = f"Failed to load GeoPackage:\n{exc}"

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
        Called whenever search text or category changes. Recomputes BOTH
        the timeline density (based on text+category only) and re-runs
        the combined query (which additionally applies the current
        period selection), which now also refreshes the canvas layer.
        """
        self._refresh_timeline_density()
        self.run_query()

    # ------------------------------------------------------------------
    # Timeline -> aada_explorer.temporal.filter_by_period() (Phase 4.3)
    # ------------------------------------------------------------------

    def _current_text_and_category_filtered_data(self):
        """
        Return the subset of self.provider.data matching the current
        search text and category selection ONLY -- deliberately NOT
        applying self.selected_periods, so the timeline density reflects
        "what would each period additionally narrow this down to",
        rather than collapsing around whichever periods are already
        selected.
        """
        from aada_explorer.query import query as combined_query

        text = self.search_box.text().strip()
        category = self.category_selector.currentText()

        return combined_query(
            self.provider.data,
            text=text if text else None,
            categories=None if category == ALL_CATEGORIES_LABEL else category,
        )

    def _refresh_timeline_density(self):
        """
        Recompute per-period counts -- against the current search+category
        filter, NOT the full dataset and NOT including period selection
        -- and push them into the timeline widget's marker sizes.
        """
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
        # density is driven by search+category only (see that method's
        # docstring). Still refreshes the results/canvas layer.
        self.run_query()

    # ------------------------------------------------------------------
    # Combined search + category + period query -> canvas layer (4.4)
    # ------------------------------------------------------------------

    def run_query(self):
        """
        Run aada_explorer.query.query() with the current search text,
        selected category, and selected periods (AND logic across all
        three, consistent with Phase 2.5), then:
          - refresh the in-panel results preview list + count
            (empty-state messaging included), and
          - refresh the single tracked output layer on the QGIS canvas
            via results_to_geodataframe() + export_layer(), replacing
            it in place rather than accumulating duplicate layers.
        """
        self.status_label.setText(self._status_text)

        if self.provider is None:
            self.results_count_label.setText("Results: - (no data loaded)")
            self.results_list.clear()
            self._remove_output_layer()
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

        self._update_results_preview(result)
        self._update_canvas_layer(result)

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

    def _export_columns(self, result):
        """
        Attribute columns for the exported layer: whatever's currently
        shown in the "Fields shown for this category" list, intersected
        with what's actually present in the result (defensive, in case
        of any schema drift), falling back to
        aada_explorer.export.DEFAULT_ATTRIBUTE_COLUMNS if that list is
        somehow empty.
        """
        from aada_explorer.export import DEFAULT_ATTRIBUTE_COLUMNS

        columns = [c for c in self.current_display_fields if c in result.columns]
        if not columns:
            columns = [c for c in DEFAULT_ATTRIBUTE_COLUMNS if c in result.columns]
        return columns

    def _update_canvas_layer(self, result):
        """
        Replace the single tracked "AADA Explorer results" layer on the
        canvas with one built from the current query result. Zero
        results removes the layer entirely (empty-state on the canvas,
        not just in the panel) rather than leaving a stale prior layer
        that looks like it's still showing something valid.
        """
        if len(result) == 0:
            self._remove_output_layer()
            return

        from aada_explorer.export import results_to_geodataframe, export_layer

        gdf = results_to_geodataframe(result)
        columns = self._export_columns(result)
        new_layer = export_layer(gdf, OUTPUT_LAYER_NAME, columns=columns)

        # Remove the previous version of our tracked output layer (if
        # any) BEFORE adding the new one, so there is always exactly one
        # "AADA Explorer results" layer on the canvas, never a growing
        # pile of stale ones from earlier queries.
        self._remove_output_layer()

        QgsProject.instance().addMapLayer(new_layer)
        self.output_layer_id = new_layer.id()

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