"""
aada_explorer.runtime_cache
==============================

Hash-based caching layer for the Phase 1.4 runtime GeoPackage, built
from master_data.csv.

WHY THIS EXISTS
------------------
The QGIS plugin ships master_data.csv as its single bundled source of
truth (small, pure text, easy to diff/version), rather than a
pre-built runtime GeoPackage. Building point geometry for ~48,000 rows
on every dock-widget open is a real (if modest) cost, and redoing it
every time the panel opens is wasteful once the source CSV hasn't
changed since last time.

get_or_build_runtime_geopackage() builds the GeoPackage once, caches it
(plus a content hash of the source CSV) in a caller-supplied cache
directory, and only rebuilds when the CSV's actual content has changed
-- e.g. after a plugin update ships a newer master_data.csv. This is
deliberately NOT the OS's ephemeral temp directory (which can be wiped
between sessions, forcing a rebuild every single launch) -- the caller
is expected to pass a persistent, per-installation directory (e.g.
QGIS's own profile settings folder).

This module has NO PyQGIS import (consistent with the rest of
aada_explorer/) -- the caller (qgis_plugin/dock_widget.py) decides
WHERE the cache directory should live; this module only knows how to
use whatever directory it's given.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Union

from .schema import load_master_data
from .geometry import save_runtime_geopackage

RUNTIME_GPKG_FILENAME = "aada_runtime.gpkg"
CACHE_MANIFEST_FILENAME = "aada_runtime_cache.json"
DEFAULT_LAYER_NAME = "aada_master"


def _hash_file(path: Union[str, Path], chunk_size: int = 1024 * 1024) -> str:
    """MD5 hash of a file's contents. MD5 is fine here -- this is a
    change-detection cache key, not a security boundary."""
    hasher = hashlib.md5()
    with open(path, "rb") as f:
        while True:
            chunk = f.read(chunk_size)
            if not chunk:
                break
            hasher.update(chunk)
    return hasher.hexdigest()


def get_or_build_runtime_geopackage(
    csv_path: Union[str, Path],
    cache_dir: Union[str, Path],
    *,
    layer_name: str = DEFAULT_LAYER_NAME,
    on_missing: str = "drop",
    force_rebuild: bool = False,
) -> Path:
    """
    Return a path to a valid runtime GeoPackage built from csv_path,
    reusing a cached copy in cache_dir if csv_path's content hash
    matches what's recorded in the cache manifest, otherwise rebuilding.

    Parameters
    ----------
    csv_path : str or Path
        Path to master_data.csv (the bundled source of truth).
    cache_dir : str or Path
        Directory to store the cached .gpkg and its manifest in.
        Created if it doesn't exist. Caller decides where this lives
        (e.g. QGIS's profile settings directory).
    layer_name : str
        Layer name inside the cached GeoPackage.
    on_missing : {"raise", "drop"}
        Passed through to geometry.save_runtime_geopackage() when a
        (re)build is needed. Defaults to "drop" -- consistent with the
        notebook workflow (see Phase 2.5/3), which found ~652 rows
        currently lacking usable coordinates; the plugin's runtime
        cache should not crash the whole panel over that.
    force_rebuild : bool
        If True, ignore any existing cache and rebuild unconditionally
        (e.g. for a manual "rebuild cache" action, or during testing).

    Returns
    -------
    Path
        Path to a valid, up-to-date .gpkg file -- either the cached one
        or a freshly built one.

    Raises
    ------
    FileNotFoundError
        If csv_path does not exist.
    """
    csv_path = Path(csv_path)
    cache_dir = Path(cache_dir)

    if not csv_path.is_file():
        raise FileNotFoundError(f"master_data.csv not found at: {csv_path}")

    cache_dir.mkdir(parents=True, exist_ok=True)
    gpkg_path = cache_dir / RUNTIME_GPKG_FILENAME
    manifest_path = cache_dir / CACHE_MANIFEST_FILENAME

    current_hash = _hash_file(csv_path)

    if not force_rebuild and gpkg_path.is_file() and manifest_path.is_file():
        try:
            with open(manifest_path, "r") as f:
                manifest = json.load(f)
        except (json.JSONDecodeError, OSError):
            manifest = {}

        if manifest.get("source_csv_hash") == current_hash and manifest.get("layer_name") == layer_name:
            # Cache is valid -- source CSV has not changed since this
            # GeoPackage was built.
            return gpkg_path

    # No valid cache (first run, source CSV changed, or force_rebuild) -- (re)build.
    df = load_master_data(csv_path, strict=False)
    save_runtime_geopackage(
        df, gpkg_path, layer_name=layer_name, coordinate_pair="auto", on_missing=on_missing
    )

    with open(manifest_path, "w") as f:
        json.dump({"source_csv_hash": current_hash, "layer_name": layer_name}, f)

    return gpkg_path