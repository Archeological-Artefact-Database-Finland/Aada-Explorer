"""
tests/qgis_plugin/test_dock_widget.py
=========================================
Unit tests for qgis_plugin.dock_widget.AadaExplorerDockWidget.

Focuses on the widget's LOGIC (data source resolution, export column
selection, area filtering, era buttons, clear-all, fetch-to-map-layer,
search-feedback, the site browser, boolean-query error handling) rather
than pixel-level UI layout.

qgis.core is mocked (see tests/qgis_plugin/conftest.py) -- QgsProject,
QgsApplication, QgsVectorLayer, etc. have no meaning outside a running
QGIS process. aada_explorer's own functions are REAL -- only the QGIS-
application boundary is mocked.

Run with: pytest tests/qgis_plugin/test_dock_widget.py -v
"""

from unittest.mock import MagicMock

import pandas as pd
import geopandas as gpd
import pytest
from shapely.geometry import Point, Polygon, MultiPolygon

from qgis_plugin.dock_widget import AadaExplorerDockWidget, ALL_CATEGORIES_LABEL


def _sample_gdf():
    df = pd.DataFrame({
        "Site id": [1, 2, 3, 4],
        "Category": ["Pottery", "Pottery", "Stone tools", "Bronze objects"],
        "Type": ["Comb ware", "Kärki ware", "Axe", "Palstave"],
        "Subtype": ["Pyheensilta", "Morby", None, None],
        "Site name": ["Riihi", "Riihi", "Kalliomäki", "Hovi"],
        "Municipality": ["Turku", "Turku", "Espoo", "Vantaa"],
        # Collection/Main number/Subnumber -- needed for KM-number search
        # tests; not present in earlier revisions of this fixture.
        "Collection": ["KM", "KM", "TYA", "KM"],
        "Main number": ["6746", "6747", "100", "9999"],
        "Subnumber": ["3", "1", "5", "2"],
        "photo_id": ["KM 6746_3", None, None, None],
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
    A dock widget instance with _load_provider() AND
    _load_photo_manifest() short-circuited, so these tests are isolated
    from both the real GeoPackage/CSV and the real bundled photo
    manifest on disk -- otherwise this fixture's behaviour depends on
    what files happen to exist in the dev checkout, which is exactly
    what caused test_photo_checkbox_and_button_disabled_when_no_manifest
    to fail once a real photo_manifest.json existed locally.
    """
    def _fake_load_provider(self):
        self.provider = _FakeProvider(_sample_gdf())
        self.category_options = [ALL_CATEGORIES_LABEL, "Pottery", "Stone tools", "Bronze objects"]
        self._status_text = "Loaded 4 rows (fake provider for testing)."

    def _fake_load_photo_manifest_empty(self):
        self.photo_manifest = {}
        self._photo_status_text = "No photo manifest available (test fixture)."

    monkeypatch.setattr(AadaExplorerDockWidget, "_load_provider", _fake_load_provider)
    monkeypatch.setattr(AadaExplorerDockWidget, "_load_photo_manifest", _fake_load_photo_manifest_empty)

    widget = AadaExplorerDockWidget()
    qtbot.addWidget(widget)
    return widget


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


# --- search + category preview wiring ---------------------------------------

def test_run_query_no_filters_shows_all_rows(dock):
    dock.search_box.setText("")
    dock.category_selector.setCurrentText(ALL_CATEGORIES_LABEL)
    dock.run_query()
    assert len(dock.current_result) == 4
    assert dock.results_count_label.text() == "Results: 4"


def test_run_query_category_filter_narrows_results(dock):
    dock.category_selector.setCurrentText("Pottery")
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


# --- fetch button enable/disable --------------------------------------------

def test_fetch_button_enabled_when_results_nonempty(dock):
    dock.category_selector.setCurrentText(ALL_CATEGORIES_LABEL)
    dock.run_query()
    assert dock.fetch_button.isEnabled() is True


def test_fetch_button_disabled_when_results_empty(dock):
    dock.search_box.setText("nonexistent_query_xyz")
    dock.run_query()
    assert dock.fetch_button.isEnabled() is False


# --- fetch_to_map_layer(): new layer every time, named from filters --------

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
    dock.category_selector.setCurrentText("Pottery")
    dock.run_query()
    monkeypatch.setattr("aada_explorer.export.export_layer", lambda gdf, name, columns=None: MagicMock())
    dock.fetch_to_map_layer()

    label_after_fetch = dock.fetch_status_label.text()
    dock.search_box.setText("axe")
    dock.run_query()

    assert dock.fetch_status_label.text() == label_after_fetch


def test_fetch_with_zero_results_shows_nothing_to_fetch_message(dock, fake_qgis_core):
    dock.search_box.setText("nonexistent_query_xyz")
    dock.run_query()
    assert len(dock.current_result) == 0

    dock.fetch_to_map_layer()

    assert "nothing to fetch" in dock.fetch_status_label.text().lower()
    fake_qgis_core.QgsProject.instance.return_value.addMapLayer.assert_not_called()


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


# --- category selector -> Phase 1.3 field mapping --------------------------

def test_category_change_updates_display_fields(dock):
    dock.category_selector.setCurrentText("Stone tools")
    assert "Rock type (Finnish)" in dock.current_display_fields


def test_all_categories_uses_base_fields_only(dock):
    from aada_explorer.category_fields import BASE_FIELDS
    dock.category_selector.setCurrentText(ALL_CATEGORIES_LABEL)
    assert dock.current_display_fields == BASE_FIELDS


# --- category selector: NoWheelComboBox (click-only) ------------------------

def test_category_selector_is_a_no_wheel_combo_box(dock):
    from qgis_plugin.dock_widget import NoWheelComboBox
    assert isinstance(dock.category_selector, NoWheelComboBox)


def test_category_selector_ignores_wheel_events(dock):
    fake_event = MagicMock()
    dock.category_selector.wheelEvent(fake_event)
    fake_event.ignore.assert_called_once()
    fake_event.accept.assert_not_called()


def test_category_selector_still_changes_via_click_equivalent(dock):
    # setCurrentText() exercises the same code path a click-driven
    # selection change would -- confirms the wheel-ignore override
    # doesn't accidentally block normal selection changes too.
    dock.category_selector.setCurrentText("Stone tools")
    assert dock.category_selector.currentText() == "Stone tools"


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


def test_view_photos_button_disabled_when_no_provider(qtbot, monkeypatch):
    def _fake_load_provider_none(self):
        self.provider = None
        self.category_options = [ALL_CATEGORIES_LABEL]
        self._status_text = "No dataset found."

    monkeypatch.setattr(AadaExplorerDockWidget, "_load_provider", _fake_load_provider_none)

    widget = AadaExplorerDockWidget()
    qtbot.addWidget(widget)

    assert widget.view_photos_button.isEnabled() is False


def test_view_photos_button_enabled_without_manifest_when_provider_loaded(dock):
    # `dock` has an EMPTY photo manifest but a loaded provider -- the
    # browser no longer requires photos to be useful, so the button
    # should still be enabled.
    assert dock.view_photos_button.isEnabled() is True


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
        geometry_type="PointGeometry",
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
        selected_wkts=[],
    )
    dock._on_use_selected_area()
    assert dock.selected_area is None
    assert "no features selected" in dock.area_status_label.text().lower()


def test_use_selected_area_wrong_crs_refuses_without_reprojecting(dock, fake_qgis_core, qtbot, monkeypatch):
    from aada_explorer.crs_config import get_working_epsg

    fake_qgis_core.QgsWkbTypes.PolygonGeometry = "PolygonGeometry"
    _make_fake_active_layer(
        qtbot, monkeypatch,
        geometry_type="PolygonGeometry",
        crs_authid="EPSG:3067",
        selected_wkts=["POLYGON ((0 0, 1 0, 1 1, 0 1, 0 0))"],
    )
    dock._on_use_selected_area()
    assert dock.selected_area is None
    assert "epsg:3067" in dock.area_status_label.text().lower()
    assert f"epsg:{get_working_epsg()}" in dock.area_status_label.text().lower()


def test_use_selected_area_message_reflects_changed_working_crs(dock, fake_qgis_core, qtbot, monkeypatch):
    from aada_explorer.crs_config import temporary_working_epsg

    fake_qgis_core.QgsWkbTypes.PolygonGeometry = "PolygonGeometry"
    with temporary_working_epsg(3067):
        _make_fake_active_layer(
            qtbot, monkeypatch,
            geometry_type="PolygonGeometry",
            crs_authid="EPSG:4326",
            selected_wkts=["POLYGON ((0 0, 1 0, 1 1, 0 1, 0 0))"],
        )
        dock._on_use_selected_area()
        assert "epsg:3067" in dock.area_status_label.text().lower()


# --- clear area filter ----------------------------------------------------------

def test_clear_area_selection_resets_state(dock):
    dock.selected_area = Polygon([(0, 0), (1, 0), (1, 1), (0, 1)])
    dock.area_status_label.setText("Area filter active: 1 feature(s) from 'X'.")

    dock._clear_area_selection()

    assert dock.selected_area is None
    assert dock.area_status_label.text() == "No area filter applied."


def test_clear_area_selection_when_already_clear_is_a_no_op(dock):
    assert dock.selected_area is None
    dock._clear_area_selection()
    assert dock.area_status_label.text() == "No area filter applied."


# --- clear all filters -----------------------------------------------------

def test_clear_all_filters_resets_everything(dock):
    dock.search_box.setText("axe")
    dock.category_selector.setCurrentText("Stone tools")
    dock.selected_periods = ["Viking period"]
    dock.timeline.selected = {"Viking period"}
    dock.selected_area = MagicMock()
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
    assert len(dock.current_result) < 4

    dock.clear_all_filters()

    assert len(dock.current_result) == 4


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
    expected = [p for p in dock.timeline.period_order if p in get_periods_for_era("Iron Age")]
    assert dock.selected_periods == expected


def test_era_buttons_exist_for_all_three_eras(dock):
    from aada_explorer.temporal import ERA_ORDER
    assert set(dock.era_buttons.keys()) == set(ERA_ORDER)


@pytest.fixture
def dock_with_photos(qtbot, monkeypatch):
    """Same as `dock`, but also injects a known photo manifest, so
    photo-related widgets are enabled and testable."""
    from aada_explorer.photos import PhotoReference

    def _fake_load_provider(self):
        self.provider = _FakeProvider(_sample_gdf())
        self.category_options = [ALL_CATEGORIES_LABEL, "Pottery", "Stone tools", "Bronze objects"]
        self._status_text = "Loaded 4 rows (fake provider for testing)."

    def _fake_load_photo_manifest(self):
        self.photo_manifest = {
            "KM 6746_3": [
                PhotoReference(photo_id="KM 6746_3", suffix="a", url="https://example.org/wp/6746-3a.jpg"),
                PhotoReference(photo_id="KM 6746_3", suffix="b", url="https://example.org/wp/6746-3b.jpg"),
            ],
        }
        self._photo_status_text = "Loaded photo manifest: 1 artefact(s), 2 photo(s)."

    monkeypatch.setattr(AadaExplorerDockWidget, "_load_provider", _fake_load_provider)
    monkeypatch.setattr(AadaExplorerDockWidget, "_load_photo_manifest", _fake_load_photo_manifest)

    widget = AadaExplorerDockWidget()
    qtbot.addWidget(widget)
    return widget


def _make_fake_active_layer_with_site_id_field(qtbot, monkeypatch, *, has_site_id_field, selected_site_ids, name="TestPointLayer"):
    """Fake active layer for photo-browsing tests: controls whether the
    layer has a 'Site id' field, and what Site id value(s) its selected
    feature(s) carry."""
    fake_features = []
    for site_id in selected_site_ids:
        feature = MagicMock()
        feature.attribute.return_value = site_id
        fake_features.append(feature)

    fake_layer = MagicMock(name=name)
    fake_layer.name.return_value = name
    fake_layer.fields.return_value.indexOf.return_value = 0 if has_site_id_field else -1
    fake_layer.selectedFeatures.return_value = fake_features

    fake_iface = MagicMock()
    fake_iface.activeLayer.return_value = fake_layer

    import sys
    monkeypatch.setattr(sys.modules["qgis.utils"], "iface", fake_iface)

    return fake_layer


# --- photo_id column always included when manifest present (no checkbox) ---

def test_fetch_always_includes_photo_id_column_when_manifest_present(dock_with_photos, fake_qgis_core, monkeypatch):
    dock_with_photos.category_selector.setCurrentText(ALL_CATEGORIES_LABEL)
    dock_with_photos.run_query()

    captured_columns = []

    def _fake_export_layer(gdf, name, columns=None):
        captured_columns.append(columns)
        return MagicMock()

    monkeypatch.setattr("aada_explorer.export.export_layer", _fake_export_layer)
    dock_with_photos.fetch_to_map_layer()

    assert "photo_id" in captured_columns[0]


def test_fetch_omits_photo_id_column_when_no_manifest(dock, fake_qgis_core, monkeypatch):
    dock.category_selector.setCurrentText(ALL_CATEGORIES_LABEL)
    dock.run_query()

    captured_columns = []

    def _fake_export_layer(gdf, name, columns=None):
        captured_columns.append(columns)
        return MagicMock()

    monkeypatch.setattr("aada_explorer.export.export_layer", _fake_export_layer)
    dock.fetch_to_map_layer()

    assert "photo_id" not in captured_columns[0]


# --- photo coverage messaging -----------------------------------------------

def test_photo_coverage_message_when_no_manifest(dock):
    from aada_explorer.query import query as combined_query
    result = combined_query(dock.provider.data)
    message = dock._photo_coverage_message(result)
    assert "manifest unavailable" in message.lower()


def test_photo_coverage_message_partial_availability(dock_with_photos):
    from aada_explorer.query import query as combined_query
    result = combined_query(dock_with_photos.provider.data)
    message = dock_with_photos._photo_coverage_message(result)
    assert "1 of 1" in message


def test_photo_coverage_message_zero_photo_ids_present(dock_with_photos):
    filtered = dock_with_photos.provider.data[dock_with_photos.provider.data["photo_id"].isna()]
    message = dock_with_photos._photo_coverage_message(filtered)
    assert "no artefacts in this result have a photo_id" in message.lower()


def test_fetch_status_includes_coverage_message(dock_with_photos, fake_qgis_core, monkeypatch):
    dock_with_photos.category_selector.setCurrentText(ALL_CATEGORIES_LABEL)
    dock_with_photos.run_query()
    monkeypatch.setattr("aada_explorer.export.export_layer", lambda gdf, name, columns=None: MagicMock())

    dock_with_photos.fetch_to_map_layer()

    assert "Fetched" in dock_with_photos.fetch_status_label.text()
    assert "photo" in dock_with_photos.fetch_status_label.text().lower()


# --- view site artefacts: site-based flow, single selection -----------------

def test_view_photos_no_provider_shows_no_dataset_message(qtbot, monkeypatch, fake_qgis_utils):
    def _fake_load_provider_none(self):
        self.provider = None
        self.category_options = [ALL_CATEGORIES_LABEL]
        self._status_text = "No dataset found."

    def _fake_load_photo_manifest_empty(self):
        self.photo_manifest = {}
        self._photo_status_text = "No photo manifest available (test fixture)."

    monkeypatch.setattr(AadaExplorerDockWidget, "_load_provider", _fake_load_provider_none)
    monkeypatch.setattr(AadaExplorerDockWidget, "_load_photo_manifest", _fake_load_photo_manifest_empty)

    widget = AadaExplorerDockWidget()
    qtbot.addWidget(widget)

    widget._on_view_photos_clicked()

    assert "no dataset loaded" in widget.photos_status_label.text().lower()


def test_view_photos_no_active_layer(dock_with_photos, fake_qgis_utils):
    fake_qgis_utils.iface.activeLayer.return_value = None
    dock_with_photos._on_view_photos_clicked()
    assert "no active layer" in dock_with_photos.photos_status_label.text().lower()


def test_view_photos_layer_missing_site_id_field(dock_with_photos, qtbot, monkeypatch):
    _make_fake_active_layer_with_site_id_field(
        qtbot, monkeypatch, has_site_id_field=False, selected_site_ids=[],
    )
    dock_with_photos._on_view_photos_clicked()
    assert "no 'site id' field" in dock_with_photos.photos_status_label.text().lower()


def test_view_photos_no_selection(dock_with_photos, qtbot, monkeypatch):
    _make_fake_active_layer_with_site_id_field(
        qtbot, monkeypatch, has_site_id_field=True, selected_site_ids=[],
    )
    dock_with_photos._on_view_photos_clicked()
    assert "no feature selected" in dock_with_photos.photos_status_label.text().lower()


def test_view_photos_unknown_site_shows_no_artefacts_message(dock_with_photos, qtbot, monkeypatch):
    _make_fake_active_layer_with_site_id_field(
        qtbot, monkeypatch, has_site_id_field=True, selected_site_ids=[999],
    )
    dock_with_photos._on_view_photos_clicked()
    assert "no artefacts found for site" in dock_with_photos.photos_status_label.text().lower()


def test_view_photos_success_opens_site_dialog(dock_with_photos, qtbot, monkeypatch):
    _make_fake_active_layer_with_site_id_field(
        qtbot, monkeypatch, has_site_id_field=True, selected_site_ids=[1],
    )

    mock_dialog_instance = MagicMock()
    mock_dialog_class = MagicMock(return_value=mock_dialog_instance)
    monkeypatch.setattr("qgis_plugin.dock_widget.SiteArtefactListDialog", mock_dialog_class)

    dock_with_photos._on_view_photos_clicked()

    mock_dialog_class.assert_called_once()
    call_args, call_kwargs = mock_dialog_class.call_args
    # Site id arrives as a string -- every selected feature's attribute
    # value gets str()'d during multi-feature aggregation (see the
    # "multiple selected, same site" tests below), even for a single
    # selection, since it goes through the same code path either way.
    assert call_args[0] == "1"
    assert len(call_args[1]) == 1
    assert call_args[1][0]["photo_id"] == "KM 6746_3"
    mock_dialog_instance.exec_.assert_called_once()


def test_view_photos_works_without_manifest_shows_artefact_anyway(dock, qtbot, monkeypatch):
    # `dock` (not `dock_with_photos`) has an EMPTY photo manifest -- the
    # site browser should still open and list the artefact at site 1,
    # just with no photos available for it.
    _make_fake_active_layer_with_site_id_field(
        qtbot, monkeypatch, has_site_id_field=True, selected_site_ids=[1],
    )

    mock_dialog_instance = MagicMock()
    mock_dialog_class = MagicMock(return_value=mock_dialog_instance)
    monkeypatch.setattr("qgis_plugin.dock_widget.SiteArtefactListDialog", mock_dialog_class)

    dock._on_view_photos_clicked()

    mock_dialog_class.assert_called_once()
    call_args, _ = mock_dialog_class.call_args
    assert len(call_args[1]) == 1


# --- view site artefacts: multi-feature selection ----------------------------

def test_view_photos_multiple_selected_same_site_opens_dialog(dock_with_photos, qtbot, monkeypatch):
    _make_fake_active_layer_with_site_id_field(
        qtbot, monkeypatch, has_site_id_field=True, selected_site_ids=[1, 1],
    )

    mock_dialog_instance = MagicMock()
    mock_dialog_class = MagicMock(return_value=mock_dialog_instance)
    monkeypatch.setattr("qgis_plugin.dock_widget.SiteArtefactListDialog", mock_dialog_class)

    dock_with_photos._on_view_photos_clicked()

    mock_dialog_class.assert_called_once()
    call_args, _ = mock_dialog_class.call_args
    assert call_args[0] == "1"
    mock_dialog_instance.exec_.assert_called_once()


def test_view_photos_multiple_selected_different_sites_shows_error(dock_with_photos, qtbot, monkeypatch):
    _make_fake_active_layer_with_site_id_field(
        qtbot, monkeypatch, has_site_id_field=True, selected_site_ids=[1, 2],
    )
    dock_with_photos._on_view_photos_clicked()
    text = dock_with_photos.photos_status_label.text().lower()
    assert "different sites" in text
    assert "select points from a single site only" in text


def test_view_photos_selected_features_with_no_site_id_value_shows_message(dock_with_photos, qtbot, monkeypatch):
    _make_fake_active_layer_with_site_id_field(
        qtbot, monkeypatch, has_site_id_field=True, selected_site_ids=[None],
    )
    dock_with_photos._on_view_photos_clicked()
    assert "no site id value" in dock_with_photos.photos_status_label.text().lower()


# --- _get_site_artefacts() ---------------------------------------------------

def test_get_site_artefacts_returns_all_artefacts_at_site(dock_with_photos):
    artefacts = dock_with_photos._get_site_artefacts(1)
    assert len(artefacts) == 1
    assert artefacts[0]["photo_id"] == "KM 6746_3"
    assert artefacts[0]["Category"] == "Pottery"


def test_get_site_artefacts_includes_artefacts_without_photos(dock_with_photos):
    # Site 2 has no photo_id at all in the fixture -- should still be
    # returned (unlike the old, photo-only-filtered version of this
    # method).
    artefacts = dock_with_photos._get_site_artefacts(2)
    assert len(artefacts) == 1
    assert artefacts[0]["photo_id"] == ""


def test_get_site_artefacts_works_even_with_no_manifest_loaded(dock):
    # `dock` has an EMPTY photo manifest -- artefacts should still come
    # back, since manifest availability is no longer a precondition for
    # this method at all.
    artefacts = dock._get_site_artefacts(1)
    assert len(artefacts) == 1
    assert artefacts[0]["photo_id"] == "KM 6746_3"


def test_get_site_artefacts_unknown_site_returns_empty(dock_with_photos):
    assert dock_with_photos._get_site_artefacts(999) == []


def test_get_site_artefacts_no_provider_returns_empty(dock):
    dock.provider = None
    assert dock._get_site_artefacts(1) == []


def test_get_site_artefacts_returns_multiple_at_same_site(dock_with_photos):
    custom_df = pd.DataFrame({
        "Site id": [1, 1, 2],
        "Phase": ["IA", "IA", "BA"],
        "Category": ["Pottery", "Pottery", "Bronze objects"],
        "Type": ["Comb ware", "Kärki ware", "Palstave"],
        "Subtype": ["Pyheensilta", "Morby", None],
        "photo_id": ["KM 6746_3", "KM 6746_5", None],
    })
    custom_gdf = gpd.GeoDataFrame(
        custom_df, geometry=[Point(0, 0), Point(0, 0), Point(1, 1)], crs="EPSG:4326"
    )
    dock_with_photos.provider.data = custom_gdf

    artefacts = dock_with_photos._get_site_artefacts(1)

    # BOTH rows at site 1 come back, regardless of whether "KM 6746_5"
    # has a manifest entry -- unlike the old photo-only-filtered
    # version of this method.
    assert len(artefacts) == 2
    assert {a["photo_id"] for a in artefacts} == {"KM 6746_3", "KM 6746_5"}


def test_get_site_artefacts_includes_detail_fields(dock_with_photos):
    from qgis_plugin.photo_carousel import DETAIL_FIELDS
    artefacts = dock_with_photos._get_site_artefacts(1)
    for field_name in DETAIL_FIELDS:
        assert field_name in artefacts[0]


# --- _row_to_artefact_dict() (module-level helper) ---------------------------

def test_row_to_artefact_dict_normalizes_nan_photo_id():
    from qgis_plugin.dock_widget import _row_to_artefact_dict
    row = pd.Series({
        "Phase": "IA", "Category": "Pottery", "Type": "Comb ware",
        "Subtype": None, "photo_id": float("nan"),
    })
    artefact = _row_to_artefact_dict(row)
    assert artefact["photo_id"] == ""


def test_row_to_artefact_dict_keeps_real_photo_id():
    from qgis_plugin.dock_widget import _row_to_artefact_dict
    row = pd.Series({"photo_id": "KM 6746_3"})
    artefact = _row_to_artefact_dict(row)
    assert artefact["photo_id"] == "KM 6746_3"


def test_row_to_artefact_dict_includes_all_detail_fields():
    from qgis_plugin.dock_widget import _row_to_artefact_dict
    from qgis_plugin.photo_carousel import DETAIL_FIELDS
    row = pd.Series({"Ajoitusperuste": "typology"})
    artefact = _row_to_artefact_dict(row)
    for field_name in DETAIL_FIELDS:
        assert field_name in artefact


# --- search field checkboxes --------------------------------------------------

def test_default_search_fields_checked_by_default(dock):
    from aada_explorer.query import DEFAULT_SEARCH_FIELDS
    for field, checkbox in dock.search_field_checkboxes.items():
        assert checkbox.isChecked() == (field in DEFAULT_SEARCH_FIELDS)


def test_unchecking_a_default_field_narrows_search(dock):
    dock.search_box.setText("riihi")
    dock.run_query()
    assert len(dock.current_result) == 2

    dock.search_field_checkboxes["Site name"].setChecked(False)
    dock.run_query()
    assert len(dock.current_result) == 0


def test_unchecking_all_search_fields_matches_nothing_with_specific_message(dock):
    dock.search_box.setText("riihi")
    for checkbox in dock.search_field_checkboxes.values():
        checkbox.setChecked(False)
    dock.run_query()

    assert len(dock.current_result) == 0
    assert "no search fields selected" in dock.results_count_label.text().lower()


def test_finnish_search_fields_unchecked_by_default(dock):
    assert dock.search_field_checkboxes["Type (Finnish)"].isChecked() is False
    assert dock.search_field_checkboxes["Subtype (Finnish)"].isChecked() is False


def test_clear_all_filters_resets_search_field_checkboxes(dock):
    from aada_explorer.query import DEFAULT_SEARCH_FIELDS

    dock.search_field_checkboxes["Site name"].setChecked(False)
    dock.search_field_checkboxes["Type (Finnish)"].setChecked(True)

    dock.clear_all_filters()

    for field, checkbox in dock.search_field_checkboxes.items():
        assert checkbox.isChecked() == (field in DEFAULT_SEARCH_FIELDS)


def test_search_tip_label_mentions_partial_and_case_insensitive(dock):
    tip_text = dock.search_tip_label.text().lower()
    assert "partial" in tip_text
    assert "case-insensitive" in tip_text


def test_search_button_still_triggers_query_from_new_position(dock):
    dock.search_box.setText("axe")
    dock.search_button.click()
    assert len(dock.current_result) == 1


def test_results_preview_includes_site_name(dock):
    dock.category_selector.setCurrentText(ALL_CATEGORIES_LABEL)
    dock.run_query()

    preview_items = [dock.results_list.item(i).text() for i in range(dock.results_list.count())]
    assert any("Riihi" in item for item in preview_items)


# --- search feedback label ---------------------------------------------------

def test_search_feedback_blank_when_no_search_text(dock):
    dock.search_box.setText("")
    dock.run_query()
    assert dock.search_feedback_label.text() == ""


def test_search_feedback_shows_singular_match_count(dock):
    dock.search_box.setText("axe")
    dock.run_query()
    assert "found 1 artefact matching 'axe'" in dock.search_feedback_label.text().lower()


def test_search_feedback_pluralizes_correctly(dock):
    dock.search_box.setText("riihi")
    dock.run_query()
    assert "found 2 artefacts matching 'riihi'" in dock.search_feedback_label.text().lower()


def test_search_feedback_shows_zero_matches_message(dock):
    dock.search_box.setText("nonexistent_query_xyz")
    dock.run_query()
    assert "no artefacts found matching" in dock.search_feedback_label.text().lower()


def test_search_feedback_clears_when_search_box_cleared(dock):
    dock.search_box.setText("axe")
    dock.run_query()
    assert dock.search_feedback_label.text() != ""

    dock.search_box.setText("")
    dock.run_query()
    assert dock.search_feedback_label.text() == ""


def test_search_feedback_updates_when_another_filter_changes_while_text_present(dock):
    dock.search_box.setText("riihi")
    dock.category_selector.setCurrentText(ALL_CATEGORIES_LABEL)
    dock.run_query()
    assert "found 2 artefacts" in dock.search_feedback_label.text().lower()

    dock.category_selector.setCurrentText("Pottery")
    assert "found 2 artefacts" in dock.search_feedback_label.text().lower()


# --- results-list click-through (before fetching to the map) ----------------

def test_results_list_item_activation_opens_carousel(dock, monkeypatch):
    dock.category_selector.setCurrentText(ALL_CATEGORIES_LABEL)
    dock.run_query()

    opened_with = []

    class _FakeDialog:
        def __init__(self, photo_refs, artefact_info=None, parent=None):
            opened_with.append((photo_refs, artefact_info))
        def exec(self):
            pass

    monkeypatch.setattr("qgis_plugin.dock_widget.PhotoCarouselDialog", _FakeDialog)

    item = dock.results_list.item(0)
    dock._on_result_item_activated(item)

    assert len(opened_with) == 1
    _, artefact_info = opened_with[0]
    assert artefact_info["Category"] == "Pottery"


def test_results_list_item_activation_uses_photo_manifest_when_available(dock_with_photos, monkeypatch):
    dock_with_photos.category_selector.setCurrentText(ALL_CATEGORIES_LABEL)
    dock_with_photos.run_query()

    opened_with = []

    class _FakeDialog:
        def __init__(self, photo_refs, artefact_info=None, parent=None):
            opened_with.append(photo_refs)
        def exec(self):
            pass

    monkeypatch.setattr("qgis_plugin.dock_widget.PhotoCarouselDialog", _FakeDialog)

    # Row 0 is Site id 1 -- "KM 6746_3", which has 2 photos in the
    # dock_with_photos fixture's manifest.
    item = dock_with_photos.results_list.item(0)
    dock_with_photos._on_result_item_activated(item)

    assert len(opened_with[0]) == 2


def test_activating_unknown_results_item_is_a_no_op(dock, monkeypatch):
    from qgis.PyQt.QtWidgets import QListWidgetItem

    dock.category_selector.setCurrentText(ALL_CATEGORIES_LABEL)
    dock.run_query()

    called = MagicMock()
    monkeypatch.setattr("qgis_plugin.dock_widget.PhotoCarouselDialog", called)

    orphan_item = QListWidgetItem("not in the list")  # never added -> row() == -1
    dock._on_result_item_activated(orphan_item)

    called.assert_not_called()


# --- boolean query syntax errors ----------------------------------------------

def test_malformed_query_shows_error_not_crash(dock):
    dock.search_box.setText("axe AND")
    dock.run_query()  # should not raise

    assert dock.current_result is None
    assert "search query error" in dock.search_feedback_label.text().lower()
    assert dock.fetch_button.isEnabled() is False


def test_malformed_query_results_count_label_indicates_error(dock):
    dock.search_box.setText('"Axe" bronze')
    dock.run_query()
    assert "search query error" in dock.results_count_label.text().lower()


def test_fixing_a_malformed_query_recovers_normally(dock):
    dock.search_box.setText("axe AND")
    dock.run_query()
    assert dock.current_result is None

    dock.search_box.setText("axe")
    dock.run_query()
    assert dock.current_result is not None
    assert len(dock.current_result) == 1


def test_malformed_query_does_not_crash_timeline_density_refresh(dock):
    dock.search_box.setText("axe AND")
    dock._refresh_timeline_density()  # should not raise
    assert all(count == 0 for count in dock.timeline.density.values())


def test_boolean_and_query_narrows_results(dock):
    dock.search_box.setText('"Riihi" AND "Turku"')
    dock.run_query()
    assert set(dock.current_result["Site id"]) == {1, 2}


def test_boolean_or_query_widens_results(dock):
    dock.search_box.setText("axe OR palstave")
    dock.run_query()
    assert set(dock.current_result["Site id"]) == {3, 4}


# --- KM-number search integration --------------------------------------------

def test_search_km_number_via_dock(dock):
    dock.search_box.setText("KM 6746_3")
    dock.run_query()
    assert len(dock.current_result) == 1
    assert dock.current_result.iloc[0]["Site id"] == 1


def test_search_bare_main_number_via_dock(dock):
    dock.search_box.setText("6747")
    dock.run_query()
    assert len(dock.current_result) == 1
    assert dock.current_result.iloc[0]["Site id"] == 2


def test_km_number_search_ignores_unchecked_search_fields(dock):
    for checkbox in dock.search_field_checkboxes.values():
        checkbox.setChecked(False)
    dock.search_box.setText("KM 6746_3")
    dock.run_query()
    assert len(dock.current_result) == 1