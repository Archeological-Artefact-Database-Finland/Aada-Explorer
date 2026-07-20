"""
tests/test_geometry.py
=========================
Unit tests for aada_explorer.geometry.

Run with: pytest tests/test_geometry.py -v
"""

import geopandas as gpd
import pandas as pd
import pytest

from aada_explorer.geometry import (
    build_point_geometry,
    save_runtime_geopackage,
    load_runtime_geopackage,
    MissingCoordinateError,
)
from aada_explorer.crs_config import get_working_epsg, temporary_working_epsg


def _sample_df():
    return pd.DataFrame({
        "Phase": ["SA", "BA", "IA"],
        "Site id": [1, 2, 3],
        "Main number": [10, 20, 30],
        "Category": ["Pottery", "Stone tools", "Bronze objects"],
        # WGS84 pair
        "X": [22.2666, 24.9384, 21.0000],
        "Y": [60.4518, 60.1699, 60.5000],
        # KKJ pair (approximate equivalents, for the kkj-pair test)
        "i": [3232000.0, 3387000.0, 3120000.0],
        "p": [6706000.0, 6672000.0, 6710000.0],
        "z": [10.0, 5.0, 8.0],
    })


def test_build_point_geometry_wgs84():
    df = _sample_df()
    gdf = build_point_geometry(df, coordinate_pair="wgs84")
    assert isinstance(gdf, gpd.GeoDataFrame)
    assert gdf.crs.to_epsg() == get_working_epsg()
    assert len(gdf) == len(df)
    assert list(gdf.geometry.x) == list(df["X"])
    assert list(gdf.geometry.y) == list(df["Y"])


def test_build_point_geometry_kkj_reprojects_to_working_crs():
    df = _sample_df()
    gdf = build_point_geometry(df, coordinate_pair="kkj")
    assert gdf.crs.to_epsg() == get_working_epsg()
    # After reprojection the coordinates should land in a plausible
    # lon/lat range for Finland, not raw KKJ metre values.
    assert gdf.geometry.x.between(19, 32).all()
    assert gdf.geometry.y.between(59, 71).all()


def test_missing_wgs84_coordinates_raises():
    df = _sample_df()
    df.loc[1, "X"] = None
    with pytest.raises(MissingCoordinateError) as excinfo:
        build_point_geometry(df, coordinate_pair="wgs84")
    assert 1 in excinfo.value.bad_rows


def test_missing_kkj_coordinates_raises():
    df = _sample_df()
    df.loc[2, "p"] = None
    with pytest.raises(MissingCoordinateError) as excinfo:
        build_point_geometry(df, coordinate_pair="kkj")
    assert 2 in excinfo.value.bad_rows


def test_unknown_coordinate_pair_raises_value_error():
    df = _sample_df()
    with pytest.raises(ValueError):
        build_point_geometry(df, coordinate_pair="not_a_real_pair")


def test_missing_column_raises_key_error():
    df = _sample_df().drop(columns=["Y"])
    with pytest.raises(KeyError):
        build_point_geometry(df, coordinate_pair="wgs84")


def test_save_and_load_runtime_geopackage(tmp_path):
    df = _sample_df()
    out_path = tmp_path / "aada_runtime.gpkg"
    written_path = save_runtime_geopackage(df, out_path)
    assert written_path.exists()

    reloaded = load_runtime_geopackage(written_path)
    assert isinstance(reloaded, gpd.GeoDataFrame)
    assert reloaded.crs.to_epsg() == get_working_epsg()
    assert len(reloaded) == len(df)


def test_build_point_geometry_auto_mixed_rows_falls_back_to_kkj():
    """One row has full X/Y, one row is missing X but has full p/i --
    auto mode should fill in the second row via KKJ reprojection instead
    of raising, and preserve original row order."""
    df = pd.DataFrame({
        "Phase": ["SA", "BA"],
        "Site id": [1, 2],
        "Main number": [10, 20],
        "Category": ["Pottery", "Stone tools"],
        "X": [22.2666, None],
        "Y": [60.4518, None],
        "i": [3232000.0, 3387000.0],
        "p": [6706000.0, 6672000.0],
    })
    gdf = build_point_geometry(df, coordinate_pair="auto")
    assert gdf.crs.to_epsg() == get_working_epsg()
    assert len(gdf) == 2
    # Row order preserved
    assert list(gdf.index) == list(df.index)
    # Row 0 used X/Y directly
    assert gdf.geometry.iloc[0].x == pytest.approx(22.2666)
    # Row 1 was reprojected from KKJ and should land in a plausible
    # Finland lon/lat range, not raw KKJ metres
    assert 19 < gdf.geometry.iloc[1].x < 32
    assert 59 < gdf.geometry.iloc[1].y < 71


def test_build_point_geometry_auto_raises_only_when_both_pairs_missing():
    df = pd.DataFrame({
        "Phase": ["SA", "BA"],
        "Site id": [1, 2],
        "Main number": [10, 20],
        "Category": ["Pottery", "Stone tools"],
        "X": [22.2666, None],
        "Y": [60.4518, None],
        "i": [3232000.0, None],
        "p": [6706000.0, None],
    })
    with pytest.raises(MissingCoordinateError) as excinfo:
        build_point_geometry(df, coordinate_pair="auto")
    assert excinfo.value.bad_rows == [1]


def test_build_point_geometry_auto_raises_key_error_when_no_coordinate_columns_exist():
    df = pd.DataFrame({
        "Phase": ["SA", "BA"],
        "Site id": [1, 2],
        "Main number": [10, 20],
        "Category": ["Pottery", "Stone tools"],
    })
    with pytest.raises(KeyError):
        build_point_geometry(df, coordinate_pair="auto")


def test_build_point_geometry_on_missing_drop_excludes_incomplete_rows(capsys):
    df = pd.DataFrame({
        "Phase": ["SA", "BA", "IA"],
        "Site id": [1, 2, 3],
        "X": [22.2666, None, 21.0000],
        "Y": [60.4518, None, 60.5000],
        "i": [3232000.0, None, None],
        "p": [6706000.0, None, None],
    })
    gdf = build_point_geometry(df, coordinate_pair="auto", on_missing="drop")
    assert len(gdf) == 2
    assert list(gdf["Site id"]) == [1, 3]
    captured = capsys.readouterr()
    assert "Dropping 1 row(s)" in captured.out


def test_build_point_geometry_on_missing_raise_is_still_the_default():
    df = pd.DataFrame({
        "Phase": ["SA", "BA"],
        "Site id": [1, 2],
        "X": [22.2666, None],
        "Y": [60.4518, None],
        "i": [3232000.0, None],
        "p": [6706000.0, None],
    })
    with pytest.raises(MissingCoordinateError):
        build_point_geometry(df, coordinate_pair="auto")  # on_missing defaults to "raise"


def test_build_point_geometry_on_missing_invalid_value_raises_value_error():
    df = pd.DataFrame({"X": [1.0], "Y": [1.0]})
    with pytest.raises(ValueError):
        build_point_geometry(df, coordinate_pair="wgs84", on_missing="not_a_real_mode")


def test_build_point_geometry_drop_mode_row_order_preserved():
    df = pd.DataFrame({
        "Site id": [1, 2, 3, 4],
        "X": [22.0, None, 24.0, None],
        "Y": [60.0, None, 61.0, None],
    })
    gdf = build_point_geometry(df, coordinate_pair="wgs84", on_missing="drop")
    assert list(gdf["Site id"]) == [1, 3]


# --- working CRS configurability -------------------------------------------

def test_build_point_geometry_respects_custom_working_crs():
    df = pd.DataFrame({
        "Phase": ["SA"], "Site id": [1], "Main number": [10],
        "Category": ["Pottery"], "X": [22.2666], "Y": [60.4518],
    })
    with temporary_working_epsg(3067):  # ETRS-TM35FIN, Finland's grid
        gdf = build_point_geometry(df, coordinate_pair="wgs84")
        assert gdf.crs.to_epsg() == 3067
        # ETRS-TM35FIN coordinates for Finland are large metre values,
        # not small lon/lat degrees -- confirms an ACTUAL reprojection
        # happened, not just a relabeled CRS tag.
        assert gdf.geometry.iloc[0].x > 1000


def test_wgs84_mode_actually_reprojects_when_working_crs_differs():
    """
    Regression test for a historical bug: previously, "wgs84" mode
    passed the (then-frozen) WORKING_EPSG constant as the SOURCE CRS for
    X/Y, so the reprojection check `source_epsg != working_epsg` always
    compared WORKING_EPSG against itself -- always False, so
    reprojection silently never fired even when it should have. This
    test fails against the old buggy code and passes now that
    SOURCE_WGS84_EPSG is a fixed, separate constant from the working CRS.
    """
    df = pd.DataFrame({
        "Phase": ["SA"], "Site id": [1], "Main number": [10],
        "Category": ["Pottery"], "X": [22.2666], "Y": [60.4518],
    })
    with temporary_working_epsg(3067):
        gdf = build_point_geometry(df, coordinate_pair="wgs84")
        x, y = gdf.geometry.iloc[0].x, gdf.geometry.iloc[0].y
        # Raw WGS84 lon/lat would be ~22.27, ~60.45 -- if reprojection
        # had silently failed to fire, these values would still look
        # like small lon/lat degrees, not large ETRS-TM35FIN metres.
        assert x > 1000 and y > 1000