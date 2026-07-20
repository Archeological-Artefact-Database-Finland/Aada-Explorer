"""
aada_explorer.export
======================

Query results -> geometry / QGIS layer helpers, plus a pure-Python
result-layer naming helper (no PyQGIS dependency).

PYQGIS BOUNDARY
-----------------
export_layer() is the one function here that needs PyQGIS; its
`qgis.core` import is lazy (inside the function), so the rest of this
module -- and this package generally -- stays importable with no QGIS
installed at all.

CRS
----
results_to_geodataframe() reprojects to the CURRENT working CRS
(aada_explorer.crs_config.get_working_epsg(), read live).
"""

from __future__ import annotations

from typing import List, Optional, Sequence, TYPE_CHECKING

import geopandas as gpd
import pandas as pd

from .geometry import build_point_geometry
from .crs_config import get_working_epsg
from .category_fields import BASE_FIELDS
from .schema import DATING_CRITERION_FIELD

if TYPE_CHECKING:
    from qgis.core import QgsVectorLayer


DEFAULT_ATTRIBUTE_COLUMNS: List[str] = BASE_FIELDS + [DATING_CRITERION_FIELD]


# ---------------------------------------------------------------------------
# Layer naming helper (pure Python, no PyQGIS)
# ---------------------------------------------------------------------------

LAYER_NAME_PREFIX = "AADA"
MAX_TEXT_COMPONENT_LENGTH = 40
MAX_CATEGORY_COMPONENTS_LISTED = 3
MAX_PERIOD_COMPONENTS_LISTED = 3


def _truncate(value: str, max_length: int) -> str:
    value = value.strip()
    if len(value) <= max_length:
        return value
    return value[: max_length - 1].rstrip() + "…"


def build_result_layer_name(
    text: Optional[str] = None,
    categories=None,
    periods=None,
    area=None,
    prefix: str = LAYER_NAME_PREFIX,
) -> str:
    """
    Build a short, human-readable layer name from the same filter
    arguments aada_explorer.query.query() accepts.
    """
    components = []

    if text is not None and text.strip():
        cleaned_text = " ".join(text.split())
        components.append(_truncate(cleaned_text, MAX_TEXT_COMPONENT_LENGTH))

    if categories is not None:
        category_list = [categories] if isinstance(categories, str) else list(categories)
        category_list = [c for c in category_list if c]
        if category_list:
            if len(category_list) <= MAX_CATEGORY_COMPONENTS_LISTED:
                components.append(", ".join(category_list))
            else:
                components.append(f"{len(category_list)} categories")

    if periods is not None:
        period_list = [periods] if isinstance(periods, str) else list(periods)
        period_list = [p for p in period_list if p]
        if period_list:
            if len(period_list) <= MAX_PERIOD_COMPONENTS_LISTED:
                components.append(", ".join(period_list))
            else:
                components.append(f"{len(period_list)} periods")

    if area is not None:
        components.append("area")

    if not components:
        return f"{prefix}: All results"

    return f"{prefix}: " + " · ".join(components)


# ---------------------------------------------------------------------------
# results_to_geodataframe
# ---------------------------------------------------------------------------

def results_to_geodataframe(
    results_df: pd.DataFrame,
    coordinate_pair: str = "auto",
    on_missing: str = "raise",
) -> gpd.GeoDataFrame:
    """
    Ensure query results are a geometry-bearing GeoDataFrame in the
    CURRENT working CRS, building geometry if it isn't there yet.
    """
    already_has_geometry = (
        isinstance(results_df, gpd.GeoDataFrame)
        and "geometry" in results_df.columns
        and results_df.geometry.notna().any()
    )

    if already_has_geometry:
        gdf = results_df
        working_epsg = get_working_epsg()
        if gdf.crs is None:
            gdf = gdf.set_crs(epsg=working_epsg)
        elif gdf.crs.to_epsg() != working_epsg:
            gdf = gdf.to_crs(epsg=working_epsg)
        return gdf

    return build_point_geometry(
        results_df, coordinate_pair=coordinate_pair, on_missing=on_missing
    )


# ---------------------------------------------------------------------------
# export_layer (PyQGIS -- lazy import)
# ---------------------------------------------------------------------------

def _qgis_field_type_for_dtype(dtype) -> "int":
    from qgis.PyQt.QtCore import QVariant

    if pd.api.types.is_bool_dtype(dtype):
        return QVariant.Bool
    if pd.api.types.is_integer_dtype(dtype):
        return QVariant.LongLong
    if pd.api.types.is_float_dtype(dtype):
        return QVariant.Double
    if pd.api.types.is_datetime64_any_dtype(dtype):
        return QVariant.DateTime
    return QVariant.String


def export_layer(
    gdf: gpd.GeoDataFrame,
    layer_name: str,
    columns: Optional[Sequence[str]] = None,
) -> "QgsVectorLayer":
    """
    Build an in-memory QGIS point vector layer (memory:// provider) from
    a geometry-bearing GeoDataFrame, using WHATEVER CRS gdf already has
    (not necessarily forced to the current working CRS -- callers
    normally pass a GeoDataFrame that already went through
    results_to_geodataframe(), which handles that).
    """
    if "geometry" not in gdf.columns:
        raise ValueError("export_layer() requires a GeoDataFrame with a 'geometry' column")
    if gdf.crs is None:
        raise ValueError("export_layer() requires gdf to have a defined CRS")

    try:
        from qgis.core import (
            QgsVectorLayer, QgsFeature, QgsGeometry, QgsField, QgsFields,
        )
    except ImportError as exc:
        raise RuntimeError(
            "export_layer() requires PyQGIS (qgis.core), which is only "
            "available inside a running QGIS Python environment. Use "
            "results_to_geodataframe() alone in a plain notebook/script."
        ) from exc

    attribute_columns = list(columns) if columns is not None else [
        c for c in DEFAULT_ATTRIBUTE_COLUMNS if c in gdf.columns
    ]
    missing = [c for c in attribute_columns if c not in gdf.columns]
    if missing:
        raise KeyError(f"export_layer(): requested column(s) not present in gdf: {missing}")

    epsg = gdf.crs.to_epsg()
    layer = QgsVectorLayer(f"Point?crs=epsg:{epsg}", layer_name, "memory")
    provider = layer.dataProvider()

    fields = QgsFields()
    for col in attribute_columns:
        fields.append(QgsField(col, _qgis_field_type_for_dtype(gdf[col].dtype)))
    provider.addAttributes(fields)
    layer.updateFields()

    features = []
    for _, row in gdf.iterrows():
        feature = QgsFeature(layer.fields())
        feature.setGeometry(QgsGeometry.fromWkt(row.geometry.wkt))
        attribute_values = []
        for col in attribute_columns:
            value = row[col]
            attribute_values.append(None if pd.isna(value) else value)
        feature.setAttributes(attribute_values)
        features.append(feature)

    provider.addFeatures(features)
    layer.updateExtents()

    return layer