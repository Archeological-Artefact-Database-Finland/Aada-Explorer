"""
tests/test_spatial.py
========================
Unit tests for aada_explorer.spatial.filter_by_area.

Run with: pytest tests/test_spatial.py -v
"""

import geopandas as gpd
import pandas as pd
import pytest
from shapely.geometry import Point, Polygon, MultiPolygon, LineString

from aada_explorer.spatial import filter_by_area, ALLOWED_PREDICATES
from aada_explorer.crs_config import get_working_epsg, temporary_working_epsg


def _sample_gdf():
    df = pd.DataFrame({
        "Site id": [1, 2, 3, 4],
        "Category": ["Pottery", "Stone tools", "Bronze objects", "Beads"],
    })
    # Points: (1,1) and (5,5) are STRICTLY INTERIOR to the 0..10 box
    # used by _sample_polygon() below; (15,15) is clearly outside;
    # (10,5) sits exactly ON the boundary edge. NOTE: (0,0) was
    # originally used for Site id 1, but (0,0) is a CORNER VERTEX of
    # the polygon -- i.e. also on the boundary, not interior -- which
    # was a bug in this fixture (not in filter_by_area itself): "within"
    # correctly excluded it, same as the (10,5) edge point, but the
    # test's own assumption that (0,0) was "inside" was wrong from the
    # start. Moved to (1,1), a genuinely interior point.
    geometry = [Point(1, 1), Point(5, 5), Point(15, 15), Point(10, 5)]
    return gpd.GeoDataFrame(df, geometry=geometry, crs=f"EPSG:{get_working_epsg()}")


def _sample_polygon():
    # A 10x10 box from (0,0) to (10,10)
    return Polygon([(0, 0), (10, 0), (10, 10), (0, 10)])


# --- basic filtering ---------------------------------------------------------

def test_filter_by_area_intersects_default():
    result = filter_by_area(_sample_gdf(), _sample_polygon())
    # (0,0), (5,5) inside; (10,5) on boundary -- intersects includes it;
    # (15,15) clearly outside
    assert set(result["Site id"]) == {1, 2, 4}


def test_filter_by_area_within_excludes_boundary_point():
    result = filter_by_area(_sample_gdf(), _sample_polygon(), predicate="within")
    # (10,5) sits exactly on the boundary -- "within" is strict interior,
    # so it should NOT match, unlike "intersects"
    assert set(result["Site id"]) == {1, 2}


def test_filter_by_area_no_matches():
    tiny_polygon = Polygon([(100, 100), (101, 100), (101, 101), (100, 101)])
    result = filter_by_area(_sample_gdf(), tiny_polygon)
    assert len(result) == 0


def test_filter_by_area_all_match():
    huge_polygon = Polygon([(-100, -100), (100, -100), (100, 100), (-100, 100)])
    result = filter_by_area(_sample_gdf(), huge_polygon)
    assert len(result) == len(_sample_gdf())


def test_filter_by_area_multipolygon():
    box_a = Polygon([(0, 0), (2, 0), (2, 2), (0, 2)])       # covers (0,0)
    box_b = Polygon([(4, 4), (6, 4), (6, 6), (4, 6)])       # covers (5,5)
    multi = MultiPolygon([box_a, box_b])
    result = filter_by_area(_sample_gdf(), multi)
    assert set(result["Site id"]) == {1, 2}


def test_filter_by_area_row_order_preserved():
    result = filter_by_area(_sample_gdf(), _sample_polygon())
    assert list(result["Site id"]) == [1, 2, 4]  # original order, not sorted


# --- CRS contract --------------------------------------------------------------

def test_filter_by_area_raises_on_missing_crs():
    gdf = _sample_gdf()
    gdf = gdf.set_crs(None, allow_override=True)
    with pytest.raises(ValueError):
        filter_by_area(gdf, _sample_polygon())


def test_filter_by_area_raises_on_wrong_crs():
    gdf = _sample_gdf().to_crs(epsg=3857)
    with pytest.raises(ValueError):
        filter_by_area(gdf, _sample_polygon())


def test_filter_by_area_validates_against_current_not_default_crs():
    """The CRS check inside filter_by_area() must read the LIVE working
    CRS, not a value frozen at import time -- otherwise the whole
    global-CRS feature wouldn't do what was asked."""
    with temporary_working_epsg(3067):
        gdf_in_new_working_crs = gpd.GeoDataFrame(
            {"Site id": [1]}, geometry=[Point(500000, 6700000)], crs="EPSG:3067"
        )
        box = Polygon([(0, 6000000), (1000000, 6000000), (1000000, 7000000), (0, 7000000)])
        result = filter_by_area(gdf_in_new_working_crs, box)  # should NOT raise
        assert len(result) == 1

        # The SAME shape of data, still tagged EPSG:4326 (the old
        # default), should now be REJECTED, since the working CRS moved.
        gdf_in_old_default_crs = _sample_gdf().set_crs("EPSG:4326", allow_override=True)
        with pytest.raises(ValueError):
            filter_by_area(gdf_in_old_default_crs, box)


# --- geometry column presence -------------------------------------------------

def test_filter_by_area_raises_key_error_without_geometry_column():
    plain_df = pd.DataFrame({"Site id": [1, 2]})
    with pytest.raises(KeyError):
        filter_by_area(plain_df, _sample_polygon())


# --- polygon type validation ----------------------------------------------------

def test_filter_by_area_raises_type_error_for_non_polygon_geometry():
    line = LineString([(0, 0), (1, 1)])
    with pytest.raises(TypeError):
        filter_by_area(_sample_gdf(), line)


def test_filter_by_area_raises_type_error_for_plain_tuple():
    with pytest.raises(TypeError):
        filter_by_area(_sample_gdf(), (0, 0, 10, 10))


# --- invalid polygon repair / failure -------------------------------------------

def test_filter_by_area_repairs_self_intersecting_bowtie_polygon():
    # Classic "bowtie" self-intersecting polygon -- invalid per shapely,
    # but buffer(0) can usually repair it into two valid triangles.
    bowtie = Polygon([(0, 0), (10, 10), (10, 0), (0, 10), (0, 0)])
    assert not bowtie.is_valid  # sanity check on the fixture itself

    # Should not raise -- filter_by_area should auto-repair and proceed
    result = filter_by_area(_sample_gdf(), bowtie)
    assert isinstance(result, gpd.GeoDataFrame)


# --- predicate validation --------------------------------------------------------

def test_filter_by_area_raises_on_unknown_predicate():
    with pytest.raises(ValueError):
        filter_by_area(_sample_gdf(), _sample_polygon(), predicate="contains")


def test_allowed_predicates_are_exactly_intersects_and_within():
    assert ALLOWED_PREDICATES == {"intersects", "within"}