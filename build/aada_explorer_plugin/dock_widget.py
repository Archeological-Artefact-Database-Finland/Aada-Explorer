"""
qgis_plugin.dock_widget
==========================

The AADA Explorer dock widget.

Search (free-text box scoped to checkbox-selected fields, tip label,
Search button placed below "Clear all filters"), category selector,
temporal timeline with era shortcut buttons, on-demand map layer
fetching, "Clear all filters", and photo browsing are as in prior
revisions -- see each section's own comments.

AREA FILTER AS A DROPDOWN (this version)
--------------------------------------------
The three separate buttons ("Use selected area", "Use current map
view", "Clear area filter") are replaced by ONE QComboBox
(area_action_selector) acting as an ACTION PICKER, not a persistent
state display: selecting an item immediately performs that action,
wired via QComboBox.activated[str] rather than currentIndexChanged/
currentTextChanged specifically because `activated` fires on every user
selection -- including re-selecting the item that's already current --
so re-picking "Use selected area" after changing your polygon selection
on the canvas correctly re-runs the lookup.

If an action fails (no active layer, wrong CRS, no selection, etc.),
the dropdown is snapped back to "Clear area filter" so it never
visually claims an area filter is active that isn't. KNOWN
SIMPLIFICATION: if a DIFFERENT area filter was already successfully
applied before a new, failing attempt, that previous filter remains
technically active (self.selected_area is untouched by a failed
attempt) even though the dropdown now displays "Clear area filter" --
the area_status_label text is authoritative over the dropdown's
display in that edge case.

_on_use_selected_area() / _on_use_map_view() now return True/False
(success/failure) specifically so _on_area_action_selected() can react
correctly; their internal logic/messages are otherwise unchanged.

CATEGORY DROPDOWN: CLICK-ONLY SELECTION
-------------------------------------------
category_selector is a NoWheelComboBox (defined below), not a plain
QComboBox. A stock QComboBox changes its selected value on a mouse
wheel scroll even when the user is just scrolling the surrounding
panel and the cursor happens to be sitting over the dropdown -- easy
to trigger by accident on a content-heavy panel like this one, and it
silently changes the active category filter with no confirmation.
NoWheelComboBox ignores wheel events entirely (event.ignore(), not
accept()), so the scroll passes through to the outer QScrollArea
instead of changing the dropdown; the category can still be changed
normally by clicking it open, exactly as before. The same class would
work for area_action_selector too if the same accidental-scroll
problem ever shows up there.

SMALLER WINDOW SUPPORT
--------------------------
The whole panel is wrapped in an outer, resizable QScrollArea (see
__init__'s end) rather than set as the dock's widget directly -- the
standard Qt pattern for letting a content-heavy panel be resized
smaller than its natural stacked-content size, with a scrollbar picking
up whatever doesn't fit. This was not tested against QGIS's live
docking system by the author of this code and is a best-effort fix,
not a verified one.

DARK MODE BUTTON TEXT
-------------------------
A stylesheet rule (`QPushButton { color: palette(button-text); }`) is
applied at the panel-root level so button text follows the active Qt
palette's ButtonText role, rather than staying pinned to black (as
observed under QGIS's dark theme, while QLabel text correctly followed
the theme already). Era buttons additionally get a smaller
font-size/padding stylesheet (declutter request) -- this coexists fine
with the palette-color rule since they target different CSS properties.

DATA SOURCE RESOLUTION
-------------------------
Prefers a bundled data/master_data.csv, building/caching the runtime
GeoPackage via aada_explorer.runtime_cache, cached under QGIS's profile
settings directory. Falls back to DEV_FALLBACK_GPKG_PATH for dev
checkouts. The photo manifest (data/photo_manifest.json) has no such
fallback -- photo browsing is simply unavailable if it isn't bundled.

PHOTO BROWSING: MULTI-FEATURE SELECTION
--------------------------------------------
_on_view_photos_clicked() no longer requires exactly one selected
feature. Dense sites routinely have many artefact points stacked on
(near-)identical coordinates, so a rubber-band or shift-click selection
picking up several points at once is the normal case, not a mistake.
The requirement is now that every selected feature shares the SAME
Site id -- the browser opens for that one site regardless of how many
of its points were selected. Selecting features that span more than
one site is still rejected (there'd be no single site to open), with a
message naming the sites involved so the user can narrow the selection.

The site browser also no longer requires photos to be useful: it lists
every artefact at the site (see _get_site_artefacts()), not only ones
with a photo in the manifest, and each artefact carries the extended
detail columns from photo_carousel.DETAIL_FIELDS (Ajoitusperuste,
Finnish-language typology/decoration notes, Iron Age site-context
flags) that PhotoCarouselDialog now shows in a table next to the photo
-- or next to a "no photo available" placeholder, for artefacts that
don't have one. This means the button (self.view_photos_button, "View
site artefacts") is enabled whenever a dataset is loaded, independent
of whether a photo manifest is bundled at all.

Each artefact dict also carries a derived "Sub-period" field (see
_derive_sub_period_label()) -- which PERIOD_ORDER column(s), if any,
are flagged true for that row, or the same Phase-based fallback label
aada_explorer.temporal.get_period_density() uses for rows with no flag
set. site_artefact_browser.py's table shows this as its own column.
"""

import os

from qgis.PyQt.QtWidgets import (
    QDockWidget, QWidget, QVBoxLayout, QHBoxLayout,
    QLabel, QLineEdit, QComboBox, QListWidget, QPushButton, QScrollArea,
    QCheckBox,
)
from qgis.PyQt.QtCore import Qt
from qgis.core import Qgis, QgsProject

from .timeline_widget import PeriodTimelineWidget
from .photo_carousel import PhotoCarouselDialog, DETAIL_FIELDS
from .site_artefact_browser import SiteArtefactListDialog

from qgis.PyQt.QtWidgets import QDialog, QLineEdit as _QLineEdit, QFormLayout, QDialogButtonBox

VIEW_ARTEFACTS_HELP_TEXT = (
    "To browse every artefact found at one site:\n"
    "1. Click 'Fetch results to map layer' so the finds are on the map.\n"
    "2. Click that layer in the Layers panel to make it the active layer.\n"
    "3. With a QGIS selection tool, select one or more points at the site "
    "you are interested in. Any point at the site works, and selecting "
    "several points from the same site is fine.\n"
    "4. Click 'View artefacts for selected site'.\n\n"
    "A table lists every artefact recorded at that site, not only the ones "
    "that matched your search. Click a column header to sort, type in the "
    "filter box to narrow the rows, double-click a row to see its details "
    "and photos, and use 'Export to CSV' to save the rows currently shown."
)


# --- Config: dataset resolution -------------------------------------------
PLUGIN_DIR = os.path.dirname(__file__)
BUNDLED_CSV_PATH = os.path.join(PLUGIN_DIR, "data", "master_data.csv")
BUNDLED_PHOTO_MANIFEST_PATH = os.path.join(PLUGIN_DIR, "data", "photo_manifest.json")

DEV_FALLBACK_GPKG_PATH = os.path.expanduser("~/Documents/gisaada/data/aada_runtime.gpkg")

GPKG_LAYER_NAME = "aada_master"

ALL_CATEGORIES_LABEL = "All categories"

PREVIEW_COLUMNS = ["Site id", "Site name", "Category", "Type", "Municipality"]

SEARCH_TIP_TEXT = (
    "Search matches partial text, case-insensitively by default (e.g. "
    "'Axe' matches 'axe'). Combine terms with AND / OR, use parentheses "
    "to group them (e.g. 'axe AND (bronze OR iron)'), \"quote text\" for "
    "an exact case-sensitive match, and * as a wildcard for any text "
    "(e.g. 'kirv*es'). A museum number like 'KM 6746_3' or just '6746' "
    "searches Collection/Main number/Subnumber directly, regardless of "
    "which fields are checked below."
)

# --- Area filter dropdown options (see module docstring) -------------------
AREA_ACTION_CLEAR = "Clear area filter"
AREA_ACTION_USE_SELECTED = "Use selected area"
AREA_ACTION_USE_MAP_VIEW = "Use current map view"
AREA_ACTION_OPTIONS = [AREA_ACTION_CLEAR, AREA_ACTION_USE_SELECTED, AREA_ACTION_USE_MAP_VIEW]

BUTTON_TEXT_FOLLOWS_PALETTE_STYLESHEET = "QPushButton { color: palette(button-text); }"

# --- Outer resizable-panel minimum size (see module docstring) -------------
PANEL_MIN_WIDTH = 220
PANEL_MIN_HEIGHT = 200


class NoWheelComboBox(QComboBox):
    """
    A QComboBox that ignores mouse wheel events -- see module
    docstring's "CATEGORY DROPDOWN: CLICK-ONLY SELECTION". Calling
    event.ignore() (rather than just not overriding wheelEvent, which
    would accept()) lets the event bubble up to the parent widget, so
    scrolling over this dropdown scrolls the enclosing QScrollArea
    instead of doing nothing at all or changing the selection.
    """

    def wheelEvent(self, event):
        event.ignore()


def _is_flag_true(value) -> bool:
    """
    NaN/None-safe, format-tolerant boolean check for a period-flag
    column -- values can arrive as an actual bool, a numeric 1/0, or a
    string like "TRUE"/"x" depending on how far upstream they've been
    coerced by schema.py. `bool(value)` alone is NOT safe here: a NaN
    float is truthy in Python, so a missing/unset flag would otherwise
    be misread as present.
    """
    if value is None:
        return False
    try:
        if value != value:  # NaN != NaN
            return False
    except Exception:
        pass
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    text = str(value).strip().lower()
    return text in ("true", "1", "1.0", "yes", "x")


def _derive_sub_period_label(row) -> str:
    """
    Work out which sub-period (one of aada_explorer.temporal.PERIOD_ORDER,
    e.g. "Viking period" or "n2") a find belongs to -- the Phase column
    alone only says Stone/Bronze/Iron Age, not which sub-period within
    it, and that finer dating isn't otherwise surfaced anywhere in the
    site artefact table.

    A row can have more than one period flag set at once -- the schema
    doesn't enforce exclusivity (see aada_explorer.temporal's own
    module docstring) -- so every flagged period is listed,
    comma-separated, rather than picking one arbitrarily.

    Falls back to the same "{Phase label} — {Ajoitusperuste}" /
    "{Phase label} (unspecified)" convention
    aada_explorer.temporal.get_period_density() uses for rows with no
    period flag set at all, so a row's label here matches the bucket
    it would land in on the timeline widget -- same data, same naming,
    just read per-row instead of aggregated.
    """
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

    # DETAIL_FIELDS first, so the explicit/derived keys below always
    # win. DETAIL_FIELDS contains "Sub-period", which is NOT a real
    # column: copying it afterwards would overwrite the derived label
    # with row.get("Sub-period") == None.
    artefact = {}
    for field_name in DETAIL_FIELDS:
        artefact[field_name] = row.get(field_name)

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


class AadaExplorerDockWidget(QDockWidget):

    def __init__(self, parent=None):
        super().__init__("AADA Explorer", parent)
        self.setAllowedAreas(Qt.DockWidgetArea.LeftDockWidgetArea | Qt.DockWidgetArea.RightDockWidgetArea)

        self.provider = None
        self.category_options = [ALL_CATEGORIES_LABEL]
        self.selected_periods = []
        self.selected_area = None         # shapely Polygon/MultiPolygon, or None
        self.current_display_fields = []  # kept in sync with category selection
        self.current_result = None        # last computed query result (for the fetch button)
        self.photo_manifest = {}          # {base_photo_id: [PhotoReference, ...]}
        self.search_field_checkboxes = {} # {field_name: QCheckBox}
        self._results_list_artefacts = []  # artefact dict per results_list row, kept in sync by _update_results_preview

        self._load_provider()
        self._load_photo_manifest()

        content = QWidget()
        self.content = content  # kept for introspection/testing (e.g. stylesheet checks)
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

        # Small confirmation shown after a search with text actually
        # runs, separate from results_count_label (which always
        # reflects the full combined search/category/period/area
        # state) -- this one exists specifically so a person typing a
        # word and pressing Search/Enter gets an immediate "yes, that
        # ran, here's how many matched" signal. Cleared (not shown)
        # when the search box is empty, so it doesn't clutter plain
        # category/period/area browsing. Kept in sync from run_query()
        # via _update_search_feedback(), so it updates on every trigger
        # (button, Enter, checkbox toggle, or another filter changing
        # while search text is still present) rather than only once.
        self.search_feedback_label = QLabel("")
        self.search_feedback_label.setWordWrap(True)
        layout.addWidget(self.search_feedback_label)

        layout.addWidget(QLabel("Search fields:"))
        from aada_explorer.query import SEARCHABLE_FIELD_OPTIONS, DEFAULT_SEARCH_FIELDS
        for field in SEARCHABLE_FIELD_OPTIONS:
            checkbox = QCheckBox(field)
            checkbox.setChecked(field in DEFAULT_SEARCH_FIELDS)
            layout.addWidget(checkbox)
            self.search_field_checkboxes[field] = checkbox

        # --- Category selector (click-only -- see NoWheelComboBox) ---
        layout.addWidget(QLabel("Category:"))
        self.category_selector = NoWheelComboBox()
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

        # --- Era shortcut buttons (made smaller -- declutter request) ---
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

        # --- Area filter: single dropdown replacing the old 3 buttons ---
        layout.addWidget(QLabel("Area filter:"))
        self.area_action_selector = QComboBox()
        self.area_action_selector.addItems(AREA_ACTION_OPTIONS)
        layout.addWidget(self.area_action_selector)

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

        # --- Fetch-to-map-layer button ---
        fetch_row = QHBoxLayout()
        self.fetch_button = QPushButton("Fetch results to map layer")
        self.fetch_status_label = QLabel("")
        fetch_row.addWidget(self.fetch_button)
        fetch_row.addWidget(self.fetch_status_label)
        layout.addLayout(fetch_row)

        self.view_photos_help_label = QLabel(VIEW_ARTEFACTS_HELP_TEXT)
        self.view_photos_help_label.setWordWrap(True)
        layout.addWidget(self.view_photos_help_label)

        view_photos_row = QHBoxLayout()
        self.view_photos_button = QPushButton("View artefacts for selected site")
        view_photos_row.addWidget(self.view_photos_button)
        layout.addLayout(view_photos_row)

        self.photos_status_label = QLabel(self._photo_status_text)
        self.photos_status_label.setWordWrap(True)
        layout.addWidget(self.photos_status_label)

        # The site browser now works for every artefact, with or
        # without a photo -- see module docstring's "PHOTO BROWSING:
        # MULTI-FEATURE SELECTION". It only needs a loaded dataset, not
        # a photo manifest.
        data_available = self.provider is not None
        self.view_photos_button.setEnabled(data_available)
        if not data_available:
            self.view_photos_button.setToolTip("No dataset loaded.")
        else:
            self.view_photos_button.setToolTip(
                "Select one or more points at a site on the fetched map layer, "
                "then click to list every artefact found at that site."
            )

        layout.addStretch()
        content.setLayout(layout)

        # Dark-mode button text fix -- see module docstring.
        content.setStyleSheet(BUTTON_TEXT_FOLLOWS_PALETTE_STYLESHEET)

        # Wrap the whole panel in a resizable outer scroll area so the
        # dock can be shrunk below its natural stacked-content size --
        # see module docstring's "SMALLER WINDOW SUPPORT".
        outer_scroll = QScrollArea()
        outer_scroll.setWidget(content)
        outer_scroll.setWidgetResizable(True)
        outer_scroll.setMinimumWidth(PANEL_MIN_WIDTH)
        outer_scroll.setMinimumHeight(PANEL_MIN_HEIGHT)

        self.setWidget(outer_scroll)

        # --- Wiring ---
        self.search_button.clicked.connect(self._on_search_or_category_changed)
        self.search_box.returnPressed.connect(self._on_search_or_category_changed)
        for checkbox in self.search_field_checkboxes.values():
            checkbox.stateChanged.connect(self._on_search_or_category_changed)
        self.category_selector.currentTextChanged.connect(self._on_category_changed)
        self.timeline.periodSelectionChanged.connect(self._on_period_selection_changed)
        self.clear_timeline_button.clicked.connect(self.timeline.clear_selection)
        self.area_action_selector.textActivated.connect(self._on_area_action_selected)
        self.clear_all_button.clicked.connect(self.clear_all_filters)
        self.fetch_button.clicked.connect(self.fetch_to_map_layer)
        self.view_photos_button.clicked.connect(self._on_view_photos_clicked)
        self.results_list.itemActivated.connect(self._on_result_item_activated)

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
            self._photo_status_text = (
                f"Photos available for {len(self.photo_manifest)} artefact(s) "
                f"({self.photo_manifest.photo_count} photos).")
        except Exception as exc:
            self.photo_manifest = {}
            self._photo_status_text = f"Failed to load photo manifest:\n{exc}"

    # ------------------------------------------------------------------
    # Search field scoping
    # ------------------------------------------------------------------

    def _current_search_fields(self):
        return [field for field, checkbox in self.search_field_checkboxes.items() if checkbox.isChecked()]

    # ------------------------------------------------------------------
    # Category selector -> Phase 1.3 field mapping (export columns only)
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
            # A malformed query is surfaced properly by run_query()
            # (called right after this, from the same
            # _on_search_or_category_changed trigger) -- here, just
            # fall back to "no rows" so the timeline density doesn't
            # also blow up on the same bad input.
            return self.provider.data.iloc[0:0]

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

    def _on_area_action_selected(self, action_text):
        """
        Handler for area_action_selector's activated[str] signal --
        fires on EVERY user selection, including re-selecting the item
        already current, so re-picking "Use selected area" after
        changing a polygon selection re-runs the lookup. See module
        docstring for the "snap back to Clear on failure" behaviour.
        """
        if action_text == AREA_ACTION_CLEAR:
            self._clear_area_selection()
            return

        if action_text == AREA_ACTION_USE_SELECTED:
            success = self._on_use_selected_area()
        elif action_text == AREA_ACTION_USE_MAP_VIEW:
            success = self._on_use_map_view()
        else:
            return

        if not success:
            self.area_action_selector.setCurrentText(AREA_ACTION_CLEAR)

    def _on_use_selected_area(self):
        """Returns True on success, False on any refusal/failure -- see
        _on_area_action_selected() and the module docstring."""
        from qgis.utils import iface
        from aada_explorer.crs_config import get_working_epsg

        active_layer = iface.activeLayer()
        if active_layer is None:
            self.area_status_label.setText(
                "No active layer -- select a polygon layer in the Layers "
                "panel first."
            )
            return False

        try:
            is_polygon_layer = active_layer.geometryType() == Qgis.GeometryType.Polygon
        except AttributeError:
            is_polygon_layer = False

        if not is_polygon_layer:
            self.area_status_label.setText(
                f"Active layer '{active_layer.name()}' is not a polygon "
                "layer -- select a polygon layer and try again."
            )
            return False

        selected_features = list(active_layer.selectedFeatures())
        if not selected_features:
            self.area_status_label.setText(
                f"No features selected on '{active_layer.name()}' -- "
                "select one or more polygon features first."
            )
            return False

        working_epsg = get_working_epsg()
        expected_authid = f"EPSG:{working_epsg}"
        layer_crs_authid = active_layer.crs().authid()
        if layer_crs_authid != expected_authid:
            self.area_status_label.setText(
                f"Layer CRS is {layer_crs_authid}, but {expected_authid} is "
                "required. Reproject the layer to EPSG:4326 first, then "
                "try again."
            )
            return False

        try:
            from shapely import wkt as shapely_wkt
            from shapely.ops import unary_union

            polygons = [shapely_wkt.loads(f.geometry().asWkt()) for f in selected_features]
            combined_polygon = polygons[0] if len(polygons) == 1 else unary_union(polygons)
        except Exception as exc:
            self.area_status_label.setText(f"Failed to read selected geometry: {exc}")
            return False

        self.selected_area = combined_polygon
        self.area_status_label.setText(
            f"Area filter active: {len(selected_features)} feature(s) from "
            f"'{active_layer.name()}'."
        )
        self._on_search_or_category_changed()
        return True

    def _on_use_map_view(self):
        """Returns True on success, False on any failure -- see
        _on_area_action_selected() and the module docstring."""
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
            return False

        self.selected_area = polygon
        self.area_status_label.setText(
            f"Area filter active: current map view "
            f"({extent.xMinimum():.4f}, {extent.yMinimum():.4f}) to "
            f"({extent.xMaximum():.4f}, {extent.yMaximum():.4f})."
        )
        self._on_search_or_category_changed()
        return True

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
        self.area_action_selector.blockSignals(True)
        self.area_action_selector.setCurrentIndex(0)  # AREA_ACTION_CLEAR
        self.area_action_selector.blockSignals(False)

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
            self._results_list_artefacts = []
            self.fetch_button.setEnabled(False)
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
            # A malformed boolean search query (unbalanced quotes/
            # parens, a dangling AND/OR, two terms with no operator
            # between them, etc) -- show it in place, don't crash.
            # Category/period/area filters may well be fine; the
            # error is specific to the search text, so it's reported
            # via search_feedback_label (the search-specific label),
            # not results_count_label.
            self.current_result = None
            self.results_count_label.setText("Results: - (search query error, see below)")
            self.results_list.clear()
            self._results_list_artefacts = []
            self.fetch_button.setEnabled(False)
            self.search_feedback_label.setText(f"Search query error: {exc}")
            return

        self.current_result = result
        self._update_results_preview(result)
        self.fetch_button.setEnabled(len(result) > 0)
        self._update_search_feedback()

    def _update_search_feedback(self):
        """
        Update search_feedback_label from self.current_result -- see
        its creation comment in __init__. Only shown when there's
        actual search text, since the point is confirming a WORD
        search ran; category/period/area-only browsing stays quiet
        here (results_count_label already covers that generically).
        """
        text = self.search_box.text().strip()
        if not text or self.provider is None:
            self.search_feedback_label.setText("")
            return

        n = len(self.current_result) if self.current_result is not None else 0
        if n == 0:
            self.search_feedback_label.setText(f"No artefacts found matching '{text}'.")
        else:
            self.search_feedback_label.setText(
                f"Found {n} artefact{'s' if n != 1 else ''} matching '{text}'."
            )

    def _update_results_preview(self, result):
        n = len(result)
        self._results_list_artefacts = []

        if n == 0:
            text = self.search_box.text().strip()
            if text and not self._current_search_fields():
                self.results_count_label.setText(
                    "Results: 0 -- no search fields selected. This only "
                    "affects plain-text terms (a museum number like 'KM "
                    "6746' searches regardless) -- check at least one field "
                    "above for a plain-text search."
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
            # Row order here must match results_list's row order exactly,
            # since _on_result_item_activated() looks an item up by its
            # row index into this list -- see that method's docstring.
            self._results_list_artefacts.append(_row_to_artefact_dict(row))

        if n > 200:
            self.results_list.addItem(f"... and {n - 200} more (preview capped at 200)")

    def _on_result_item_activated(self, item):
        """
        Open PhotoCarouselDialog directly for a search-results row --
        double-click or Enter/Return with a row selected, same
        interaction pattern as SiteArtefactListDialog. This lets a
        person inspect an artefact's details (and photos, if any)
        straight from the results preview, before ever fetching
        anything to the map layer.

        Looks the artefact up by list row index into
        self._results_list_artefacts, which _update_results_preview()
        keeps aligned 1:1 with results_list's actual rows. The trailing
        "... and N more" summary row (added only when there are over
        200 results) has no corresponding entry, so it's silently a
        no-op if activated -- there's no single artefact that row could
        open.
        """
        from aada_explorer.photos import get_photos_for_artefact

        index = self.results_list.row(item)
        if index < 0 or index >= len(self._results_list_artefacts):
            return

        artefact = self._results_list_artefacts[index]
        photo_id = artefact.get("photo_id")
        photo_refs = (
            get_photos_for_artefact(photo_id, self.photo_manifest)
            if photo_id and self.photo_manifest
            else []
        )

        dialog = PhotoCarouselDialog(
            photo_refs, artefact_info=artefact,
            attribution=getattr(self.photo_manifest, "attribution", ""), parent=self)
        dialog.exec()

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
            self.photo_manifest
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

        coverage_message = self._photo_coverage_message(self.current_result)
        self.fetch_status_label.setText(
            f"Fetched {len(self.current_result)} feature(s) as '{layer_name}'. {coverage_message}"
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

    def _get_site_artefacts(self, site_id):
        """
        Return a list of dicts, one per artefact belonging to `site_id`,
        drawn from the FULL underlying dataset (self.provider.data) --
        not just the currently-filtered/fetched subset -- since this
        list is meant to show everything available at the site.

        Every artefact at the site is included REGARDLESS of whether a
        photo is available for it (earlier versions only included
        photographed artefacts) -- see module docstring's "PHOTO
        BROWSING: MULTI-FEATURE SELECTION". Photo availability is still
        looked up downstream, per artefact, via its photo_id; an
        artefact with no photo_id or no manifest entry is still
        included here, just with photo_id set to "".

        Each dict carries Phase/Category/Type/Subtype/photo_id plus
        every field in photo_carousel.DETAIL_FIELDS (Ajoitusperuste,
        Stone art (Finnish), Decoration elements (Finnish), Other
        context, Settlement site, Cremation cemetery, Inhumation
        cemetery, Stray find, Cairn, Hoard, Other notes (Finnish)),
        read straight off the row with no reformatting here --
        PhotoCarouselDialog's details panel handles presentation
        (Yes/No for booleans, "—" for missing values).
        """
        if self.provider is None:
            return []

        site_rows = self.provider.data[
            self.provider.data["Site id"].astype(str) == str(site_id)
        ]

        return [_row_to_artefact_dict(row) for _, row in site_rows.iterrows()]

    def _photo_coverage_message(self, result):
        """
        Build a short status message describing how many of the
        just-fetched artefacts actually have a photo available, so
        photo inclusion can be unconditional (no opt-in checkbox) while
        the user still gets an explicit signal when coverage is partial
        or absent, rather than silence.
        """
        from aada_explorer.photos import get_photos_for_artefact

        if not self.photo_manifest:
            return "Photo manifest unavailable -- photo browsing is disabled this session."
        if "photo_id" not in result.columns:
            return "Photos unavailable -- fetched data has no photo_id column."

        photo_ids = result["photo_id"].dropna().astype(str).str.strip()
        photo_ids = photo_ids[photo_ids != ""]

        if len(photo_ids) == 0:
            return "No artefacts in this result have a photo_id recorded."

        covered = sum(1 for pid in photo_ids if get_photos_for_artefact(pid, self.photo_manifest))

        if covered == 0:
            return (
                f"No photos currently available for any of the "
                f"{len(photo_ids)} artefact(s) with a recorded photo_id."
            )
        return f"Photos available for {covered} of {len(photo_ids)} artefact(s) with a recorded photo_id."

    def _on_view_photos_clicked(self):
        """
        Read the SITE (not single artefact) that the selected feature(s)
        belong to, and open a list of every artefact at that site --
        photographed or not -- clicking one opens its details (and
        photos, if any) via PhotoCarouselDialog.

        Accepts ONE OR MORE selected features, as long as they all
        share the same Site id -- see module docstring's "PHOTO
        BROWSING: MULTI-FEATURE SELECTION". This replaces the earlier
        single-artefact-only selection flow, which required
        pixel-precise selection among potentially hundreds of
        overlapping points at a dense site; selecting any one OR SEVERAL
        points at the same site now both work identically. Selecting
        points that span more than one site is rejected, since there
        would be no single site to open the browser for.
        """
        from qgis.utils import iface

        self.photos_status_label.setText("")

        if self.provider is None:
            self.photos_status_label.setText("No dataset loaded.")
            return

        active_layer = iface.activeLayer()
        if active_layer is None:
            self.photos_status_label.setText("No active layer -- select a fetched AADA layer first.")
            return

        site_id_field_index = active_layer.fields().indexOf("Site id")
        if site_id_field_index == -1:
            self.photos_status_label.setText(
                "Active layer has no 'Site id' field -- fetch results from "
                "this panel first."
            )
            return

        selected_features = list(active_layer.selectedFeatures())
        if len(selected_features) == 0:
            self.photos_status_label.setText(
                "No feature selected -- select one or more points at the "
                "site you're interested in."
            )
            return

        site_ids = set()
        for feature in selected_features:
            value = feature.attribute("Site id")
            if value is None:
                continue
            text = str(value).strip()
            if text:
                site_ids.add(text)

        if not site_ids:
            self.photos_status_label.setText("Selected feature(s) have no Site id value.")
            return

        if len(site_ids) > 1:
            shown = ", ".join(sorted(site_ids)[:6])
            more = f" (+{len(site_ids) - 6} more)" if len(site_ids) > 6 else ""
            self.photos_status_label.setText(
                f"Selected features span {len(site_ids)} different sites: "
                f"{shown}{more} -- select points from a single site only."
            )
            return

        site_id = next(iter(site_ids))

        site_artefacts = self._get_site_artefacts(site_id)
        if not site_artefacts:
            self.photos_status_label.setText(
                f"No artefacts found for site '{site_id}'."
            )
            return

        dialog = SiteArtefactListDialog(site_id, site_artefacts, self.photo_manifest, parent=self)
        dialog.exec()