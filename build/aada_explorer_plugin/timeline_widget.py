"""
qgis_plugin.timeline_widget
==============================

Period timeline: one row per era (Stone / Bronze / Iron Age), one
clickable, density-sized marker per period-flag column, left to right in
chronological order.

SCALES TO THE PANEL WIDTH
----------------------------
Marker spacing is computed from the widget's current width (shared by all
rows, so markers line up), and the maximum marker radius shrinks with the
spacing. There is no fixed minimum width beyond MIN_WIDTH, so the dock no
longer needs a horizontal scrollbar. Short labels (e.g. "Vik") are drawn
under the markers only when they fit; the full period name, its date
range and the count are always in the hover tooltip.

HIT TESTING
--------------
The WHOLE cell around a marker is clickable (row height x marker spacing),
not just the circle -- easier on touchpads, and markers with zero matches
(radius 0, invisible) can still be clicked.

INTERACTION
------------
- Click a marker: toggle that period (multi-select = OR, as in
  filter_by_period). It becomes the anchor for Shift+click.
- Shift+click a marker: select the contiguous range from the anchor to
  it, replacing the selection. Ranges may cross eras (the flat
  chronological order is used).
- Click an era name: select exactly that era; click it again (when
  exactly that era is selected) to clear it. Shift+click an era name:
  add that era to the current selection.
- Colours come from the widget palette, so the timeline follows QGIS's
  light and dark themes.

The widget only emits periodSelectionChanged(list) (period names in
chronological order); it never calls into aada_explorer itself.
"""

from qgis.PyQt.QtCore import QPointF, QRectF, Qt, pyqtSignal
from qgis.PyQt.QtGui import (
    QBrush, QFont, QFontMetrics, QPainter, QPalette, QPen, QTextOption,
)
from qgis.PyQt.QtWidgets import QSizePolicy, QToolTip, QWidget

ROW_HEIGHT = 46
TOP_PADDING = 4
LABEL_COLUMN_PADDING = 10
RIGHT_PADDING = 8
MARKER_MIN_RADIUS_PX = 3
MARKER_MAX_RADIUS_PX = 13
SHORT_LABEL_FONT_PX = 8
ERA_LABEL_FONT_PX = 10
MIN_WIDTH = 220


def _event_pos(event):
    """QMouseEvent position, compatible with Qt5 (pos) and Qt6 (position)."""
    if hasattr(event, "position"):
        return event.position().toPoint()
    return event.pos()


class PeriodTimelineWidget(QWidget):

    periodSelectionChanged = pyqtSignal(list)

    def __init__(self, rows, short_labels=None, descriptions=None, parent=None):
        """
        rows         : [(era_name, [period, ...]), ...] in chronological order
        short_labels : {period: short label drawn under the marker}
        descriptions : {period: full text for the tooltip}
        """
        super().__init__(parent)
        self.rows = [(name, list(periods)) for name, periods in rows]
        self.period_order = [p for _, periods in self.rows for p in periods]
        self.short_labels = dict(short_labels or {})
        self.descriptions = dict(descriptions or {})
        self.density = {p: 0 for p in self.period_order}
        self.selected = set()
        self._range_anchor_index = None

        self.setMouseTracking(True)
        self.setMinimumWidth(MIN_WIDTH)
        self.setFixedHeight(TOP_PADDING * 2 + ROW_HEIGHT * len(self.rows))
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def set_density(self, density_dict):
        self.density = {p: int(density_dict.get(p, 0)) for p in self.period_order}
        self.update()

    def clear_selection(self, emit=True):
        """Clear the selection and the Shift+click anchor. emit=False is for
        callers (e.g. "Clear all") that re-run the query themselves."""
        self._range_anchor_index = None
        if self.selected:
            self.selected = set()
            self.update()
            if emit:
                self.periodSelectionChanged.emit([])

    def select_periods(self, periods):
        self._set_selection({p for p in periods if p in self.period_order})

    # ------------------------------------------------------------------
    # Geometry
    # ------------------------------------------------------------------

    @staticmethod
    def _era_display(era_name):
        return era_name.replace(" Age", "")

    def _era_font(self):
        font = QFont(self.font())
        font.setPixelSize(ERA_LABEL_FONT_PX)
        font.setBold(True)
        return font

    def _layout(self):
        """-> (label column width, marker spacing)"""
        fm = QFontMetrics(self._era_font())
        label_w = max((fm.horizontalAdvance(self._era_display(n)) for n, _ in self.rows),
                      default=0) + LABEL_COLUMN_PADDING
        longest = max((len(p) for _, p in self.rows), default=1)
        spacing = max(1.0, (self.width() - label_w - RIGHT_PADDING) / longest)
        return label_w, spacing

    @staticmethod
    def _row_center_y(row):
        return TOP_PADDING + row * ROW_HEIGHT + MARKER_MAX_RADIUS_PX + 2

    @staticmethod
    def _max_radius(spacing):
        return max(MARKER_MIN_RADIUS_PX, min(MARKER_MAX_RADIUS_PX, spacing / 2 - 1))

    def _marker_radius(self, period, max_r):
        count = self.density.get(period, 0)
        if count <= 0:
            return 0
        max_count = max(self.density.values(), default=0)
        if max_count <= 0:
            return MARKER_MIN_RADIUS_PX
        fraction = (count / max_count) ** 0.5
        return MARKER_MIN_RADIUS_PX + fraction * (max_r - MARKER_MIN_RADIUS_PX)

    def _hit(self, pos):
        """-> ("era", row_index) | ("period", period_name) | None"""
        label_w, spacing = self._layout()
        row = int((pos.y() - TOP_PADDING) // ROW_HEIGHT)
        if row < 0 or row >= len(self.rows):
            return None
        if pos.x() < label_w:
            return ("era", row)
        index = int((pos.x() - label_w) // spacing)
        periods = self.rows[row][1]
        if 0 <= index < len(periods):
            return ("period", periods[index])
        return None

    # ------------------------------------------------------------------
    # Selection
    # ------------------------------------------------------------------

    def _set_selection(self, new_selection):
        if new_selection == self.selected:
            return
        self.selected = set(new_selection)
        self.update()
        self.periodSelectionChanged.emit([p for p in self.period_order if p in self.selected])

    # ------------------------------------------------------------------
    # Painting
    # ------------------------------------------------------------------

    def paintEvent(self, event):
        pal = self.palette()
        text_color = pal.color(QPalette.ColorRole.WindowText)
        line_color = pal.color(QPalette.ColorRole.Mid)
        fill_color = pal.color(QPalette.ColorRole.Button)
        selected_color = pal.color(QPalette.ColorRole.Highlight)

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        label_w, spacing = self._layout()
        max_r = self._max_radius(spacing)
        era_font = self._era_font()
        short_font = QFont(self.font())
        short_font.setPixelSize(SHORT_LABEL_FONT_PX)
        short_fm = QFontMetrics(short_font)
        left_middle = QTextOption(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        top_center = QTextOption(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)

        for row, (era, periods) in enumerate(self.rows):
            cy = self._row_center_y(row)
            era_selected = bool(periods) and all(p in self.selected for p in periods)

            painter.setFont(era_font)
            painter.setPen(QPen(selected_color if era_selected else text_color))
            painter.drawText(QRectF(0, cy - 10, label_w - 4, 20), self._era_display(era), left_middle)

            if periods:
                painter.setPen(QPen(line_color, 2))
                painter.drawLine(QPointF(label_w + spacing * 0.5, cy),
                                 QPointF(label_w + spacing * (len(periods) - 0.5), cy))

            painter.setFont(short_font)
            for i, period in enumerate(periods):
                cx = label_w + spacing * (i + 0.5)
                radius = self._marker_radius(period, max_r)
                is_selected = period in self.selected

                if radius > 0:
                    if is_selected:
                        painter.setBrush(QBrush(selected_color))
                        painter.setPen(QPen(selected_color.darker(130), 2))
                    else:
                        painter.setBrush(QBrush(fill_color))
                        painter.setPen(QPen(text_color, 1))
                    painter.drawEllipse(QPointF(cx, cy), radius, radius)
                elif is_selected:
                    # Selected but currently zero matches: keep a small dot so
                    # the active filter doesn't silently vanish.
                    painter.setBrush(QBrush(selected_color))
                    painter.setPen(QPen(selected_color.darker(130), 1))
                    painter.drawEllipse(QPointF(cx, cy), 3, 3)

                label = self.short_labels.get(period, period)
                if short_fm.horizontalAdvance(label) <= spacing - 2:
                    painter.setPen(QPen(selected_color if is_selected else text_color))
                    painter.drawText(
                        QRectF(cx - spacing / 2, cy + MARKER_MAX_RADIUS_PX + 1,
                               spacing, short_fm.height() + 2),
                        label, top_center)

        painter.end()

    # ------------------------------------------------------------------
    # Mouse
    # ------------------------------------------------------------------

    def mousePressEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton:
            return
        hit = self._hit(_event_pos(event))
        if hit is None:
            return
        shift = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
        kind, value = hit

        if kind == "era":
            era_periods = set(self.rows[value][1])
            if shift:
                self._set_selection(self.selected | era_periods)
            elif self.selected == era_periods:
                self._set_selection(set())
            else:
                self._set_selection(era_periods)
            return

        index = self.period_order.index(value)
        if shift and self._range_anchor_index is not None:
            start, end = sorted((self._range_anchor_index, index))
            self._set_selection(set(self.period_order[start:end + 1]))
        else:
            new_selection = set(self.selected)
            new_selection ^= {value}                  # toggle
            self._range_anchor_index = index
            self._set_selection(new_selection)

    def mouseMoveEvent(self, event):
        pos = _event_pos(event)
        hit = self._hit(pos)
        if hit is None:
            QToolTip.hideText()
            return
        kind, value = hit
        if kind == "era":
            era = self.rows[value][0]
            text = (f"{era}: click to select the whole era, click again to clear it, "
                    "Shift+click to add it to the selection.")
        else:
            text = (f"{self.descriptions.get(value, value)}\n"
                    f"{self.density.get(value, 0)} matching find(s)")
        QToolTip.showText(self.mapToGlobal(pos), text, self)

    def leaveEvent(self, event):
        QToolTip.hideText()
        super().leaveEvent(event)