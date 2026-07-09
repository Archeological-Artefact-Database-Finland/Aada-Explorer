"""
tests/qgis_plugin/test_dock_widget.py
=========================================
Unit tests for qgis_plugin.dock_widget.AadaExplorerDockWidget.

Focuses on the widget's LOGIC (data source resolution, export column
selection, stale/fresh map-layer tracking, query wiring) rather than
pixel-level UI layout, since that's where regressions during future
refactors are most likely and most costly.

qgis.core is mocked (see conftest.py) -- QgsProject, QgsApplication,
QgsVectorLayer etc. have no meaning outside a running QGIS process.
aada_explorer's own functions (query, results_to_geodataframe, etc.) are
REAL -- only the QGIS-application boundary is mocked.

Run with: pytest tests/qgis_plugin/test_dock_widget.py -v
"""

import os
from unittest.mock import MagicMock

import pandas as pd
import geopandas as gpd
import pytest
from shapely.geometry import Point

from qgis_plugin.dock_widget import AadaExplorerDockWidget, ALL_CATEGORIES_LABEL

import warnings

# _sample_gdf() intentionally only defines 3 of the ~26 PERIOD_ORDER
# columns -- these tests are about dock_widget.py's own logic, not about
# exercising every period column, so the "column valid but not present
# in this dataset" warning from get_period_density() is expected noise
# here, not a signal. Suppressed at the test-module level to keep output
# readable; test_temporal.py (Phase 2.4) already covers that warning's
# behavior directly.
warnings.filterwarnings(
    "ignore",
    message=".*period column .* is valid but not present in this dataset.*",
    category=UserWarning,
)

def _sample_gdf():
    df = pd.DataFrame({
        "Site id": [1, 2, 3, 4],
        "Category": ["Pottery", "Pottery", "Stone tools", "Bronze objects"],
        "Type": ["Comb ware", "Kärki ware", "Axe", "Palstave"],
        "Subtype": ["Pyheensilta", "Morby", None, None],
        "Site name": ["Riihi", "Riihi", "Kalliomäki", "Hovi"],
        "Municipality": ["Turku", "Turku", "Espoo", "Vantaa"],
        "Viking period": [True, False, False, False],
        "Merovingian period": [False, True, False, False],
        "Crusade period": [False, False, False, True],
    })
    geometry = [Point(22.0, 60.0), Point(22.1, 60.1), Point(24.9, 60.2), Point(21.0, 60.5)]
    return gpd.GeoDataFrame(df, geometry=geometry, crs="EPSG:4326")


class _FakeProvider:
    """Stand-in for aada_explorer.LocalCsvProvider -- avoids touching
    disk/GeoPackage I/O in these widget-logic tests."""
    def __init__(self, gdf):
        self.data = gdf


@pytest.fixture
def dock(qtbot, monkeypatch):
    """
    A dock widget instance with _load_provider() short-circuited to
    inject a fake, in-memory provider -- these tests are about the
    widget's OWN logic, not about GeoPackage/CSV loading (that's
    covered by test_runtime_cache.py and test_data_provider.py already).
    """
    def _fake_load_provider(self):
        self.provider = _FakeProvider(_sample_gdf())
        self.category_options = [ALL_CATEGORIES_LABEL, "Pottery", "Stone tools", "Bronze objects"]
        self._status_text = "Loaded 4 rows (fake provider for testing)."

    monkeypatch.setattr(AadaExplorerDockWidget, "_load_provider", _fake_load_provider)

    widget = AadaExplorerDockWidget()
    qtbot.addWidget(widget)
    return widget


# --- search + category preview wiring ---------------------------------------

def test_run_query_no_filters_shows_all_rows(dock):
    dock.search_box.setText("")
    dock.category_selector.setCurrentText(ALL_CATEGORIES_LABEL)
    dock.run_query()
    assert len(dock.current_result) == 4
    assert dock.results_count_label.text() == "Results: 4"


def test_run_query_category_filter_narrows_results(dock):
    dock.category_selector.setCurrentText("Pottery")
    # currentTextChanged already triggers run_query via the signal, but
    # call explicitly too for a self-contained assertion regardless of
    # signal timing.
    dock.run_query()
    assert len(dock.current_result) == 2
    assert set(dock.current_result["Site id"]) == {1, 2}


def test_run_query_zero_results_shows_empty_state_message(dock):
    dock.search_box.setText("nonexistent_query_xyz")
    dock.run_query()
    assert len(dock.current_result) == 0
    assert "0" in dock.results_count_label.text()
    assert "no matching artefacts" in dock.results_count_label.text().lower()
    assert dock.fetch_button.isEnabled() is False


def test_run_query_combines_text_category_and_period(dock):
    dock.search_box.setText("riihi")
    dock.category_selector.setCurrentText("Pottery")
    dock.selected_periods = ["Viking period"]
    dock.run_query()
    assert len(dock.current_result) == 1
    assert dock.current_result.iloc[0]["Site id"] == 1


# --- fetch button enable/disable + staleness tracking ------------------------

def test_fetch_button_enabled_when_results_nonempty(dock):
    dock.category_selector.setCurrentText(ALL_CATEGORIES_LABEL)
    dock.run_query()
    assert dock.fetch_button.isEnabled() is True


def test_fetch_button_disabled_when_results_empty(dock):
    dock.search_box.setText("nonexistent_query_xyz")
    dock.run_query()
    assert dock.fetch_button.isEnabled() is False


def test_map_layer_marked_stale_after_filter_change_post_fetch(dock, fake_qgis_core, monkeypatch):
    # Simulate having already fetched a layer once
    dock.output_layer_id = "fake-layer-id"
    dock.map_layer_is_stale = False

    dock.search_box.setText("axe")
    dock.run_query()

    assert dock.map_layer_is_stale is True
    assert "out of date" in dock.fetch_status_label.text().lower()


def test_map_layer_not_marked_stale_if_never_fetched(dock):
    assert dock.output_layer_id is None
    dock.search_box.setText("axe")
    dock.run_query()
    assert dock.map_layer_is_stale is False
    assert dock.fetch_status_label.text() == ""


# --- fetch_to_map_layer() ----------------------------------------------------

def test_fetch_to_map_layer_calls_export_layer_and_adds_to_project(dock, fake_qgis_core, monkeypatch):
    dock.category_selector.setCurrentText("Pottery")
    dock.run_query()
    assert len(dock.current_result) == 2

    mock_layer = MagicMock(name="new_layer")
    mock_layer.id.return_value = "layer-123"

    def _fake_export_layer(gdf, name, columns=None):
        return mock_layer

    monkeypatch.setattr("aada_explorer.export.export_layer", _fake_export_layer)

    dock.fetch_to_map_layer()

    fake_qgis_core.QgsProject.instance.return_value.addMapLayer.assert_called_once_with(mock_layer)
    assert dock.output_layer_id == "layer-123"
    assert dock.map_layer_is_stale is False
    assert "up to date" in dock.fetch_status_label.text().lower()


def test_fetch_to_map_layer_with_zero_results_removes_layer_instead(dock, fake_qgis_core):
    dock.search_box.setText("nonexistent_query_xyz")
    dock.run_query()
    assert len(dock.current_result) == 0

    dock.output_layer_id = "stale-layer-id"
    fake_qgis_core.QgsProject.instance.return_value.mapLayer.return_value = MagicMock()

    dock.fetch_to_map_layer()

    fake_qgis_core.QgsProject.instance.return_value.removeMapLayer.assert_called_once_with("stale-layer-id")
    assert dock.output_layer_id is None
    assert "nothing to fetch" in dock.fetch_status_label.text().lower()


def test_remove_output_layer_handles_already_removed_layer_gracefully(dock, fake_qgis_core):
    dock.output_layer_id = "already-gone-id"
    # Simulate the user having manually deleted it in the Layers panel
    fake_qgis_core.QgsProject.instance.return_value.mapLayer.return_value = None

    dock._remove_output_layer()  # should not raise

    fake_qgis_core.QgsProject.instance.return_value.removeMapLayer.assert_not_called()
    assert dock.output_layer_id is None


# --- export column selection --------------------------------------------------

def test_export_columns_uses_current_display_fields(dock):
    dock.current_display_fields = ["Type", "Municipality"]
    result = dock.current_result if dock.current_result is not None else _sample_gdf()
    columns = dock._export_columns(result)
    assert columns == ["Type", "Municipality"]


def test_export_columns_falls_back_to_default_if_display_fields_not_in_result(dock):
    dock.current_display_fields = ["Not A Real Column"]
    from aada_explorer.export import DEFAULT_ATTRIBUTE_COLUMNS
    result = _sample_gdf()
    columns = dock._export_columns(result)
    expected = [c for c in DEFAULT_ATTRIBUTE_COLUMNS if c in result.columns]
    assert columns == expected


# --- category selector -> Phase 1.3 field mapping (regression check) --------

def test_category_change_updates_fields_list_and_display_fields(dock):
    dock.category_selector.setCurrentText("Stone tools")
    assert "Rock type (Finnish)" in dock.current_display_fields
    assert dock.fields_list.count() > 0


def test_all_categories_uses_base_fields_only(dock):
    from aada_explorer.category_fields import BASE_FIELDS
    dock.category_selector.setCurrentText(ALL_CATEGORIES_LABEL)
    assert dock.current_display_fields == BASE_FIELDS


# --- data source resolution (no provider) ------------------------------------

def test_no_provider_disables_fetch_and_shows_no_data_message(qtbot, monkeypatch):
    def _fake_load_provider_none(self):
        self.provider = None
        self.category_options = [ALL_CATEGORIES_LABEL]
        self._status_text = "No dataset found."

    monkeypatch.setattr(AadaExplorerDockWidget, "_load_provider", _fake_load_provider_none)

    widget = AadaExplorerDockWidget()
    qtbot.addWidget(widget)

    assert widget.provider is None
    assert widget.fetch_button.isEnabled() is False
    assert "no data loaded" in widget.results_count_label.text().lower()

from shapely.geometry import Polygon, MultiPolygon


def _make_fake_active_layer(qtbot, monkeypatch, *, geometry_type, crs_authid, selected_wkts, name="TestPolygonLayer"):
    """
    Build a MagicMock standing in for a QGIS polygon layer with a
    controllable geometry type, CRS, and selected feature WKT geometries,
    and wire it up as qgis.utils.iface.activeLayer()'s return value.
    """
    fake_feature_list = []
    for wkt_str in selected_wkts:
        feature = MagicMock()
        feature.geometry.return_value.asWkt.return_value = wkt_str
        fake_feature_list.append(feature)

    fake_layer = MagicMock(name=name)
    fake_layer.name.return_value = name
    fake_layer.geometryType.return_value = geometry_type
    fake_layer.crs.return_value.authid.return_value = crs_authid
    fake_layer.selectedFeatures.return_value = fake_feature_list

    fake_iface = MagicMock()
    fake_iface.activeLayer.return_value = fake_layer

    import sys
    monkeypatch.setattr(sys.modules["qgis.utils"], "iface", fake_iface)

    return fake_layer


# --- area filter: happy path --------------------------------------------------

def test_use_selected_area_sets_polygon_from_single_feature(dock, fake_qgis_core, qtbot, monkeypatch):
    fake_qgis_core.QgsWkbTypes.PolygonGeometry = "PolygonGeometry"

    _make_fake_active_layer(
        qtbot, monkeypatch,
        geometry_type="PolygonGeometry",
        crs_authid="EPSG:4326",
        selected_wkts=["POLYGON ((0 0, 10 0, 10 10, 0 10, 0 0))"],
    )

    dock._on_use_selected_area()

    assert isinstance(dock.selected_area, Polygon)
    assert "Area filter active" in dock.area_status_label.text()
    assert "TestPolygonLayer" in dock.area_status_label.text()


def test_use_selected_area_unions_multiple_selected_features(dock, fake_qgis_core, qtbot, monkeypatch):
    fake_qgis_core.QgsWkbTypes.PolygonGeometry = "PolygonGeometry"

    _make_fake_active_layer(
        qtbot, monkeypatch,
        geometry_type="PolygonGeometry",
        crs_authid="EPSG:4326",
        selected_wkts=[
            "POLYGON ((0 0, 2 0, 2 2, 0 2, 0 0))",
            "POLYGON ((5 5, 7 5, 7 7, 5 7, 5 5))",
        ],
    )

    dock._on_use_selected_area()

    assert isinstance(dock.selected_area, (Polygon, MultiPolygon))
    assert "2 feature(s)" in dock.area_status_label.text()


def test_use_selected_area_triggers_query_refresh(dock, fake_qgis_core, qtbot, monkeypatch):
    fake_qgis_core.QgsWkbTypes.PolygonGeometry = "PolygonGeometry"

    # _sample_gdf() (from the dock fixture) has points at (22.0,60.0),
    # (22.1,60.1), (24.9,60.2), (21.0,60.5) -- a box covering only the
    # first two should narrow results to Site id 1, 2.
    _make_fake_active_layer(
        qtbot, monkeypatch,
        geometry_type="PolygonGeometry",
        crs_authid="EPSG:4326",
        selected_wkts=["POLYGON ((21.5 59.5, 22.5 59.5, 22.5 60.5, 21.5 60.5, 21.5 59.5))"],
    )

    dock._on_use_selected_area()

    assert set(dock.current_result["Site id"]) == {1, 2}


# --- area filter: refusal paths -----------------------------------------------

def test_use_selected_area_no_active_layer(dock, fake_qgis_utils):
    fake_qgis_utils.iface.activeLayer.return_value = None
    dock._on_use_selected_area()
    assert dock.selected_area is None
    assert "no active layer" in dock.area_status_label.text().lower()


def test_use_selected_area_non_polygon_layer(dock, fake_qgis_core, qtbot, monkeypatch):
    fake_qgis_core.QgsWkbTypes.PolygonGeometry = "PolygonGeometry"
    _make_fake_active_layer(
        qtbot, monkeypatch,
        geometry_type="PointGeometry",  # mismatch -- not the polygon sentinel
        crs_authid="EPSG:4326",
        selected_wkts=["POLYGON ((0 0, 1 0, 1 1, 0 1, 0 0))"],
    )
    dock._on_use_selected_area()
    assert dock.selected_area is None
    assert "not a polygon layer" in dock.area_status_label.text().lower()


def test_use_selected_area_no_selection(dock, fake_qgis_core, qtbot, monkeypatch):
    fake_qgis_core.QgsWkbTypes.PolygonGeometry = "PolygonGeometry"
    _make_fake_active_layer(
        qtbot, monkeypatch,
        geometry_type="PolygonGeometry",
        crs_authid="EPSG:4326",
        selected_wkts=[],  # nothing selected
    )
    dock._on_use_selected_area()
    assert dock.selected_area is None
    assert "no features selected" in dock.area_status_label.text().lower()


def test_use_selected_area_wrong_crs_refuses_without_reprojecting(dock, fake_qgis_core, qtbot, monkeypatch):
    fake_qgis_core.QgsWkbTypes.PolygonGeometry = "PolygonGeometry"
    _make_fake_active_layer(
        qtbot, monkeypatch,
        geometry_type="PolygonGeometry",
        crs_authid="EPSG:3067",  # a real Finnish CRS, but not EPSG:4326
        selected_wkts=["POLYGON ((0 0, 1 0, 1 1, 0 1, 0 0))"],
    )
    dock._on_use_selected_area()
    assert dock.selected_area is None
    assert "epsg:3067" in dock.area_status_label.text().lower()
    assert "epsg:4326" in dock.area_status_label.text().lower()


# --- clear area filter ----------------------------------------------------------

def test_clear_area_selection_resets_state(dock):
    dock.selected_area = Polygon([(0, 0), (1, 0), (1, 1), (0, 1)])
    dock.area_status_label.setText("Area filter active: 1 feature(s) from 'X'.")

    dock._clear_area_selection()

    assert dock.selected_area is None
    assert dock.area_status_label.text() == "No area filter applied."


def test_clear_area_selection_when_already_clear_is_a_no_op(dock):
    assert dock.selected_area is None
    dock._clear_area_selection()  # should not raise, should not change message unexpectedly
    assert dock.area_status_label.text() == "No area filter applied."

# --- fetch creates a new layer every time, never overwrites --------------

def test_fetch_creates_new_layer_each_call_no_removal(dock, fake_qgis_core, monkeypatch):
    dock.category_selector.setCurrentText("Pottery")
    dock.run_query()

    created_layers = []

    def _fake_export_layer(gdf, name, columns=None):
        mock_layer = MagicMock(name=f"layer-{name}")
        mock_layer.id.return_value = f"id-{len(created_layers)}"
        created_layers.append((name, mock_layer))
        return mock_layer

    monkeypatch.setattr("aada_explorer.export.export_layer", _fake_export_layer)

    dock.fetch_to_map_layer()
    dock.fetch_to_map_layer()

    assert len(created_layers) == 2
    add_calls = fake_qgis_core.QgsProject.instance.return_value.addMapLayer.call_args_list
    assert len(add_calls) == 2
    # Neither call should have triggered a removeMapLayer -- fetch never
    # removes previously fetched layers.
    fake_qgis_core.QgsProject.instance.return_value.removeMapLayer.assert_not_called()


def test_fetch_layer_name_reflects_active_filters(dock, fake_qgis_core, monkeypatch):
    dock.search_box.setText("axe")
    dock.category_selector.setCurrentText("Stone tools")
    dock.run_query()

    captured_names = []

    def _fake_export_layer(gdf, name, columns=None):
        captured_names.append(name)
        return MagicMock()

    monkeypatch.setattr("aada_explorer.export.export_layer", _fake_export_layer)

    dock.fetch_to_map_layer()

    assert captured_names[0] == "AADA: axe · Stone tools"


def test_fetch_status_label_confirms_fetch_not_staleness(dock, fake_qgis_core, monkeypatch):
    dock.category_selector.setCurrentText("Pottery")
    dock.run_query()
    monkeypatch.setattr("aada_explorer.export.export_layer", lambda gdf, name, columns=None: MagicMock())

    dock.fetch_to_map_layer()

    assert "Fetched" in dock.fetch_status_label.text()
    assert "stale" not in dock.fetch_status_label.text().lower()


def test_changing_filters_after_fetch_does_not_alter_status_label(dock, fake_qgis_core, monkeypatch):
    # Staleness tracking was removed entirely -- confirm changing a
    # filter after a fetch does NOT mutate the fetch_status_label (no
    # more "out of date" warning mechanism).
    dock.category_selector.setCurrentText("Pottery")
    dock.run_query()
    monkeypatch.setattr("aada_explorer.export.export_layer", lambda gdf, name, columns=None: MagicMock())
    dock.fetch_to_map_layer()

    label_after_fetch = dock.fetch_status_label.text()
    dock.search_box.setText("axe")
    dock.run_query()

    assert dock.fetch_status_label.text() == label_after_fetch


# --- clear all filters -----------------------------------------------------

def test_clear_all_filters_resets_everything(dock):
    dock.search_box.setText("axe")
    dock.category_selector.setCurrentText("Stone tools")
    dock.selected_periods = ["Viking period"]
    dock.timeline.selected = {"Viking period"}
    dock.selected_area = MagicMock()  # stand-in shapely polygon
    dock.area_status_label.setText("Area filter active: 1 feature(s) from 'X'.")

    dock.clear_all_filters()

    assert dock.search_box.text() == ""
    assert dock.category_selector.currentText() == ALL_CATEGORIES_LABEL
    assert dock.selected_periods == []
    assert dock.timeline.selected == set()
    assert dock.selected_area is None
    assert dock.area_status_label.text() == "No area filter applied."


def test_clear_all_filters_restores_full_results(dock):
    dock.category_selector.setCurrentText("Stone tools")
    dock.run_query()
    assert len(dock.current_result) < 4  # narrowed

    dock.clear_all_filters()

    assert len(dock.current_result) == 4  # back to full dataset


def test_clear_all_filters_updates_fields_list_to_base_fields(dock):
    from aada_explorer.category_fields import BASE_FIELDS
    dock.category_selector.setCurrentText("Stone tools")
    dock.clear_all_filters()
    assert dock.current_display_fields == BASE_FIELDS


# --- use current map view --------------------------------------------------

def test_use_map_view_sets_area_from_canvas_extent_same_crs(dock, fake_qgis_utils, fake_qgis_core, monkeypatch):
    fake_extent = MagicMock()
    fake_extent.xMinimum.return_value = 21.0
    fake_extent.yMinimum.return_value = 60.0
    fake_extent.xMaximum.return_value = 22.0
    fake_extent.yMaximum.return_value = 61.0

    fake_canvas = MagicMock()
    fake_canvas.extent.return_value = fake_extent
    fake_canvas.mapSettings.return_value.destinationCrs.return_value.authid.return_value = "EPSG:4326"
    fake_qgis_utils.iface.mapCanvas.return_value = fake_canvas

    fake_qgis_core.QgsCoordinateReferenceSystem.return_value.authid.return_value = "EPSG:4326"

    dock._on_use_map_view()

    assert dock.selected_area is not None
    assert "current map view" in dock.area_status_label.text().lower()
    # No transform should have been constructed since CRS already matches
    fake_qgis_core.QgsCoordinateTransform.assert_not_called()


def test_use_map_view_transforms_when_crs_differs(dock, fake_qgis_utils, fake_qgis_core, monkeypatch):
    fake_extent = MagicMock()
    fake_canvas = MagicMock()
    fake_canvas.extent.return_value = fake_extent
    fake_canvas.mapSettings.return_value.destinationCrs.return_value.authid.return_value = "EPSG:3067"
    fake_qgis_utils.iface.mapCanvas.return_value = fake_canvas

    fake_qgis_core.QgsCoordinateReferenceSystem.return_value.authid.return_value = "EPSG:4326"

    transformed_extent = MagicMock()
    transformed_extent.xMinimum.return_value = 21.0
    transformed_extent.yMinimum.return_value = 60.0
    transformed_extent.xMaximum.return_value = 22.0
    transformed_extent.yMaximum.return_value = 61.0
    fake_qgis_core.QgsCoordinateTransform.return_value.transformBoundingBox.return_value = transformed_extent

    dock._on_use_map_view()

    fake_qgis_core.QgsCoordinateTransform.assert_called_once()
    assert dock.selected_area is not None


def test_use_map_view_failure_shows_error_not_crash(dock, fake_qgis_utils):
    fake_qgis_utils.iface.mapCanvas.side_effect = RuntimeError("no canvas")
    dock._on_use_map_view()
    assert dock.selected_area is None
    assert "failed to read current map view" in dock.area_status_label.text().lower()


# --- era buttons -------------------------------------------------------------

def test_era_button_stone_age_selects_correct_periods(dock):
    from aada_explorer.temporal import get_periods_for_era
    dock._on_era_button_clicked("Stone Age")
    expected = set(get_periods_for_era("Stone Age"))
    assert dock.timeline.selected == expected


def test_era_button_iron_age_selects_correct_periods_and_triggers_query(dock):
    from aada_explorer.temporal import get_periods_for_era
    dock._on_era_button_clicked("Iron Age")
    assert dock.selected_periods == [p for p in dock.timeline.period_order if p in get_periods_for_era("Iron Age")]


def test_era_buttons_exist_for_all_three_eras(dock):
    from aada_explorer.temporal import ERA_ORDER
    assert set(dock.era_buttons.keys()) == set(ERA_ORDER)