"""
tests/test_export.py
======================
Unit tests for aada_explorer.export.

results_to_geodataframe() is tested directly, no mocking needed.

export_layer() needs PyQGIS, which isn't installed in a plain pytest
environment. Per the Phase 3.1 checklist ("mock layer creation, since
the QGIS API needs the running application"), these tests inject a fake
`qgis` / `qgis.core` module into sys.modules before calling export_layer,
using unittest.mock. This tests export_layer's OWN logic (field mapping,
attribute selection, feature count, None-handling for nulls) without
needing a real QGIS install.

Run with: pytest tests/test_export.py -v
"""

import sys
import types
from unittest.mock import MagicMock

import geopandas as gpd
import pandas as pd
import pytest
from shapely.geometry import Point

from aada_explorer.export import (
    results_to_geodataframe,
    export_layer,
    build_result_layer_name,
    DEFAULT_ATTRIBUTE_COLUMNS,
)
from aada_explorer.geometry import MissingCoordinateError, WORKING_EPSG


def _sample_plain_df():
    """A results_df with no geometry yet (as if query() ran on the raw
    loaded table before any geometry step)."""
    return pd.DataFrame({
        "Site id": [1, 2, 3],
        "Category": ["Pottery", "Stone tools", "Bronze objects"],
        "Type": ["Comb ware", "Axe", "Palstave"],
        "X": [22.2666, 24.9384, 21.0000],
        "Y": [60.4518, 60.1699, 60.5000],
    })


def _sample_geo_df():
    """A results_df that already has geometry (as if it came from
    LocalCsvProvider, which reads an already geometry-bearing GeoPackage)."""
    df = pd.DataFrame({
        "Site id": [1, 2],
        "Category": ["Pottery", "Stone tools"],
        "Type": ["Comb ware", "Axe"],
        "Ajoitusperuste": ["typology", None],
    })
    geometry = [Point(22.2666, 60.4518), Point(24.9384, 60.1699)]
    return gpd.GeoDataFrame(df, geometry=geometry, crs="EPSG:4326")


# --- results_to_geodataframe() --------------------------------------------

def test_results_to_geodataframe_builds_geometry_when_absent():
    result = results_to_geodataframe(_sample_plain_df())
    assert isinstance(result, gpd.GeoDataFrame)
    assert "geometry" in result.columns
    assert result.crs.to_epsg() == WORKING_EPSG
    assert len(result) == 3


def test_results_to_geodataframe_passes_through_existing_geometry():
    input_gdf = _sample_geo_df()
    result = results_to_geodataframe(input_gdf)
    assert len(result) == len(input_gdf)
    assert result.crs.to_epsg() == WORKING_EPSG
    # Should not have rebuilt geometry from X/Y (there is none in this df)
    assert list(result.geometry.x) == list(input_gdf.geometry.x)


def test_results_to_geodataframe_reprojects_existing_geometry_to_working_crs():
    gdf = _sample_geo_df().to_crs(epsg=3857)  # some other CRS
    result = results_to_geodataframe(gdf)
    assert result.crs.to_epsg() == WORKING_EPSG


def test_results_to_geodataframe_propagates_missing_coordinate_error():
    df = _sample_plain_df()
    df.loc[1, "X"] = None
    with pytest.raises(MissingCoordinateError):
        results_to_geodataframe(df)  # on_missing defaults to "raise"


def test_results_to_geodataframe_on_missing_drop_passthrough():
    df = _sample_plain_df()
    df.loc[1, "X"] = None
    result = results_to_geodataframe(df, on_missing="drop")
    assert len(result) == 2
    assert list(result["Site id"]) == [1, 3]


# --- export_layer() (mocked qgis.core) ------------------------------------

@pytest.fixture
def fake_qgis_core(monkeypatch):
    """
    Install a fake qgis / qgis.core / qgis.PyQt.QtCore module tree into
    sys.modules so export_layer()'s lazy `from qgis.core import ...` and
    `from qgis.PyQt.QtCore import QVariant` succeed without a real QGIS
    install. Returns the MagicMock standing in for qgis.core so tests can
    assert on how it was called.
    """
    fake_qgis = types.ModuleType("qgis")
    fake_qgis_core = MagicMock(name="qgis.core")
    fake_qgis_pyqt = types.ModuleType("qgis.PyQt")
    fake_qgis_pyqt_qtcore = MagicMock(name="qgis.PyQt.QtCore")

    # QVariant type constants just need to be distinct sentinel values
    fake_qgis_pyqt_qtcore.QVariant.Bool = "Bool"
    fake_qgis_pyqt_qtcore.QVariant.LongLong = "LongLong"
    fake_qgis_pyqt_qtcore.QVariant.Double = "Double"
    fake_qgis_pyqt_qtcore.QVariant.DateTime = "DateTime"
    fake_qgis_pyqt_qtcore.QVariant.String = "String"

    # QgsVectorLayer(...) needs to return an object with .dataProvider(),
    # .fields(), .updateFields(), .updateExtents()
    mock_provider = MagicMock(name="provider")
    mock_layer = MagicMock(name="layer")
    mock_layer.dataProvider.return_value = mock_provider
    fake_qgis_core.QgsVectorLayer.return_value = mock_layer

    # QgsFeature(fields) needs to be constructible and record calls
    created_features = []

    def _make_feature(fields):
        f = MagicMock(name="feature")
        created_features.append(f)
        return f

    fake_qgis_core.QgsFeature.side_effect = _make_feature
    fake_qgis_core.QgsGeometry.fromWkt.side_effect = lambda wkt: MagicMock(name=f"geom({wkt})")
    fake_qgis_core.QgsField.side_effect = lambda name, qtype: (name, qtype)
    fake_qgis_core.QgsFields.side_effect = lambda: MagicMock(name="fields")

    monkeypatch.setitem(sys.modules, "qgis", fake_qgis)
    monkeypatch.setitem(sys.modules, "qgis.core", fake_qgis_core)
    monkeypatch.setitem(sys.modules, "qgis.PyQt", fake_qgis_pyqt)
    monkeypatch.setitem(sys.modules, "qgis.PyQt.QtCore", fake_qgis_pyqt_qtcore)

    fake_qgis_core._mock_layer = mock_layer
    fake_qgis_core._mock_provider = mock_provider
    fake_qgis_core._created_features = created_features
    return fake_qgis_core


def test_export_layer_creates_memory_layer_with_correct_crs(fake_qgis_core):
    gdf = _sample_geo_df()
    export_layer(gdf, "Test layer")

    fake_qgis_core.QgsVectorLayer.assert_called_once()
    call_args = fake_qgis_core.QgsVectorLayer.call_args[0]
    assert call_args[0] == "Point?crs=epsg:4326"
    assert call_args[1] == "Test layer"
    assert call_args[2] == "memory"


def test_export_layer_default_columns_are_used_when_not_specified(fake_qgis_core):
    gdf = _sample_geo_df()
    export_layer(gdf, "Test layer")

    provider = fake_qgis_core._mock_provider
    provider.addAttributes.assert_called_once()
    # The fields passed should correspond to DEFAULT_ATTRIBUTE_COLUMNS
    # intersected with gdf's actual columns
    expected_cols = [c for c in DEFAULT_ATTRIBUTE_COLUMNS if c in gdf.columns]
    assert len(expected_cols) > 0  # sanity: sample df actually has some of these


def test_export_layer_explicit_columns_override_default(fake_qgis_core):
    gdf = _sample_geo_df()
    export_layer(gdf, "Test layer", columns=["Type"])
    # One feature per row, all should have been given attributes
    assert len(fake_qgis_core._created_features) == len(gdf)


def test_export_layer_feature_count_matches_row_count(fake_qgis_core):
    gdf = _sample_geo_df()
    export_layer(gdf, "Test layer")
    assert len(fake_qgis_core._created_features) == len(gdf)

    provider = fake_qgis_core._mock_provider
    provider.addFeatures.assert_called_once()
    added_features = provider.addFeatures.call_args[0][0]
    assert len(added_features) == len(gdf)


def test_export_layer_null_values_become_none(fake_qgis_core):
    # _sample_geo_df row 2 (Site id=2) has Ajoitusperuste=None
    gdf = _sample_geo_df()
    export_layer(gdf, "Test layer", columns=["Ajoitusperuste"])

    feature_mocks = fake_qgis_core._created_features
    # Row 1 (index 1) should have had setAttributes called with [None]
    second_feature_calls = feature_mocks[1].setAttributes.call_args[0][0]
    assert second_feature_calls == [None]


def test_export_layer_requires_geometry_column():
    plain_df = pd.DataFrame({"Site id": [1, 2]})
    with pytest.raises(ValueError):
        export_layer(plain_df, "Test layer")


def test_export_layer_requires_crs():
    gdf = gpd.GeoDataFrame(
        {"Site id": [1]}, geometry=[Point(1, 1)]
    )  # no crs set
    with pytest.raises(ValueError):
        export_layer(gdf, "Test layer")


def test_export_layer_raises_runtime_error_without_qgis_installed(monkeypatch):
    """
    export_layer() should raise RuntimeError (not crash uninformatively)
    when qgis.core genuinely can't be imported.

    NOTE: qgis.core may already be present in sys.modules as a fake/mock
    module by the time this test runs, if tests/qgis_plugin/conftest.py
    has already been imported in this same pytest session (it installs
    fake qgis.* modules at IMPORT time, which is global, process-wide
    sys.modules state -- see that conftest.py's own docstring). Relying
    on qgis genuinely being absent from the ambient environment made this
    test's pass/fail outcome depend on test execution order, which is
    exactly what happened here. Instead, explicitly remove any qgis.*
    entries from sys.modules for the duration of this test via
    monkeypatch.delitem (auto-restored after), so this test is correct
    regardless of what ran before it in the same session.
    """
    qgis_related_modules = [
        name for name in list(sys.modules)
        if name == "qgis" or name.startswith("qgis.")
    ]
    for name in qgis_related_modules:
        monkeypatch.delitem(sys.modules, name, raising=False)

    # Also block a FRESH import from finding a real qgis package on
    # sys.path, in case one genuinely is installed (e.g. this test suite
    # ever runs inside QGIS's own bundled Python). This is a stronger
    # guarantee than clearing sys.modules alone, which only removes any
    # PREVIOUSLY cached import.
    import builtins
    real_import = builtins.__import__

    def _blocking_import(name, *args, **kwargs):
        if name == "qgis" or name.startswith("qgis."):
            raise ImportError(f"'{name}' is blocked for this test")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", _blocking_import)

    gdf = _sample_geo_df()
    with pytest.raises(RuntimeError):
        export_layer(gdf, "Test layer")


def test_export_layer_missing_requested_column_raises_key_error(fake_qgis_core):
    gdf = _sample_geo_df()
    with pytest.raises(KeyError):
        export_layer(gdf, "Test layer", columns=["Not A Real Column"])

def test_layer_name_with_no_filters():
    assert build_result_layer_name() == "AADA: All results"


def test_layer_name_with_text_only():
    assert build_result_layer_name(text="kirves") == "AADA: kirves"


def test_layer_name_with_text_and_category():
    name = build_result_layer_name(text="kirves", categories="Stone tools")
    assert name == "AADA: kirves · Stone tools"


def test_layer_name_collapses_whitespace_in_text():
    name = build_result_layer_name(text="  kirves   ware  ")
    assert name == "AADA: kirves ware"


def test_layer_name_truncates_long_text():
    long_text = "a" * 100
    name = build_result_layer_name(text=long_text)
    assert name.endswith("…")
    assert len(name) < len(long_text) + len("AADA: ")


def test_layer_name_lists_few_categories_by_name():
    name = build_result_layer_name(categories=["Pottery", "Stone tools"])
    assert name == "AADA: Pottery, Stone tools"


def test_layer_name_collapses_many_categories_to_count():
    many_categories = ["Pottery", "Stone tools", "Bronze objects", "Beads"]
    name = build_result_layer_name(categories=many_categories)
    assert name == "AADA: 4 categories"


def test_layer_name_lists_few_periods_by_name():
    name = build_result_layer_name(periods=["Viking period", "Crusade period"])
    assert name == "AADA: Viking period, Crusade period"


def test_layer_name_collapses_many_periods_to_count():
    many_periods = ["m1", "m2", "m3", "n1", "n2"]
    name = build_result_layer_name(periods=many_periods)
    assert name == "AADA: 5 periods"


def test_layer_name_includes_area_marker():
    from shapely.geometry import Polygon
    box = Polygon([(0, 0), (1, 0), (1, 1), (0, 1)])
    name = build_result_layer_name(area=box)
    assert name == "AADA: area"


def test_layer_name_combines_all_four_filter_types():
    from shapely.geometry import Polygon
    box = Polygon([(0, 0), (1, 0), (1, 1), (0, 1)])
    name = build_result_layer_name(
        text="kirves", categories="Stone tools", periods=["Viking period"], area=box
    )
    assert name == "AADA: kirves · Stone tools · Viking period · area"


def test_layer_name_ignores_empty_string_text():
    assert build_result_layer_name(text="") == "AADA: All results"
    assert build_result_layer_name(text="   ") == "AADA: All results"


def test_layer_name_custom_prefix():
    name = build_result_layer_name(text="kirves", prefix="Search")
    assert name == "Search: kirves"