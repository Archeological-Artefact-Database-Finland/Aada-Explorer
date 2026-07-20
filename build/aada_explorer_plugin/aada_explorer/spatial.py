"""
aada_explorer.spatial
========================

Area-based (polygon mask) filtering -- the spatial analogue of
query.filter_by_category / temporal.filter_by_period.

CRS CONTRACT
--------------
filter_by_area() does NOT reproject anything. It requires:
  - gdf to already be in the CURRENT working CRS
    (aada_explorer.crs_config.get_working_epsg(), read LIVE on every
    call -- not a frozen import -- so this stays correct if the working
    CRS is changed between calls).
  - polygon to already be a shapely Polygon or MultiPolygon in that same
    CRS. Per project decision, the CALLER is responsible for supplying
    the polygon already in the correct CRS.

PREDICATE
----------
Only "intersects" (default) and "within" are supported. See prior
docstring history for rationale -- unchanged by the CRS refactor.

GEOMETRY VALIDITY
-------------------
Invalid polygons get one repair attempt (buffer(0)) before raising.
"""

from __future__ import annotations

from typing import Union

import geopandas as gpd
from shapely.geometry import Polygon, MultiPolygon

from .crs_config import get_working_epsg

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

    Raises
    ------
    KeyError
        If gdf has no 'geometry' column.
    ValueError
        If gdf's CRS is missing or doesn't match the CURRENT working CRS;
        if `polygon` is invalid and cannot be repaired; if `predicate`
        isn't one of ALLOWED_PREDICATES.
    TypeError
        If `polygon` isn't a shapely Polygon or MultiPolygon.
    """
    if "geometry" not in gdf.columns:
        raise KeyError("filter_by_area() requires a GeoDataFrame with a 'geometry' column")

    working_epsg = get_working_epsg()

    if gdf.crs is None or gdf.crs.to_epsg() != working_epsg:
        raise ValueError(
            f"filter_by_area() requires gdf to be in EPSG:{working_epsg} "
            f"(the current working CRS -- see aada_explorer.crs_config); "
            f"got {gdf.crs}. Reproject gdf before calling this function."
        )

    if not isinstance(polygon, (Polygon, MultiPolygon)):
        raise TypeError(
            f"filter_by_area() expects a shapely Polygon or MultiPolygon, "
            f"got {type(polygon).__name__}. The polygon must already be in "
            f"EPSG:{working_epsg} -- this function does not reproject it."
        )

    if not polygon.is_valid:
        repaired = polygon.buffer(0)
        if not repaired.is_valid or repaired.is_empty:
            raise ValueError(
                "filter_by_area() received an invalid polygon that could "
                "not be automatically repaired (attempted polygon.buffer(0))."
            )
        polygon = repaired

    if predicate not in ALLOWED_PREDICATES:
        raise ValueError(
            f"filter_by_area() got unknown predicate '{predicate}'; "
            f"expected one of {sorted(ALLOWED_PREDICATES)}"
        )

    mask = getattr(gdf.geometry, predicate)(polygon)
    return gdf.loc[mask].copy()