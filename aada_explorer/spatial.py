"""
aada_explorer.spatial
========================

Area-based (polygon mask) filtering -- the spatial analogue of
query.filter_by_category / temporal.filter_by_period.

CRS CONTRACT (important, matches project convention)
--------------------------------------------------------
filter_by_area() does NOT reproject anything. It requires:
  - gdf to already be in the working CRS (aada_explorer.geometry.
    WORKING_EPSG, i.e. EPSG:4326) -- guaranteed automatically for any
    GeoDataFrame that came out of aada_explorer's own pipeline
    (LocalCsvProvider.data, results_to_geodataframe(), etc.).
  - polygon to already be a shapely Polygon or MultiPolygon in that same
    CRS. Per project decision, the CALLER is responsible for supplying
    the polygon already in the correct CRS -- this function does not
    guess or silently transform. The QGIS-facing caller
    (qgis_plugin/dock_widget.py) enforces this by checking the source
    layer's CRS before ever constructing a shapely polygon from it, and
    refusing with a clear message if it doesn't match, rather than
    reprojecting on the user's behalf.

PREDICATE
----------
Only "intersects" (default) and "within" are supported.
  - "intersects": a point that lies exactly on the polygon boundary
    still matches. This is the safer default for a UI where the user
    draws/selects a boundary and would likely expect an edge case point
    right on that line to be included, not silently dropped.
  - "within": strict interior containment; a boundary-line point does
    NOT match.
"contains" is deliberately not offered -- for point data, GeoDataFrame.
geometry.contains(polygon) asks "does this POINT contain the polygon",
which is backwards from what a spatial filter caller means, and would be
a likely source of confusing silent bugs if exposed.

GEOMETRY VALIDITY
-------------------
User-drawn / digitized polygons (especially freehand) can self-intersect
and come back invalid per shapely's definition. filter_by_area attempts
one repair (polygon.buffer(0), a standard shapely idiom for fixing minor
self-intersections) before giving up and raising a clear ValueError --
consistent with the project's "fail loud with an actionable message"
philosophy (see geometry.MissingCoordinateError).
"""

from __future__ import annotations

from typing import Union

import geopandas as gpd
from shapely.geometry import Polygon, MultiPolygon

from .geometry import WORKING_EPSG

ALLOWED_PREDICATES = {"intersects", "within"}
DEFAULT_AREA_PREDICATE = "intersects"

PolygonLike = Union[Polygon, MultiPolygon]


def filter_by_area(
    gdf: gpd.GeoDataFrame,
    polygon: PolygonLike,
    predicate: str = DEFAULT_AREA_PREDICATE,
) -> gpd.GeoDataFrame:
    """
    Return rows of gdf whose point geometry satisfies `predicate` against
    `polygon` (default: intersects).

    Parameters
    ----------
    gdf : gpd.GeoDataFrame
        Must have a 'geometry' column and a CRS matching
        aada_explorer.geometry.WORKING_EPSG (EPSG:4326). Any GeoDataFrame
        produced by aada_explorer's own pipeline already satisfies this.
    polygon : shapely.geometry.Polygon or MultiPolygon
        Mask geometry, ALREADY in EPSG:4326 -- see module docstring's
        CRS CONTRACT. Invalid (e.g. self-intersecting) polygons are
        given one automatic repair attempt (buffer(0)) before raising.
    predicate : {"intersects", "within"}
        Spatial relationship to test. See module docstring.

    Returns
    -------
    gpd.GeoDataFrame
        Subset of gdf matching the predicate. Row order preserved.

    Raises
    ------
    KeyError
        If gdf has no 'geometry' column.
    ValueError
        If gdf's CRS is missing or doesn't match WORKING_EPSG; if
        `polygon` is invalid and cannot be repaired; if `predicate`
        isn't one of ALLOWED_PREDICATES.
    TypeError
        If `polygon` isn't a shapely Polygon or MultiPolygon.
    """
    if "geometry" not in gdf.columns:
        raise KeyError("filter_by_area() requires a GeoDataFrame with a 'geometry' column")

    if gdf.crs is None or gdf.crs.to_epsg() != WORKING_EPSG:
        raise ValueError(
            f"filter_by_area() requires gdf to be in EPSG:{WORKING_EPSG} "
            f"(the working CRS); got {gdf.crs}. Reproject gdf before "
            "calling this function -- see aada_explorer.geometry.WORKING_EPSG."
        )

    if not isinstance(polygon, (Polygon, MultiPolygon)):
        raise TypeError(
            f"filter_by_area() expects a shapely Polygon or MultiPolygon, "
            f"got {type(polygon).__name__}. The polygon must already be in "
            f"EPSG:{WORKING_EPSG} -- this function does not reproject it "
            "(per project convention: the caller supplies the polygon "
            "already in the correct CRS)."
        )

    if not polygon.is_valid:
        repaired = polygon.buffer(0)
        if not repaired.is_valid or repaired.is_empty:
            raise ValueError(
                "filter_by_area() received an invalid polygon that could "
                "not be automatically repaired (attempted polygon.buffer(0)). "
                "This can happen with self-intersecting freehand-drawn "
                "polygons -- try simplifying or redrawing the shape."
            )
        polygon = repaired

    if predicate not in ALLOWED_PREDICATES:
        raise ValueError(
            f"filter_by_area() got unknown predicate '{predicate}'; "
            f"expected one of {sorted(ALLOWED_PREDICATES)}"
        )

    mask = getattr(gdf.geometry, predicate)(polygon)
    return gdf.loc[mask].copy()