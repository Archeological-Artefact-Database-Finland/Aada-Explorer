"""
aada_explorer.export
======================

Query results -> geometry / QGIS layer helpers (Phase 3.1).

PYQGIS BOUNDARY (important)
-----------------------------
Every other module in aada_explorer/ deliberately has zero PyQGIS
imports, so the core query engine stays usable from a plain notebook, a
future GeoNode provider, or a possible standalone web front end.
export_layer() is the one function in this package that fundamentally
needs PyQGIS (QgsVectorLayer, QgsFeature, etc.), because its whole job is
to build one. To avoid making the entire aada_explorer package
uninstallable/unimportable outside a running QGIS process, the `qgis.core`
import is done LAZILY, inside export_layer() itself, not at module level.
results_to_geodataframe() has no such import and works anywhere.

This also happens to be what makes export_layer() unit-testable per the
Phase 3.1 checklist ("mock layer creation, since the QGIS API needs the
running application") -- tests patch sys.modules with a fake qgis.core
before calling export_layer(), and the lazy import picks up the fake.

DEFAULT ATTRIBUTE COLUMNS (documented decision)
--------------------------------------------------
Query results can span multiple Category values at once (e.g. a search
with no category filter applied), so there is no single "right" set of
category-specific extra fields to show for every row in one flat
attribute table -- category_fields.get_display_fields_for_category()
answers "what to show once ONE category is selected", which doesn't
generalise cleanly to a mixed-category result set.

DEFAULT_ATTRIBUTE_COLUMNS is therefore a fixed, conservative set (not
per-row/per-category), matching category_fields.BASE_FIELDS plus the
free-text dating criterion, deliberately excluding the long tail of
sparse/category-specific measurement and decoration fields. This avoids
"dumping all fields into the attribute table by default" per the
checklist. Callers who want the fuller category-specific field set for a
SINGLE-category result (e.g. after the UI's category selector narrows to
exactly one category) can pass `columns=` explicitly, e.g.:

    from aada_explorer.category_fields import get_display_fields_for_category
    cols = get_display_fields_for_category("Pottery")
    export_layer(gdf, "Pottery finds", columns=cols)

STYLING (documented decision)
--------------------------------
export_layer() does NOT set a custom QgsSymbol / QgsRenderer. QGIS
assigns its own default point symbology to a freshly created memory
layer, and that default is left as-is -- no category-to-color mapping,
no University of Turku palette applied at the data layer. Per project
decision, styling is left entirely to the user/instructor to apply
themselves (via QGIS's own symbology UI), rather than baked in here.
If University of Turku branding is wanted later, it belongs in the dock
widget / plugin UI chrome (Phase 4.5), not in this export function.
"""

from __future__ import annotations

from typing import List, Optional, Sequence, TYPE_CHECKING

import geopandas as gpd
import pandas as pd

from .geometry import build_point_geometry, WORKING_EPSG
from .category_fields import BASE_FIELDS
from .schema import DATING_CRITERION_FIELD

if TYPE_CHECKING:
    # Only for type hints / IDE support; never imported at runtime here.
    from qgis.core import QgsVectorLayer


# ---------------------------------------------------------------------------
# Default attribute table columns (see module docstring)
# ---------------------------------------------------------------------------

DEFAULT_ATTRIBUTE_COLUMNS: List[str] = BASE_FIELDS + [DATING_CRITERION_FIELD]


# ---------------------------------------------------------------------------
# 3.1 -- results_to_geodataframe
# ---------------------------------------------------------------------------

def results_to_geodataframe(
    results_df: pd.DataFrame,
    coordinate_pair: str = "auto",
    on_missing: str = "raise",
) -> gpd.GeoDataFrame:
    """
    Ensure query results are a geometry-bearing GeoDataFrame in the
    working CRS (EPSG:4326), building geometry if it isn't there yet.

    Handles two possible inputs:
    1. results_df already has a valid 'geometry' column (e.g. it came
       from LocalCsvProvider, which loads the runtime GeoPackage --
       already geometry-bearing). In this case, this function just
       verifies/normalises the CRS and returns a GeoDataFrame.
    2. results_df is a plain DataFrame with no geometry yet (e.g. query()
       was run directly against schema.load_master_data() output, before
       any geometry step). In this case, geometry.build_point_geometry()
       is called to construct it.

    Parameters
    ----------
    results_df : pd.DataFrame or gpd.GeoDataFrame
        Output of aada_explorer.query.query() (or any of its component
        filters), with or without geometry already attached.
    coordinate_pair : {"auto", "wgs84", "kkj"}
        Passed through to geometry.build_point_geometry() if geometry
        needs to be built. Ignored if results_df already has geometry.
    on_missing : {"raise", "drop"}
        Passed through to geometry.build_point_geometry() if geometry
        needs to be built. Ignored if results_df already has geometry.

    Returns
    -------
    gpd.GeoDataFrame
        Geometry-bearing GeoDataFrame, CRS EPSG:4326, same row order as
        results_df (module minus any dropped rows if on_missing="drop"
        was needed).

    Raises
    ------
    MissingCoordinateError, KeyError, ValueError
        Propagated from geometry.build_point_geometry() when geometry
        needs to be constructed -- see that function's docstring.
    """
    already_has_geometry = (
        isinstance(results_df, gpd.GeoDataFrame)
        and "geometry" in results_df.columns
        and results_df.geometry.notna().any()
    )

    if already_has_geometry:
        gdf = results_df
        if gdf.crs is None:
            gdf = gdf.set_crs(epsg=WORKING_EPSG)
        elif gdf.crs.to_epsg() != WORKING_EPSG:
            gdf = gdf.to_crs(epsg=WORKING_EPSG)
        return gdf

    return build_point_geometry(
        results_df, coordinate_pair=coordinate_pair, on_missing=on_missing
    )


# ---------------------------------------------------------------------------
# QVariant / dtype mapping helper (used only inside export_layer)
# ---------------------------------------------------------------------------

def _qgis_field_type_for_dtype(dtype) -> "int":
    """
    Map a pandas/numpy dtype to a PyQt QVariant type constant, used when
    declaring QgsFields for the memory layer. Imports QVariant lazily
    (same rationale as export_layer's qgis.core import).
    """
    from qgis.PyQt.QtCore import QVariant  # lazy import, PyQGIS-only

    if pd.api.types.is_bool_dtype(dtype):
        return QVariant.Bool
    if pd.api.types.is_integer_dtype(dtype):
        return QVariant.LongLong
    if pd.api.types.is_float_dtype(dtype):
        return QVariant.Double
    if pd.api.types.is_datetime64_any_dtype(dtype):
        return QVariant.DateTime
    # Fallback: strings and anything else (pandas "string" dtype, object, etc.)
    return QVariant.String


# ---------------------------------------------------------------------------
# 3.1 -- export_layer
# ---------------------------------------------------------------------------

def export_layer(
    gdf: gpd.GeoDataFrame,
    layer_name: str,
    columns: Optional[Sequence[str]] = None,
) -> "QgsVectorLayer":
    """
    Build an in-memory QGIS point vector layer (memory:// provider) from
    a geometry-bearing GeoDataFrame.

    Parameters
    ----------
    gdf : gpd.GeoDataFrame
        Geometry-bearing GeoDataFrame, e.g. the output of
        results_to_geodataframe(). Must have a 'geometry' column of
        Point geometries and a defined CRS.
    layer_name : str
        Name assigned to the resulting QGIS layer (shown in the Layers
        panel).
    columns : sequence of str, optional
        Which non-geometry columns to include as attribute fields.
        Defaults to DEFAULT_ATTRIBUTE_COLUMNS (a fixed, conservative set
        -- see module docstring) intersected with gdf's actual columns,
        so a smaller/simplified extract of the data doesn't error out
        just because some optional field is absent. Pass an explicit
        list (e.g. from category_fields.get_display_fields_for_category())
        to include category-specific fields for a single-category result.

    Returns
    -------
    QgsVectorLayer
        An in-memory ("memory://") point layer, CRS EPSG:4326, with
        QGIS's own DEFAULT symbology (no custom renderer applied here --
        see module docstring's STYLING section). The layer is NOT added
        to the QGIS project/canvas by this function; the caller (e.g. the
        dock widget) is responsible for calling
        QgsProject.instance().addMapLayer(layer) if/when it should appear.

    Raises
    ------
    ValueError
        If gdf has no geometry column, or an empty/undefined CRS.
    RuntimeError
        If qgis.core cannot be imported (i.e. this isn't running inside
        a QGIS Python environment). This is the expected failure mode
        when calling this function from a plain notebook/script -- use
        results_to_geodataframe() alone there instead.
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

    # STYLING: deliberately no custom renderer is set here -- QGIS's own
    # default point symbology applies. See module docstring.

    return layer

# ---------------------------------------------------------------------------
# Layer naming helper (used by qgis_plugin's fetch-to-map-layer button,
# but pure Python / no PyQGIS -- reusable by any future frontend that
# wants a readable label for a given filter combination, e.g. a GeoNode
# dataset title or a web UI result-tab name)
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
    arguments aada_explorer.query.query() accepts, so a fetched result
    layer's name in the QGIS Layers panel (or any future frontend's
    result-tab label) reflects what was actually searched for, rather
    than a generic "AADA Explorer results" name shared by every fetch.

    Parameters
    ----------
    text : str, optional
        Search text, as passed to query()'s `text` argument. Truncated
        to MAX_TEXT_COMPONENT_LENGTH characters (with a trailing "…") if
        longer, and has internal whitespace/newlines collapsed.
    categories : str or sequence of str, optional
        As passed to query()'s `categories` argument. Up to
        MAX_CATEGORY_COMPONENTS_LISTED are listed by name (comma-
        separated); beyond that, collapses to "<N> categories".
    periods : str or sequence of str, optional
        As passed to query()'s `periods` argument. Same collapsing rule
        as categories, using MAX_PERIOD_COMPONENTS_LISTED.
    area : shapely.geometry.Polygon or MultiPolygon, optional
        As passed to query()'s `area` argument. Cannot be meaningfully
        stringified (it's a shape, not a label) -- contributes the
        literal word "area" to the name if not None, just to flag that
        a spatial filter was active.
    prefix : str
        Prepended to the name, followed by ": ". Defaults to "AADA".

    Returns
    -------
    str
        e.g. "AADA: kirves · Pottery · Viking period" or
        "AADA: All results" if every argument is None.
    """
    components = []

    if text is not None and text.strip():
        cleaned_text = " ".join(text.split())  # collapse whitespace/newlines
        components.append(_truncate(cleaned_text, MAX_TEXT_COMPONENT_LENGTH))

    if categories is not None:
        category_list = [categories] if isinstance(categories, str) else list(categories)
        category_list = [c for c in category_list if c]  # drop empty/None entries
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