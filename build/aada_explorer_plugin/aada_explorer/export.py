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

QGIS 3.38+ / QGIS 4 FIELD TYPES
-----------------------------------
QgsField(name, QVariant.X) is deprecated from QGIS 3.38 (it emits a
DeprecationWarning on every call) and is removed together with
QVariant.Type in the Qt6-based QGIS 4. The replacement is
QgsField(name, QMetaType.Type.X). QMetaType.Type only exists from
QGIS 3.38, so _qgis_field_type_for_dtype() picks between the two by
Qgis.versionInt(): QMetaType on 3.38 and newer, QVariant on anything
older. Drop the QVariant branch (and QVARIANT_FALLBACK below) once
older 3.x releases no longer need supporting.
"""

from __future__ import annotations

from typing import List, Optional, Sequence, TYPE_CHECKING

import geopandas as gpd
import pandas as pd

from .geometry import build_point_geometry
from .crs_config import get_working_epsg
from .category_fields import BASE_FIELDS
from .schema import DATING_CRITERION_FIELD
from .temporal import get_era_for_period, ERA_ORDER

if TYPE_CHECKING:
    from qgis.core import QgsVectorLayer


DEFAULT_ATTRIBUTE_COLUMNS: List[str] = BASE_FIELDS + [DATING_CRITERION_FIELD]

# First QGIS release (3.38.0) with QgsField(name, QMetaType.Type) and
# the QMetaType.Type enum exposed to Python -- see module docstring.
QMETATYPE_FIELD_API_MIN_VERSION = 33800


# ---------------------------------------------------------------------------
# Layer naming helper (pure Python, no PyQGIS)
# ---------------------------------------------------------------------------

LAYER_NAME_PREFIX = "AADA"
MAX_TEXT_COMPONENT_LENGTH = 40
MAX_CATEGORY_COMPONENTS_LISTED = 3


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

    PERIOD NAMING (era-grouped)
    -------------------------------
    - Exactly one period selected -> shown by its own name (e.g.
      "Viking period"), unchanged from before.
    - More than one period selected -> grouped by broad era
      (aada_explorer.temporal.get_era_for_period / ERA_ORDER) rather
      than listed individually or collapsed to a bare count. If every
      selected period falls within a single era, that era's name alone
      is used (e.g. "Stone Age") regardless of how many fine-grained
      periods within it are selected. If selections span two or three
      eras, all involved era names are included, in chronological
      (ERA_ORDER) order regardless of selection/input order (e.g.
      "Stone Age, Iron Age").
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
            if len(period_list) == 1:
                components.append(period_list[0])
            else:
                eras_involved = []
                for period in period_list:
                    try:
                        era = get_era_for_period(period)
                    except KeyError:
                        era = None
                    if era is not None and era not in eras_involved:
                        eras_involved.append(era)
                if eras_involved:
                    ordered_eras = [e for e in ERA_ORDER if e in eras_involved]
                    components.append(", ".join(ordered_eras))
                else:
                    # Fallback for the (normally unreachable) case where
                    # none of the given period names resolve to a known
                    # era -- always produce SOMETHING rather than
                    # silently dropping the period component.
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
    """
    Map a pandas dtype to the QGIS field type constant QgsField expects
    on THIS QGIS version -- QMetaType.Type on 3.38+ (and QGIS 4), the
    older QVariant.Type below that. See module docstring.
    """
    from qgis.core import Qgis

    if Qgis.versionInt() >= QMETATYPE_FIELD_API_MIN_VERSION:
        from qgis.PyQt.QtCore import QMetaType
        bool_type = QMetaType.Type.Bool
        integer_type = QMetaType.Type.LongLong
        float_type = QMetaType.Type.Double
        datetime_type = QMetaType.Type.QDateTime
        string_type = QMetaType.Type.QString
    else:  # QVARIANT_FALLBACK: QGIS < 3.38
        from qgis.PyQt.QtCore import QVariant
        bool_type = QVariant.Bool
        integer_type = QVariant.LongLong
        float_type = QVariant.Double
        datetime_type = QVariant.DateTime
        string_type = QVariant.String

    if pd.api.types.is_bool_dtype(dtype):
        return bool_type
    if pd.api.types.is_integer_dtype(dtype):
        return integer_type
    if pd.api.types.is_float_dtype(dtype):
        return float_type
    if pd.api.types.is_datetime64_any_dtype(dtype):
        return datetime_type
    return string_type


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
            QgsVectorLayer, QgsFeature, QgsGeometry, QgsField,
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

    # A plain list of QgsField (what QgsVectorDataProvider.addAttributes()
    # is declared to take) rather than a QgsFields container: the
    # container happens to be accepted on QGIS 3.x, but QGIS 4's
    # stricter type checking is not guaranteed to allow it.
    field_list = [
        QgsField(col, _qgis_field_type_for_dtype(gdf[col].dtype))
        for col in attribute_columns
    ]
    provider.addAttributes(field_list)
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