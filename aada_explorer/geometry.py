"""
aada_explorer.geometry
=======================

Point geometry construction for the AADA canonical schema.

CRS ARCHITECTURE
------------------
Two conceptually DIFFERENT things live here, deliberately kept separate:

1. SOURCE_WGS84_EPSG / SOURCE_KKJ_EPSG (below): FIXED facts about what
   the raw X/Y and p/i columns actually contain, per the AADA schema.
   These must never change -- X/Y are WGS84 lon/lat and p/i are KKJ
   (EPSG:2393) regardless of anything else, because that's what the
   source data literally is.
2. The WORKING CRS: the CONFIGURABLE target every output GeoDataFrame
   gets reprojected to, defined in aada_explorer.crs_config and read via
   get_working_epsg() -- never imported as a frozen constant, always
   called live, so aada_explorer.crs_config.set_working_epsg() actually
   takes effect everywhere immediately. See that module's docstring for
   why a plain module constant was a bug, not just a style choice: it
   previously caused "wgs84" mode to silently skip reprojection whenever
   the working CRS differed from the (also frozen) 4326 default.

Per-row fallback: some rows only carry one of the two coordinate pairs.
build_point_geometry (in its default "auto" mode) uses X/Y where a row
has both, and falls back to p/i where a row is missing X or Y but has a
complete p/i pair. Both are reprojected to the CURRENT working CRS.

MISSING COORDINATES: on_missing PARAMETER
-------------------------------------------
Every AADA row is EXPECTED to carry at least one complete coordinate
pair. In practice, real extracts of master_data.csv contain rows with
neither pair fully populated.
  - on_missing="raise" (default): raise MissingCoordinateError.
  - on_missing="drop": print a summary of dropped rows and proceed with
    the remaining rows only.

ERROR SEMANTICS
------------------
- A required coordinate COLUMN not existing in the DataFrame at all is a
  shape/programmer error -> KeyError, regardless of on_missing.
- A required coordinate column existing but having a null value for some
  row(s) is a data-completeness error -> MissingCoordinateError if
  on_missing="raise", or a drop (with a printed summary) if
  on_missing="drop".
"""

from __future__ import annotations

from pathlib import Path
from typing import List, Union

import geopandas as gpd
import pandas as pd
from shapely.geometry import Point

from .schema import COORDINATE_EPSG
from .crs_config import get_working_epsg

# --- SOURCE CRS constants: fixed facts about the AADA schema's raw
# coordinate columns. NEVER change these to "switch CRS" -- that's what
# aada_explorer.crs_config.set_working_epsg() is for. These describe
# what the data IS, not what you want it reprojected TO.
SOURCE_WGS84_EPSG = COORDINATE_EPSG["wgs84"]  # 4326 -- X, Y columns
SOURCE_KKJ_EPSG = COORDINATE_EPSG["kkj"]      # 2393 -- p, i columns

# Deprecated alias, kept for backward compatibility with any code that
# referenced the old name directly.
KKJ_EPSG = SOURCE_KKJ_EPSG

WGS84_COLS = ("X", "Y")
KKJ_COLS = ("i", "p")  # i = easting, p = northing


class MissingCoordinateError(ValueError):
    """Raised when one or more rows lack a complete coordinate pair
    (neither X/Y nor p/i is fully populated for that row), where the
    relevant column(s) DO exist in the DataFrame, and on_missing="raise"."""

    def __init__(self, bad_rows: List[int]):
        self.bad_rows = bad_rows
        n = len(bad_rows)
        preview = bad_rows[:10]
        suffix = "..." if n > 10 else ""
        super().__init__(
            f"{n} row(s) missing a complete coordinate pair -- neither "
            f"X/Y nor p/i is fully populated (row index "
            f"{preview}{suffix}). Every AADA row is expected to have at "
            "least one usable coordinate pair; this indicates an upstream "
            "data problem, not an expected empty-result case. Pass "
            "on_missing='drop' to build_point_geometry() to proceed "
            "anyway and defer investigation of these rows."
        )


def _cols_present(df: pd.DataFrame, cols) -> bool:
    """True if BOTH columns in `cols` exist in df at all (regardless of
    whether their values are null)."""
    x_col, y_col = cols
    return x_col in df.columns and y_col in df.columns


def _row_mask_complete(df: pd.DataFrame, cols) -> pd.Series:
    """True where both columns in `cols` are present AND non-null for a row."""
    x_col, y_col = cols
    if not _cols_present(df, cols):
        return pd.Series(False, index=df.index)
    return df[x_col].notna() & df[y_col].notna()


def _points_from_pair(df: pd.DataFrame, x_col: str, y_col: str, source_epsg: int) -> gpd.GeoDataFrame:
    """
    Build Point geometry from two columns known to be in `source_epsg`,
    reprojecting to the CURRENT working CRS if they differ.
    get_working_epsg() is called fresh here (not cached), so this always
    reprojects to whatever the working CRS is AT CALL TIME -- this is
    what makes crs_config.set_working_epsg() actually take effect.
    """
    geometry = [Point(xy) for xy in zip(df[x_col], df[y_col])]
    gdf = gpd.GeoDataFrame(df.copy(), geometry=geometry, crs=f"EPSG:{source_epsg}")
    working_epsg = get_working_epsg()
    if source_epsg != working_epsg:
        gdf = gdf.to_crs(epsg=working_epsg)
    return gdf


def build_point_geometry(
    df: pd.DataFrame,
    coordinate_pair: str = "auto",
    on_missing: str = "raise",
) -> gpd.GeoDataFrame:
    """
    Build a GeoDataFrame of Point geometry from the AADA canonical table.

    Parameters
    ----------
    df : pd.DataFrame
        Validated AADA table (e.g. output of schema.load_master_data).
    coordinate_pair : {"auto", "wgs84", "kkj"}
        - "auto" (default): per row, use X/Y if both are present; fall
          back to p/i if X or Y is missing but p/i is complete.
        - "wgs84": force X/Y for every row (source CRS: SOURCE_WGS84_EPSG).
        - "kkj": force p/i for every row (source CRS: SOURCE_KKJ_EPSG).
        In every mode, the result is reprojected to the CURRENT working
        CRS (aada_explorer.crs_config.get_working_epsg()) if the source
        CRS differs from it.
    on_missing : {"raise", "drop"}
        What to do with rows that fail the coordinate-completeness check.

    Returns
    -------
    gpd.GeoDataFrame
        Rows from df, original row order preserved, plus a 'geometry'
        column, CRS = the current working CRS.

    Raises
    ------
    KeyError
        If a required coordinate column is missing from df entirely.
    MissingCoordinateError
        If on_missing="raise" and required columns exist but some row(s)
        have null values in them.
    ValueError
        If coordinate_pair or on_missing is not a recognised value.
    """
    if coordinate_pair not in ("auto", "wgs84", "kkj"):
        raise ValueError(
            f"Unknown coordinate_pair '{coordinate_pair}'; "
            "expected one of 'auto', 'wgs84', 'kkj'"
        )
    if on_missing not in ("raise", "drop"):
        raise ValueError(
            f"Unknown on_missing '{on_missing}'; expected 'raise' or 'drop'"
        )

    def _handle_incomplete(incomplete_index: pd.Index) -> None:
        if len(incomplete_index) == 0:
            return
        if on_missing == "raise":
            raise MissingCoordinateError(incomplete_index.tolist())
        preview = incomplete_index.tolist()[:10]
        suffix = "..." if len(incomplete_index) > 10 else ""
        print(
            f"[build_point_geometry] Dropping {len(incomplete_index)} row(s) "
            f"with incomplete coordinates (row index {preview}{suffix}). "
            "These rows are NOT fixed, only excluded from this GeoDataFrame -- "
            "revisit them separately."
        )

    if coordinate_pair == "wgs84":
        if not _cols_present(df, WGS84_COLS):
            missing = [c for c in WGS84_COLS if c not in df.columns]
            raise KeyError(f"build_point_geometry: missing column(s) {missing} for coordinate_pair='wgs84'")
        complete = _row_mask_complete(df, WGS84_COLS)
        _handle_incomplete(df.index[~complete])
        usable_df = df.loc[complete] if on_missing == "drop" else df
        return _points_from_pair(usable_df, *WGS84_COLS, source_epsg=SOURCE_WGS84_EPSG)

    if coordinate_pair == "kkj":
        if not _cols_present(df, KKJ_COLS):
            missing = [c for c in KKJ_COLS if c not in df.columns]
            raise KeyError(f"build_point_geometry: missing column(s) {missing} for coordinate_pair='kkj'")
        complete = _row_mask_complete(df, KKJ_COLS)
        _handle_incomplete(df.index[~complete])
        usable_df = df.loc[complete] if on_missing == "drop" else df
        return _points_from_pair(usable_df, *KKJ_COLS, source_epsg=SOURCE_KKJ_EPSG)

    # coordinate_pair == "auto": per-row fallback
    wgs84_available = _cols_present(df, WGS84_COLS)
    kkj_available = _cols_present(df, KKJ_COLS)
    if not wgs84_available and not kkj_available:
        raise KeyError(
            "build_point_geometry: neither X/Y nor p/i columns are present "
            "in df; at least one full coordinate pair's columns are required"
        )

    has_wgs84 = _row_mask_complete(df, WGS84_COLS)
    has_kkj = _row_mask_complete(df, KKJ_COLS)

    usable = has_wgs84 | has_kkj
    _handle_incomplete(df.index[~usable])

    working_df = df.loc[usable] if on_missing == "drop" else df
    has_wgs84 = has_wgs84.loc[working_df.index]
    has_kkj = has_kkj.loc[working_df.index]

    wgs84_rows = working_df.loc[has_wgs84]
    kkj_rows = working_df.loc[(~has_wgs84) & has_kkj]

    parts = []
    if len(wgs84_rows) > 0:
        parts.append(_points_from_pair(wgs84_rows, *WGS84_COLS, source_epsg=SOURCE_WGS84_EPSG))
    if len(kkj_rows) > 0:
        parts.append(_points_from_pair(kkj_rows, *KKJ_COLS, source_epsg=SOURCE_KKJ_EPSG))

    combined = gpd.GeoDataFrame(pd.concat(parts, axis=0), crs=f"EPSG:{get_working_epsg()}")
    combined = combined.loc[working_df.index]
    return combined


def save_runtime_geopackage(
    df: pd.DataFrame,
    output_path: Union[str, Path],
    *,
    layer_name: str = "aada_master",
    coordinate_pair: str = "auto",
    on_missing: str = "raise",
) -> Path:
    """
    Convert the validated master table into the plugin's runtime
    GeoPackage, in the CURRENT working CRS (see aada_explorer.crs_config).
    master_data.csv remains the source of truth to regenerate from.
    """
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    gdf = build_point_geometry(df, coordinate_pair=coordinate_pair, on_missing=on_missing)
    gdf.to_file(output_path, layer=layer_name, driver="GPKG")

    return output_path


def load_runtime_geopackage(
    gpkg_path: Union[str, Path],
    layer_name: str = "aada_master",
) -> gpd.GeoDataFrame:
    """
    Read the runtime GeoPackage back into a GeoDataFrame, reprojected to
    the CURRENT working CRS (get_working_epsg()) if it isn't already in
    that CRS -- read live on every call, so this stays correct even if
    the working CRS was changed after the GeoPackage was originally built.
    """
    gdf = gpd.read_file(gpkg_path, layer=layer_name)
    working_epsg = get_working_epsg()
    if gdf.crs is None:
        gdf = gdf.set_crs(epsg=working_epsg)
    elif gdf.crs.to_epsg() != working_epsg:
        gdf = gdf.to_crs(epsg=working_epsg)
    return gdf