"""
aada_explorer
===============

Core, PyQGIS-free library for searching, category-filtering, and
temporally filtering the AADA (Archaeological Artefact Database of
Finland) dataset.

This package is deliberately kept free of any PyQGIS import (except
inside aada_explorer.export.export_layer, which lazily imports qgis.core
only when actually called) so that it stays usable from:
  - a plain Jupyter notebook or script,
  - the QGIS dock widget (qgis_plugin/), imported like any other package,
  - a future GeoNode-backed provider,
  - a possible future web front end modeled on the University of Tartu's
    archaeology platform (https://arh.ut.ee/en).

Having a real __init__.py (this file) is what makes `aada_explorer` an
actual Python package rather than an implicit PEP 420 namespace package
-- the namespace-package form imports without error but has no __file__
and does not reliably expose submodules, which is what caused the
`aada_explorer.__file__ == None` symptom seen when this file was missing.

PUBLIC API
-----------
The most commonly needed functions/classes are re-exported here for
convenience, e.g.:

    from aada_explorer import load_master_data, query, LocalCsvProvider

Submodules remain fully importable individually as well, e.g.:

    from aada_explorer.temporal import get_period_density
"""

from __future__ import annotations

# ---------------------------------------------------------------------------
# runtime_cache.py -- hash-cached runtime GeoPackage builder
# ---------------------------------------------------------------------------
from .runtime_cache import get_or_build_runtime_geopackage

__version__ = "0.1.0"

# ---------------------------------------------------------------------------
# schema.py -- canonical schema, loading, validation
# ---------------------------------------------------------------------------
from .schema import (
    ALL_COLUMNS,
    REQUIRED_COLUMNS,
    OPTIONAL_COLUMNS,
    NUMERIC_COLUMNS,
    BOOLEAN_COLUMNS,
    STRING_COLUMNS,
    FIELD_GROUPS,
    COORDINATE_PAIRS,
    COORDINATE_EPSG,
    DATING_PERIOD_FIELDS,
    DATING_CRITERION_FIELD,
    SchemaValidationError,
    validate_schema,
    load_master_data,
    diff_columns_against_csv,
)
# ---------------------------------------------------------------------------
# crs_config.py -- the working CRS as a genuinely live, changeable global
# ---------------------------------------------------------------------------
from .crs_config import (
    DEFAULT_WORKING_EPSG,
    get_working_epsg,
    set_working_epsg,
    reset_working_epsg,
    temporary_working_epsg,
)

# ---------------------------------------------------------------------------
# geometry.py -- point geometry construction, runtime GeoPackage I/O
# ---------------------------------------------------------------------------
from .geometry import (
    SOURCE_WGS84_EPSG,
    SOURCE_KKJ_EPSG,
    MissingCoordinateError,
    build_point_geometry,
    save_runtime_geopackage,
    load_runtime_geopackage,
)

# ---------------------------------------------------------------------------
# query.py -- search, category filter, combined query
# ---------------------------------------------------------------------------
from .query import (
    DEFAULT_SEARCH_FIELDS,
    FINNISH_TYPE_FIELDS,
    SEARCHABLE_FIELD_OPTIONS,
    search_text,
    filter_by_category,
    query,
)

# ---------------------------------------------------------------------------
# temporal.py -- period filtering and timeline density
# ---------------------------------------------------------------------------
from .temporal import (
    PERIOD_ORDER,
    ERA_ORDER,
    PHASE_LABELS,
    ERA_PERIODS,
    filter_by_period,
    get_period_density,
    get_periods_for_era,
    get_era_for_period,
)

# ---------------------------------------------------------------------------
# category_fields.py -- category -> extra display field mapping
# ---------------------------------------------------------------------------
from .category_fields import (
    BASE_FIELDS,
    DEFAULT_EXTRA_FIELDS,
    CATEGORY_FIELD_MAP,
    get_extra_fields_for_category,
    get_display_fields_for_category,
)

# ---------------------------------------------------------------------------
# data_provider.py -- DataProvider interface + LocalCsvProvider
# ---------------------------------------------------------------------------
from .data_provider import (
    DataProvider,
    LocalCsvProvider,
)

# ---------------------------------------------------------------------------
# export.py -- results -> geometry / QGIS layer helpers
# ---------------------------------------------------------------------------
from .export import (
    DEFAULT_ATTRIBUTE_COLUMNS,
    results_to_geodataframe,
    export_layer,
    build_result_layer_name,
)

# ---------------------------------------------------------------------------
# spatial.py -- area (polygon mask) filtering
# ---------------------------------------------------------------------------
from .spatial import (
    ALLOWED_PREDICATES,
    DEFAULT_AREA_PREDICATE,
    filter_by_area,
)

# ---------------------------------------------------------------------------
# photos.py -- AADA photo_id -> GeoNode-hosted photo URL resolution
# ---------------------------------------------------------------------------
from .photos import (
    DEFAULT_GEONODE_BASE_URL,
    get_geonode_base_url,
    set_geonode_base_url,
    reset_geonode_base_url,
    build_download_url,
    load_photo_manifest,
    get_photos_for_artefact,
    PhotoReference,
)

__all__ = [
    "__version__",
    # schema
    "ALL_COLUMNS", "REQUIRED_COLUMNS", "OPTIONAL_COLUMNS",
    "NUMERIC_COLUMNS", "BOOLEAN_COLUMNS", "STRING_COLUMNS", "FIELD_GROUPS",
    "COORDINATE_PAIRS", "COORDINATE_EPSG",
    "DATING_PERIOD_FIELDS", "DATING_CRITERION_FIELD",
    "SchemaValidationError", "validate_schema", "load_master_data",
    "diff_columns_against_csv",
    # geometry
    # crs_config
    "DEFAULT_WORKING_EPSG", "get_working_epsg", "set_working_epsg",
    "reset_working_epsg", "temporary_working_epsg",
    # geometry
    "SOURCE_WGS84_EPSG", "SOURCE_KKJ_EPSG", "MissingCoordinateError",
    "build_point_geometry", "save_runtime_geopackage", "load_runtime_geopackage",
    # query
    "DEFAULT_SEARCH_FIELDS", "FINNISH_TYPE_FIELDS",
    "search_text", "filter_by_category", "query",
    # temporal
    "PERIOD_ORDER", "PHASE_LABELS", "ERA_PERIODS", "ERA_ORDER",
    "filter_by_period", "get_period_density",
    "get_periods_for_era", "get_era_for_period",
    # category_fields
    "BASE_FIELDS", "DEFAULT_EXTRA_FIELDS", "CATEGORY_FIELD_MAP",
    "get_extra_fields_for_category", "get_display_fields_for_category",
    # data_provider
    "DataProvider", "LocalCsvProvider",
    # export
    "DEFAULT_ATTRIBUTE_COLUMNS", "results_to_geodataframe", "export_layer",
    "build_result_layer_name",
    # runtime geopackege
    "get_or_build_runtime_geopackage"
    # spatial
    "ALLOWED_PREDICATES", "DEFAULT_AREA_PREDICATE", "filter_by_area",
    # photos
    "DEFAULT_GEONODE_BASE_URL", "get_geonode_base_url", "set_geonode_base_url",
    "reset_geonode_base_url", "build_download_url", "load_photo_manifest",
    "get_photos_for_artefact", "PhotoReference"

    "DEFAULT_SEARCH_FIELDS", "FINNISH_TYPE_FIELDS", "SEARCHABLE_FIELD_OPTIONS",
    "search_text", "filter_by_category", "query",
]