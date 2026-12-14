"""
qgis_plugin.site_artefact_browser
=====================================

A sortable, searchable TABLE dialog showing every artefact at a given
AADA site, letting the user pick which one's details (and, if
available, photos) to view -- one level up from
photo_carousel.PhotoCarouselDialog, which shows a single already-chosen
artefact.

WHY THIS EXISTS
------------------
Sites can have hundreds of artefact points stacked on (near-)identical
coordinates, making pixel-precise single-point selection on the canvas
unreliable or outright impossible. This dialog decouples "select
roughly the right spot on the map" (any one or several points at the
site) from "pick exactly which artefact to look at" (a clickable
table), rather than requiring both at once via canvas selection alone.

COLUMNS COME FROM ONE LIST (TABLE_COLUMNS)
----------------------------------------------
Every column is declared once, as a (header text, artefact dict key)
pair in TABLE_COLUMNS. COLUMN_HEADERS and the per-row cell values are
BOTH generated from that list, so they can't drift apart. An earlier
version kept the headers and the row values as two hand-written lists;
a misspelled key ("Main nuber"), a header typo ("Subnuber") and one
skipped column (Cremation cemetery) went unnoticed because nothing tied
the two lists together -- cells silently shifted or came out empty.
The artefact dict itself is built in dock_widget.py's
_row_to_artefact_dict(), so every key named here must exist there
(they all come from photo_carousel.DETAIL_FIELDS plus the explicit
Phase/Sub-period/Category/Type/Subtype/photo_id keys).

CELL TEXT IS ALWAYS A STRING
--------------------------------
QTableWidgetItem needs a str; the artefact values can be None, NaN,
pandas/numpy booleans or floats. _cell_text() routes everything through
photo_carousel._format_detail_value() (missing -> "—", site-context
flags -> Yes/No), plus a small fix so Main number / Subnumber read
"6746" rather than "6746.0" if a GeoPackage round-trip turned them into
floats.

TABLE: SORTABLE + LIVE-FILTERABLE
------------------------------------
  - Clicking a column header sorts by that column (click again to
    reverse) via QTableWidget's built-in setSortingEnabled(True).
  - The "Photos" column sorts NUMERICALLY (0, 1, 2, ... photos) rather
    than alphabetically on its displayed text -- each of its items
    carries the raw int count as Qt.EditRole, separate from its
    Qt.DisplayRole text, and Qt's default comparison prefers EditRole.
  - filter_box live-filters rows: a row stays visible only if the
    filter text appears (case-insensitively) in ANY displayed cell.
    Only what's shown in the table is searched, not the other detail
    fields that appear in PhotoCarouselDialog's details panel.
  - Rows are hidden via setRowHidden() rather than removed, so sort
    order and the row <-> artefact association are unaffected by
    filtering.
  - Every artefact is listed, whether or not it has a photo.

ROW <-> ARTEFACT ASSOCIATION SURVIVES SORTING/FILTERING
-------------------------------------------------------------
Each cell's QTableWidgetItem carries the artefact dict via Qt.UserRole
(on every item in the row), rather than relying on a row index into
self.artefacts -- sorting and filtering change which visual row an
artefact sits in, so a positional lookup would open the wrong artefact.

EXPORT
-------
Exports exactly what's currently VISIBLE (active sort order and filter
carry through, since cell text is read straight off the table widget,
skipping setRowHidden() rows) as a .csv file via pandas.to_csv(), which
needs no extra packages beyond pandas itself and opens directly in
Excel.
"""

from __future__ import annotations

from typing import Dict, List, Optional

from qgis.PyQt.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton,
    QTableWidget, QTableWidgetItem, QFileDialog,
)
from qgis.PyQt.QtCore import Qt

from aada_explorer.temporal import PHASE_LABELS
from .photo_carousel import PhotoCarouselDialog, _format_detail_value

# (header text shown in the table, key in the artefact dict) -- see
# module docstring's "COLUMNS COME FROM ONE LIST".
TABLE_COLUMNS = [
    ("Phase", "Phase"),
    ("Sub-period", "Sub-period"),
    ("Municipality", "Municipality"),
    ("Site name", "Site name"),
    ("Collection", "Collection"),
    ("Main number", "Main number"),
    ("Subnumber", "Subnumber"),
    ("Category", "Category"),
    ("Type", "Type"),
    ("Subtype", "Subtype"),
    ("photo_id", "photo_id"),
]

COLUMN_HEADERS = [header for header, _key in TABLE_COLUMNS] + ["Photos"]
PHOTOS_COLUMN_INDEX = COLUMN_HEADERS.index("Photos")

_ID_LIKE_KEYS = {"Main number", "Subnumber"}

DEFAULT_EXPORT_FILENAME_TEMPLATE = "aada_site_{site_id}_artefacts.csv"


def _photo_count(artefact: Dict, photo_manifest: Optional[Dict]) -> int:
    from aada_explorer.photos import get_photos_for_artefact

    photo_id = artefact.get("photo_id")
    if not photo_id or not photo_manifest:
        return 0
    return len(get_photos_for_artefact(photo_id, photo_manifest))


def _photo_count_text(count: int) -> str:
    if count == 0:
        return "no photo"
    return f"{count} photo{'s' if count != 1 else ''}"


def _cell_text(key: str, value) -> str:
    """Turn one artefact value into display text -- always a str."""
    if key == "Phase":
        return PHASE_LABELS.get(value, value) or "Unknown phase"

    text = _format_detail_value(key, value)

    if key in _ID_LIKE_KEYS and text.endswith(".0"):
        text = text[:-2]
    return text


def _artefact_row_values(artefact: Dict) -> List[str]:
    """Text for every column except 'Photos' (built separately -- see
    module docstring's note on numeric sorting), in COLUMN_HEADERS
    order."""
    return [_cell_text(key, artefact.get(key)) for _header, key in TABLE_COLUMNS]


class SiteArtefactListDialog(QDialog):
    """
    Shows one row per artefact at `site_id` (a list of dicts as
    prepared by AadaExplorerDockWidget._get_site_artefacts) -- every
    artefact at the site, whether or not it has a photo -- in a
    sortable, filterable, exportable table. Double-clicking (or
    selecting + Enter) a row opens PhotoCarouselDialog for it, which
    shows its photos if any exist and its details table either way.
    """

    def __init__(self, site_id, artefacts: List[Dict], photo_manifest, parent=None):
        super().__init__(parent)
        self.site_id = site_id
        self.artefacts = list(artefacts)
        self.site_name = next(
            (str(a.get("Site name")) for a in self.artefacts
             if a.get("Site name") and str(a.get("Site name")).lower() != "nan"),
            str(site_id),
        )
        self.photo_manifest = photo_manifest

        self.setWindowTitle(f"Artefacts at site {self.site_name}")
        self.resize(900, 460)

        layout = QVBoxLayout()
        layout.addWidget(QLabel(
            f"{len(self.artefacts)} artefact(s) at this site. Click a column "
            "header to sort; double-click a row to view its details (and "
            "photos, where available):"
        ))

        self.filter_box = QLineEdit()
        self.filter_box.setPlaceholderText("Filter by any value shown in the table ...")
        layout.addWidget(self.filter_box)

        self.table = QTableWidget()
        self.table.setColumnCount(len(COLUMN_HEADERS))
        self.table.setHorizontalHeaderLabels(COLUMN_HEADERS)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setStretchLastSection(True)
        self._populate_table()
        layout.addWidget(self.table)

        self.count_label = QLabel("")
        layout.addWidget(self.count_label)

        export_row = QHBoxLayout()
        self.export_button = QPushButton("Export to CSV")
        self.export_status_label = QLabel("")
        self.export_status_label.setWordWrap(True)
        export_row.addWidget(self.export_button)
        export_row.addWidget(self.export_status_label, 1)
        layout.addLayout(export_row)

        self.setLayout(layout)

        # itemActivated fires on double-click OR Enter/Return with an
        # item selected.
        self.table.itemActivated.connect(self._on_item_activated)
        self.filter_box.textChanged.connect(self._apply_filter)
        self.export_button.clicked.connect(self._on_export_clicked)

        self._apply_filter("")

    def _populate_table(self):
        # Sorting must be OFF while inserting rows -- QTableWidget
        # re-sorts after every setItem() call when it's on, which is
        # slow and makes row_index stop matching the row each item
        # actually ends up in.
        self.table.setSortingEnabled(False)
        self.table.setRowCount(len(self.artefacts))

        for row_index, artefact in enumerate(self.artefacts):
            values = _artefact_row_values(artefact)
            for col_index, value in enumerate(values):
                item = QTableWidgetItem(value)
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                item.setData(Qt.ItemDataRole.UserRole, artefact)
                self.table.setItem(row_index, col_index, item)

            count = _photo_count(artefact, self.photo_manifest)
            photo_item = QTableWidgetItem()
            photo_item.setData(Qt.ItemDataRole.DisplayRole, _photo_count_text(count))
            photo_item.setData(Qt.ItemDataRole.EditRole, count)  # numeric sort
            photo_item.setFlags(photo_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            photo_item.setData(Qt.ItemDataRole.UserRole, artefact)
            self.table.setItem(row_index, PHOTOS_COLUMN_INDEX, photo_item)

        self.table.setSortingEnabled(True)
        self.table.resizeColumnsToContents()

    def _apply_filter(self, text: str):
        text = text.strip().lower()
        visible_count = 0

        for row in range(self.table.rowCount()):
            if not text:
                self.table.setRowHidden(row, False)
                visible_count += 1
                continue

            match = any(
                (item := self.table.item(row, col)) is not None
                and text in item.text().lower()
                for col in range(self.table.columnCount())
            )
            self.table.setRowHidden(row, not match)
            if match:
                visible_count += 1

        total = len(self.artefacts)
        if text:
            self.count_label.setText(f"Showing {visible_count} of {total} artefact(s) matching filter.")
        else:
            self.count_label.setText(f"Showing all {total} artefact(s).")

    def _on_item_activated(self, item: QTableWidgetItem):
        from aada_explorer.photos import get_photos_for_artefact

        artefact = item.data(Qt.ItemDataRole.UserRole)
        if artefact is None:
            return

        photo_id = artefact.get("photo_id")
        photo_refs = (
            get_photos_for_artefact(photo_id, self.photo_manifest)
            if photo_id and self.photo_manifest
            else []
        )
        # No early return on empty photo_refs -- the dialog opens
        # either way so the details table is reachable for every
        # artefact.

        carousel = PhotoCarouselDialog(
            photo_refs, artefact_info=artefact,
            attribution=getattr(self.photo_manifest, "attribution", ""), parent=self)
        carousel.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        carousel.exec()

    # ------------------------------------------------------------------
    # Export
    # ------------------------------------------------------------------

    def _visible_row_count(self) -> int:
        return sum(
            1 for row in range(self.table.rowCount())
            if not self.table.isRowHidden(row)
        )

    def _on_export_clicked(self):
        self.export_status_label.setText("")

        visible_count = self._visible_row_count()
        if visible_count == 0:
            self.export_status_label.setText(
                "Nothing to export -- no rows are currently visible "
                "(check your filter)."
            )
            return

        default_name = DEFAULT_EXPORT_FILENAME_TEMPLATE.format(site_id=self.site_id)
        path, _selected_filter = QFileDialog.getSaveFileName(
            self, "Export to CSV", default_name, "CSV (*.csv)"
        )
        if not path:
            return  # user cancelled the save dialog
        if not path.lower().endswith(".csv"):
            path += ".csv"

        rows = []
        for row in range(self.table.rowCount()):
            if self.table.isRowHidden(row):
                continue
            rows.append([
                self.table.item(row, col).text() if self.table.item(row, col) else ""
                for col in range(self.table.columnCount())
            ])

        import pandas as pd
        dataframe = pd.DataFrame(rows, columns=COLUMN_HEADERS)

        try:
            # utf-8-sig: Excel only auto-detects UTF-8 CSVs that start
            # with a byte-order mark; without it Finnish letters
            # (ä, ö, å) come out garbled when the file is double-clicked.
            dataframe.to_csv(path, index=False, encoding="utf-8-sig")
        except Exception as exc:
            self.export_status_label.setText(f"Export failed: {exc}")
            return

        self.export_status_label.setText(
            f"Exported {visible_count} artefact(s) to {path}."
        )