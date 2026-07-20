"""
aada_explorer.runtime_cache
==============================

Hash-based caching layer for the Phase 1.4 runtime GeoPackage, built
from master_data.csv.

CACHE KEY includes: source CSV content hash, layer name, AND the working
CRS at build time (aada_explorer.crs_config.get_working_epsg()). This
last piece matters specifically because of crs_config's whole point --
changing the working CRS via set_working_epsg() does NOT touch
master_data.csv at all, so a hash keyed only on CSV content would never
detect that the cached GeoPackage is now in the wrong CRS. Recording the
working CRS in the manifest and comparing it on every call closes that
gap.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Union

from .schema import load_master_data
from .geometry import save_runtime_geopackage
from .crs_config import get_working_epsg

RUNTIME_GPKG_FILENAME = "aada_runtime.gpkg"
CACHE_MANIFEST_FILENAME = "aada_runtime_cache.json"
DEFAULT_LAYER_NAME = "aada_master"


def _hash_file(path: Union[str, Path], chunk_size: int = 1024 * 1024) -> str:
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
    reusing a cached copy in cache_dir if BOTH csv_path's content hash
    AND the current working CRS match what's recorded in the cache
    manifest, otherwise rebuilding.
    """
    csv_path = Path(csv_path)
    cache_dir = Path(cache_dir)

    if not csv_path.is_file():
        raise FileNotFoundError(f"master_data.csv not found at: {csv_path}")

    cache_dir.mkdir(parents=True, exist_ok=True)
    gpkg_path = cache_dir / RUNTIME_GPKG_FILENAME
    manifest_path = cache_dir / CACHE_MANIFEST_FILENAME

    current_hash = _hash_file(csv_path)
    current_working_epsg = get_working_epsg()

    if not force_rebuild and gpkg_path.is_file() and manifest_path.is_file():
        try:
            with open(manifest_path, "r") as f:
                manifest = json.load(f)
        except (json.JSONDecodeError, OSError):
            manifest = {}

        cache_is_valid = (
            manifest.get("source_csv_hash") == current_hash
            and manifest.get("layer_name") == layer_name
            and manifest.get("working_epsg") == current_working_epsg
        )
        if cache_is_valid:
            return gpkg_path

    df = load_master_data(csv_path, strict=False)
    save_runtime_geopackage(
        df, gpkg_path, layer_name=layer_name, coordinate_pair="auto", on_missing=on_missing
    )

    with open(manifest_path, "w") as f:
        json.dump(
            {
                "source_csv_hash": current_hash,
                "layer_name": layer_name,
                "working_epsg": current_working_epsg,
            },
            f,
        )

    return gpkg_path