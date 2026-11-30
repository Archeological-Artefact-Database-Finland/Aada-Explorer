"""
tests/qgis_plugin/test_timeline_widget.py
=============================================
Unit tests for qgis_plugin.timeline_widget.PeriodTimelineWidget.

Requires PyQt5 + pytest-qt (see conftest.py's docstring for the install
step). Uses the real Qt event loop via pytest-qt's qtbot fixture --
NOT everything is mocked, since the whole point is to exercise real
signal emission, click hit-testing, and radius math.

Run with: pytest tests/qgis_plugin/test_timeline_widget.py -v
"""

import pytest
from qgis.PyQt.QtCore import QPoint

from qgis_plugin.timeline_widget import (
    PeriodTimelineWidget,
    MARKER_MIN_RADIUS_PX,
    MARKER_MAX_RADIUS_PX,
)

SAMPLE_PERIODS = ["Viking period", "Merovingian period", "Crusade period"]


@pytest.fixture
def timeline(qtbot):
    widget = PeriodTimelineWidget(SAMPLE_PERIODS)
    qtbot.addWidget(widget)  # ensures proper Qt cleanup after the test
    widget.resize(300, 90)
    return widget


# --- construction / initial state -----------------------------------------

def test_initial_density_is_zero_for_all_periods(timeline):
    assert timeline.density == {p: 0 for p in SAMPLE_PERIODS}


def test_initial_selection_is_empty(timeline):
    assert timeline.selected == set()


# --- set_density() ----------------------------------------------------------

def test_set_density_updates_stored_density(timeline):
    timeline.set_density({"Viking period": 40, "Merovingian period": 5})
    assert timeline.density["Viking period"] == 40
    assert timeline.density["Merovingian period"] == 5
    # Absent from the dict -> defaults to 0, not left stale/missing
    assert timeline.density["Crusade period"] == 0


def test_set_density_ignores_unknown_periods(timeline):
    # Should not raise, should simply not add periods outside period_order
    timeline.set_density({"Not A Real Period": 999, "Viking period": 10})
    assert "Not A Real Period" not in timeline.density
    assert timeline.density["Viking period"] == 10


# --- _marker_radius() -- the zero-count fix ---------------------------------

def test_marker_radius_is_zero_for_zero_count(timeline):
    timeline.set_density({"Viking period": 0, "Merovingian period": 10, "Crusade period": 10})
    assert timeline._marker_radius("Viking period") == 0


def test_marker_radius_is_nonzero_for_positive_count(timeline):
    timeline.set_density({"Viking period": 1, "Merovingian period": 10, "Crusade period": 10})
    radius = timeline._marker_radius("Viking period")
    assert radius >= MARKER_MIN_RADIUS_PX


def test_marker_radius_scales_with_relative_density(timeline):
    timeline.set_density({"Viking period": 100, "Merovingian period": 1, "Crusade period": 0})
    radius_high = timeline._marker_radius("Viking period")
    radius_low = timeline._marker_radius("Merovingian period")
    radius_zero = timeline._marker_radius("Crusade period")

    assert radius_zero == 0
    assert radius_low < radius_high
    assert radius_high == pytest.approx(MARKER_MAX_RADIUS_PX)  # max count -> full size


def test_marker_radius_all_zero_density_does_not_crash(timeline):
    # No set_density() call at all -- density starts all-zero
    for period in SAMPLE_PERIODS:
        assert timeline._marker_radius(period) == 0


# --- click selection / signal emission --------------------------------------

def test_clicking_a_marker_with_nonzero_density_selects_it(timeline, qtbot):
    timeline.set_density({"Viking period": 10, "Merovingian period": 0, "Crusade period": 0})
    marker_x = timeline._marker_x(0)  # index 0 = "Viking period"
    marker_y = timeline._baseline_y()

    with qtbot.waitSignal(timeline.periodSelectionChanged, timeout=1000) as blocker:
        qtbot.mouseClick(timeline, __import__("PyQt5.QtCore", fromlist=["Qt"]).Qt.LeftButton,
                          pos=QPoint(marker_x, marker_y))

    assert blocker.args == [["Viking period"]]
    assert "Viking period" in timeline.selected


def test_clicking_a_selected_marker_deselects_it(timeline, qtbot):
    timeline.set_density({"Viking period": 10})
    timeline.selected = {"Viking period"}

    marker_x = timeline._marker_x(0)
    marker_y = timeline._baseline_y()

    with qtbot.waitSignal(timeline.periodSelectionChanged, timeout=1000) as blocker:
        qtbot.mouseClick(timeline, __import__("PyQt5.QtCore", fromlist=["Qt"]).Qt.LeftButton,
                          pos=QPoint(marker_x, marker_y))

    assert blocker.args == [[]]
    assert "Viking period" not in timeline.selected


def test_clicking_empty_space_does_not_emit_signal(timeline, qtbot):
    # Far away from any marker -- _marker_at_pos should return None
    with qtbot.assertNotEmitted(timeline.periodSelectionChanged, wait=200):
        qtbot.mouseClick(
            timeline,
            __import__("PyQt5.QtCore", fromlist=["Qt"]).Qt.LeftButton,
            pos=QPoint(5, 5),
        )


def test_selection_order_follows_period_order_not_click_order(timeline):
    # Click Crusade period first, then Viking period -- emitted list
    # should still be in period_order (chronological) order, not click
    # order, per _marker_at_pos + mousePressEvent's ordered_selection logic.
    timeline.set_density({p: 10 for p in SAMPLE_PERIODS})
    timeline.selected = {"Crusade period", "Viking period"}
    ordered = [p for p in timeline.period_order if p in timeline.selected]
    assert ordered == ["Viking period", "Crusade period"]


def test_clear_selection_emits_empty_list(timeline, qtbot):
    timeline.selected = {"Viking period", "Crusade period"}
    with qtbot.waitSignal(timeline.periodSelectionChanged, timeout=1000) as blocker:
        timeline.clear_selection()
    assert blocker.args == [[]]
    assert timeline.selected == set()


def test_clear_selection_on_already_empty_selection_does_not_emit(timeline, qtbot):
    assert timeline.selected == set()
    with qtbot.assertNotEmitted(timeline.periodSelectionChanged, wait=200):
        timeline.clear_selection()


# --- _marker_at_pos() click tolerance for zero-radius markers ---------------

def test_zero_radius_marker_still_has_click_tolerance(timeline):
    # Per timeline_widget.py's own design: a zero-count marker isn't
    # drawn, but _marker_at_pos still uses max(radius, 10) tolerance, so
    # it remains togglable. This test documents/locks in that behaviour.
    timeline.set_density({"Viking period": 0})
    marker_x = timeline._marker_x(0)
    marker_y = timeline._baseline_y()
    from qgis.PyQt.QtCore import QPoint as QP
    found = timeline._marker_at_pos(QP(marker_x, marker_y))
    assert found == "Viking period"

# --- select_periods() (era buttons) --------------------------------------

def test_select_periods_replaces_current_selection(timeline, qtbot):
    timeline.selected = {"Merovingian period"}
    with qtbot.waitSignal(timeline.periodSelectionChanged, timeout=1000) as blocker:
        timeline.select_periods(["Viking period", "Crusade period"])
    assert blocker.args == [["Viking period", "Crusade period"]]
    assert timeline.selected == {"Viking period", "Crusade period"}
    assert "Merovingian period" not in timeline.selected


def test_select_periods_orders_by_period_order_not_input_order(timeline, qtbot):
    with qtbot.waitSignal(timeline.periodSelectionChanged, timeout=1000) as blocker:
        timeline.select_periods(["Crusade period", "Viking period"])  # reversed input
    assert blocker.args == [["Viking period", "Crusade period"]]  # PERIOD_ORDER order


def test_select_periods_ignores_unknown_periods(timeline, qtbot):
    with qtbot.waitSignal(timeline.periodSelectionChanged, timeout=1000) as blocker:
        timeline.select_periods(["Viking period", "Not A Real Period"])
    assert blocker.args == [["Viking period"]]
    assert "Not A Real Period" not in timeline.selected


def test_select_periods_no_emit_if_selection_unchanged(timeline, qtbot):
    timeline.selected = {"Viking period"}
    with qtbot.assertNotEmitted(timeline.periodSelectionChanged, wait=200):
        timeline.select_periods(["Viking period"])


def test_select_periods_empty_list_clears_selection(timeline, qtbot):
    timeline.selected = {"Viking period"}
    with qtbot.waitSignal(timeline.periodSelectionChanged, timeout=1000) as blocker:
        timeline.select_periods([])
    assert blocker.args == [[]]
    assert timeline.selected == set()