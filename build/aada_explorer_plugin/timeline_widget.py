"""
qgis_plugin.timeline_widget
==============================

A custom horizontal timeline widget: one row of clickable, density-sized
markers, one per period-flag column (aada_explorer.temporal.PERIOD_ORDER),
left-to-right in chronological order.

SCOPE / LIMITATION (documented, see Phase 4.3 discussion)
------------------------------------------------------------
Only periods in aada_explorer.temporal.PERIOD_ORDER (i.e. real boolean
flag columns aada_explorer.temporal.filter_by_period() can act on) are
shown as markers here. aada_explorer.temporal.get_period_density()'s
"fallback" buckets (e.g. "Stone Age -- typology", for rows with no
boolean flag set at all) are NOT shown as timeline markers, because
there is currently no function to filter BY a fallback bucket -- only
filter_by_period() acting on real flag columns. Every marker on this
widget is therefore guaranteed to be actually filterable by clicking it.

INTERACTION
------------
- Click a marker to toggle it in/out of the current selection (multi-
  select; filter_by_period() itself is an OR across whichever periods
  are passed to it, so selecting several markers means "match any of
  these periods"). The clicked marker also becomes the RANGE ANCHOR
  for the next shift-click (see below).
- Shift+click a marker to select the whole contiguous run of periods
  between the range anchor (the last marker clicked WITHOUT shift) and
  the shift-clicked one, inclusive -- REPLACING the current selection,
  the same way shift-click range-selects in a typical file manager or
  list widget. This is the quick way to grab e.g. "everything from
  Early Roman IA through Viking period" without clicking each marker
  individually. The anchor itself doesn't move on a shift-click, so
  repeated shift-clicks after the first keep extending/shrinking the
  range from that same starting point rather than from wherever the
  previous shift-click landed.
- Selected markers are drawn filled/accented; unselected are outlined.
- Marker radius scales with that period's row count (density), so dense
  periods are visually bigger than sparse ones, per the checklist's
  "horizontal line with density-marked points" wording.
- A period with ZERO matches (for the current search/category filter)
  renders with radius 0 -- i.e. visually absent from the timeline --
  rather than a minimum-size placeholder circle, so the user isn't
  confused by a visible marker for a bucket that has no finds at all.
  It remains technically present in period_order (baseline position
  still exists) and is still clickable/hoverable within a small
  tolerance zone (see _marker_at_pos), just not visibly drawn.
- Hovering a marker shows its period name and count as a tooltip.
- ALL markers are always drawn/considered, from period_order, regardless
  of density -- density only affects marker SIZE (including collapsing
  to invisible at zero), never whether a marker conceptually exists.
  This means the timeline is populated immediately on widget creation
  (via dock_widget.py's initial, unfiltered density push), not only
  after a search/filter is typed.

The widget emits periodSelectionChanged(list) with the currently
selected period column names, in PERIOD_ORDER order, whenever the
selection changes. It does not call into aada_explorer itself --
wiring that signal to aada_explorer.temporal.filter_by_period() (via the
combined aada_explorer.query.query()) is dock_widget.py's job, keeping
this widget reusable/testable independent of the data layer.
"""

from qgis.PyQt.QtWidgets import QWidget, QToolTip
from qgis.PyQt.QtGui import QPainter, QPen, QBrush, QColor, QFont
from qgis.PyQt.QtCore import Qt, QRectF, pyqtSignal, QPoint

# --- Layout constants ---
MARKER_SPACING_PX = 46          # horizontal distance between adjacent markers
MARKER_MIN_RADIUS_PX = 4
MARKER_MAX_RADIUS_PX = 14
BASELINE_Y_FRACTION = 0.45      # where the horizontal line sits, as a
                                 # fraction of the widget's height
LABEL_FONT_SIZE_PX = 8

# --- Colors (plain Qt defaults -- no University of Turku branding here;
# per the earlier project decision, styling/branding is left to Phase
# 4.5 and to the user, not baked into data-facing widgets like this one) ---
COLOR_UNSELECTED_OUTLINE = QColor(80, 80, 80)
COLOR_UNSELECTED_FILL = QColor(220, 220, 220)
COLOR_SELECTED_FILL = QColor(50, 120, 200)
COLOR_BASELINE = QColor(150, 150, 150)
COLOR_LABEL = QColor(60, 60, 60)


class PeriodTimelineWidget(QWidget):
    """
    Custom timeline widget. See module docstring for interaction model
    (including shift-click range selection) and the fallback-bucket
    limitation.
    """

    periodSelectionChanged = pyqtSignal(list)

    def __init__(self, period_order, parent=None):
        """
        Parameters
        ----------
        period_order : list of str
            Period column names, in the order they should appear
            left-to-right. Pass aada_explorer.temporal.PERIOD_ORDER.
        """
        super().__init__(parent)
        self.period_order = list(period_order)
        self.density = {p: 0 for p in self.period_order}
        self.selected = set()
        self._range_anchor_index = None  # see module docstring's shift-click behaviour

        self.setMouseTracking(True)  # needed for hover tooltips
        self.setMinimumHeight(70)
        self.setMinimumWidth(MARKER_SPACING_PX * len(self.period_order) + 40)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def set_density(self, density_dict):
        """
        Update marker sizes from a dict of {period_column_name: count}.
        Periods not present in density_dict are treated as count 0.
        Does not change the current selection. Triggers a repaint.
        """
        self.density = {p: int(density_dict.get(p, 0)) for p in self.period_order}
        self.update()

    def clear_selection(self):
        if self.selected:
            self.selected = set()
            self._range_anchor_index = None
            self.update()
            self.periodSelectionChanged.emit([])

    # ------------------------------------------------------------------
    # Internal geometry helpers
    # ------------------------------------------------------------------

    def _marker_x(self, index):
        return 24 + index * MARKER_SPACING_PX

    def _baseline_y(self):
        return int(self.height() * BASELINE_Y_FRACTION)

    def _marker_radius(self, period):
        count = self.density.get(period, 0)
        if count <= 0:
            # Zero finds in this bucket -> zero radius, so it visually
            # disappears from the timeline rather than showing a
            # confusing minimum-size placeholder circle that looks the
            # same regardless of whether it's 0 or a handful of finds.
            return 0
        max_count = max(self.density.values()) if self.density.values() else 0
        if max_count <= 0:
            return MARKER_MIN_RADIUS_PX
        fraction = (count / max_count) ** 0.5
        return MARKER_MIN_RADIUS_PX + fraction * (MARKER_MAX_RADIUS_PX - MARKER_MIN_RADIUS_PX)

    def _marker_at_pos(self, pos):
        """Return the period column name whose marker is closest to
        `pos`, if within a reasonable click/hover tolerance, else None."""
        baseline_y = self._baseline_y()
        best_period = None
        best_distance = None
        for i, period in enumerate(self.period_order):
            marker_x = self._marker_x(i)
            radius = self._marker_radius(period)
            dx = pos.x() - marker_x
            dy = pos.y() - baseline_y
            distance = (dx ** 2 + dy ** 2) ** 0.5
            tolerance = max(radius, 10)
            if distance <= tolerance:
                if best_distance is None or distance < best_distance:
                    best_distance = distance
                    best_period = period
        return best_period

    # ------------------------------------------------------------------
    # Qt event overrides
    # ------------------------------------------------------------------

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        baseline_y = self._baseline_y()
        last_x = self._marker_x(len(self.period_order) - 1) if self.period_order else 24

        painter.setPen(QPen(COLOR_BASELINE, 2))
        painter.drawLine(12, baseline_y, last_x + 12, baseline_y)

        font = QFont()
        font.setPixelSize(LABEL_FONT_SIZE_PX)
        painter.setFont(font)

        for i, period in enumerate(self.period_order):
            x = self._marker_x(i)
            radius = self._marker_radius(period)
            is_selected = period in self.selected

            if radius > 0:
                if is_selected:
                    painter.setBrush(QBrush(COLOR_SELECTED_FILL))
                    painter.setPen(QPen(COLOR_SELECTED_FILL.darker(120), 2))
                else:
                    painter.setBrush(QBrush(COLOR_UNSELECTED_FILL))
                    painter.setPen(QPen(COLOR_UNSELECTED_OUTLINE, 1))

                painter.drawEllipse(
                    QRectF(x - radius, baseline_y - radius, radius * 2, radius * 2)
                )
            elif is_selected:
                # Edge case: a period was selected while it had matches,
                # then a further search/category change dropped its
                # count to zero. Still indicate selection with a small
                # marker rather than letting it vanish silently, since
                # the period IS still part of the active filter (OR
                # logic in filter_by_period), even though it currently
                # contributes zero rows.
                painter.setBrush(QBrush(COLOR_SELECTED_FILL))
                painter.setPen(QPen(COLOR_SELECTED_FILL.darker(120), 2))
                painter.drawEllipse(
                    QRectF(x - 3, baseline_y - 3, 6, 6)
                )

            painter.save()
            painter.translate(x, baseline_y + 14)
            painter.rotate(60)
            painter.setPen(QPen(COLOR_LABEL, 1))
            painter.drawText(0, 0, period)
            painter.restore()

        painter.end()

    def mousePressEvent(self, event):
        period = self._marker_at_pos(event.pos())
        if period is None:
            return

        index = self.period_order.index(period)
        shift_held = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)

        if shift_held and self._range_anchor_index is not None:
            # Range-select from the anchor to the clicked marker,
            # inclusive, REPLACING the current selection -- see module
            # docstring's shift-click paragraph. The anchor deliberately
            # does NOT move here, so a second shift-click still measures
            # from the original anchor rather than from wherever the
            # first shift-click landed.
            start = min(self._range_anchor_index, index)
            end = max(self._range_anchor_index, index)
            self.selected = set(self.period_order[start:end + 1])
        else:
            # Plain click: toggle just this marker, and it becomes the
            # new anchor for any future shift-click.
            if period in self.selected:
                self.selected.remove(period)
            else:
                self.selected.add(period)
            self._range_anchor_index = index

        self.update()

        ordered_selection = [p for p in self.period_order if p in self.selected]
        self.periodSelectionChanged.emit(ordered_selection)

    def mouseMoveEvent(self, event):
        period = self._marker_at_pos(event.pos())
        if period is not None:
            count = self.density.get(period, 0)
            QToolTip.showText(
                self.mapToGlobal(event.pos()),
                f"{period}: {count} row(s)",
                self,
            )
        else:
            QToolTip.hideText()

    def select_periods(self, periods):
        """
        Replace the current selection with exactly the given periods
        (e.g. from an era-selector button click), rather than toggling
        individual markers. Periods not in self.period_order are
        silently ignored (defensive -- callers should only ever pass
        values from aada_explorer.temporal.PERIOD_ORDER-derived sources).
        Only emits periodSelectionChanged if the resulting selection
        actually differs from the current one, consistent with
        clear_selection()'s no-op-if-unchanged behaviour. Does not
        change the shift-click range anchor -- an era-button selection
        isn't a marker click, so there's no new anchor position implied
        by it.
        """
        new_selection = {p for p in periods if p in self.period_order}
        if new_selection == self.selected:
            return
        self.selected = new_selection
        self.update()
        ordered_selection = [p for p in self.period_order if p in self.selected]
        self.periodSelectionChanged.emit(ordered_selection)