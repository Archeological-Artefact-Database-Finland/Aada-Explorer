"""
aada_explorer.geometry
=======================

Point geometry construction for the AADA canonical schema.

CRS DECISION
------------
X, Y (WGS84 / EPSG:4326) is the authoritative coordinate pair and the
working CRS for the whole plugin. p, i (KKJ / EPSG:2393) is documented in
schema.py for reference and cross-validation.

Per-row fallback: some rows only carry one of the two coordinate pairs.
build_point_geometry (in its default "auto" mode) uses X/Y where a row has
both, and falls back to p/i -- reprojected to EPSG:4326 -- where a row is
missing X or Y but has a complete p/i pair.

MISSING COORDINATES: on_missing PARAMETER
-------------------------------------------
Every AADA row is EXPECTED to carry at least one complete coordinate
pair. In practice, real extracts of master_data.csv currently contain
rows with neither pair fully populated (see e.g. the 652-row case
encountered against the real dataset). build_point_geometry's on_missing
parameter controls how that's handled:

  - on_missing="raise" (default): raise MissingCoordinateError, as
    before. Use this when you want to be strict, e.g. validating a fresh
    export before treating it as the runtime source of truth.
  - on_missing="drop": silently... not silently -- it prints/warns how
    many rows were dropped and their index, then proceeds with the
    remaining rows. This is what to use right now to unblock the
    Phase 2.5 notebook prototyping while the missing-coordinate rows are
    investigated separately (they are NOT fixed by this, only deferred).

This is deliberately a visible, explicit choice at the call site rather
than a silent default change, since geometry.py's existing behaviour
(raise) is still the right choice for validating that a *clean, final*
runtime GeoPackage has no coordinate gaps.

ERROR SEMANTICS (unchanged)
------------------------------
- A required coordinate COLUMN not existing in the DataFrame at all is a
  shape/programmer error -> KeyError, regardless of on_missing.
- A required coordinate column existing but having a null value for some
  row(s) is a data-completeness error -> MissingCoordinateError if
  on_missing="raise", or a drop (with a printed/warned summary) if
  on_missing="drop".
"""

from __future__ import annotations

from pathlib import Path
from typing import List, Union

import geopandas as gpd
import pandas as pd
from shapely.geometry import Point

from .schema import COORDINATE_EPSG

# Working CRS for the entire plugin: WGS84
WORKING_CRS_KEY = "wgs84"
WORKING_EPSG = COORDINATE_EPSG[WORKING_CRS_KEY]  # 4326
KKJ_EPSG = COORDINATE_EPSG["kkj"]  # 2393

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
    """
    True where both columns in `cols` are present AND non-null for a row.
    """
    x_col, y_col = cols
    if not _cols_present(df, cols):
        return pd.Series(False, index=df.index)
    return df[x_col].notna() & df[y_col].notna()


def _points_from_pair(df: pd.DataFrame, x_col: str, y_col: str, epsg: int) -> gpd.GeoDataFrame:
    geometry = [Point(xy) for xy in zip(df[x_col], df[y_col])]
    gdf = gpd.GeoDataFrame(df.copy(), geometry=geometry, crs=f"EPSG:{epsg}")
    if epsg != WORKING_EPSG:
        gdf = gdf.to_crs(epsg=WORKING_EPSG)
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
          back to p/i (reprojected to EPSG:4326) if X or Y is missing but
          p/i is complete.
        - "wgs84": force X/Y for every row.
        - "kkj": force p/i for every row (reprojected to EPSG:4326).
    on_missing : {"raise", "drop"}
        What to do with rows that fail the coordinate-completeness check
        for the chosen coordinate_pair mode (see module docstring):
        - "raise" (default): raise MissingCoordinateError.
        - "drop": print/warn a summary of how many rows were dropped and
          their index labels, then proceed with the remaining rows only.
          The returned GeoDataFrame's index reflects only the kept rows
          (original row labels preserved, just fewer of them).

    Returns
    -------
    gpd.GeoDataFrame
        Rows from df (all of them if on_missing="raise" succeeds; only
        the coordinate-complete ones if on_missing="drop"), original row
        order preserved, plus a 'geometry' column, CRS EPSG:4326.

    Raises
    ------
    KeyError
        If a required coordinate column is missing from df entirely
        (see per-mode rules; this is NOT affected by on_missing -- a
        missing column is always a hard error).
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
        # on_missing == "drop"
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
        return _points_from_pair(usable_df, *WGS84_COLS, epsg=WORKING_EPSG)

    if coordinate_pair == "kkj":
        if not _cols_present(df, KKJ_COLS):
            missing = [c for c in KKJ_COLS if c not in df.columns]
            raise KeyError(f"build_point_geometry: missing column(s) {missing} for coordinate_pair='kkj'")
        complete = _row_mask_complete(df, KKJ_COLS)
        _handle_incomplete(df.index[~complete])
        usable_df = df.loc[complete] if on_missing == "drop" else df
        # KKJ_COLS = (i, p) = (easting, northing) -> Point(x=i, y=p)
        return _points_from_pair(usable_df, *KKJ_COLS, epsg=KKJ_EPSG)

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
    # KKJ fallback only for rows that lack a complete WGS84 pair
    kkj_rows = working_df.loc[(~has_wgs84) & has_kkj]

    parts = []
    if len(wgs84_rows) > 0:
        parts.append(_points_from_pair(wgs84_rows, *WGS84_COLS, epsg=WORKING_EPSG))
    if len(kkj_rows) > 0:
        parts.append(_points_from_pair(kkj_rows, *KKJ_COLS, epsg=KKJ_EPSG))

    combined = gpd.GeoDataFrame(pd.concat(parts, axis=0), crs=f"EPSG:{WORKING_EPSG}")
    # Restore original row order/index (only over the rows actually kept)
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
    Convert the validated master table into the plugin's runtime GeoPackage.

    master_data.csv remains the source of truth to regenerate from; this
    GeoPackage is a derived, disposable artefact the plugin reads from at
    runtime.

    Parameters
    ----------
    df : pd.DataFrame
        Validated AADA table.
    output_path : str or Path
        Destination .gpkg file. Parent directories are created if needed.
    layer_name : str
        Layer name inside the GeoPackage.
    coordinate_pair : {"auto", "wgs84", "kkj"}
        Passed through to build_point_geometry.
    on_missing : {"raise", "drop"}
        Passed through to build_point_geometry. Defaults to "raise" --
        pass "drop" explicitly if you want the runtime GeoPackage itself
        to exclude coordinate-incomplete rows (rather than just dropping
        them ad hoc for a single notebook exploration).

    Returns
    -------
    Path
        The path the GeoPackage was written to.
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
    """Read the runtime GeoPackage back into a GeoDataFrame (EPSG:4326)."""
    gdf = gpd.read_file(gpkg_path, layer=layer_name)
    if gdf.crs is None:
        gdf = gdf.set_crs(epsg=WORKING_EPSG)
    elif gdf.crs.to_epsg() != WORKING_EPSG:
        gdf = gdf.to_crs(epsg=WORKING_EPSG)
    return gdf