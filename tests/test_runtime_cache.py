"""
tests/test_runtime_cache.py
==============================
Unit tests for aada_explorer.runtime_cache.get_or_build_runtime_geopackage.

Run with: pytest tests/test_runtime_cache.py -v
No PyQGIS/PyQt needed -- this module has zero PyQGIS import.
"""

import json
import os

import pandas as pd
import pytest

from aada_explorer.runtime_cache import (
    get_or_build_runtime_geopackage,
    RUNTIME_GPKG_FILENAME,
    CACHE_MANIFEST_FILENAME,
)
from aada_explorer.geometry import load_runtime_geopackage
from aada_explorer.crs_config import get_working_epsg, set_working_epsg


def _write_sample_csv(path):
    df = pd.DataFrame({
        "Phase": ["SA", "BA", "IA"],
        "Site id": [1, 2, 3],
        "Main number": [10, 20, 30],
        "Category": ["Pottery", "Stone tools", "Bronze objects"],
        "p": ["", "", ""],
        "i": ["", "", ""],
        "z": ["", "", ""],
        "X": [22.2666, 24.9384, 21.0000],
        "Y": [60.4518, 60.1699, 60.5000],
    })
    df.to_csv(path, index=False)


# --- basic build + cache reuse ---------------------------------------------

def test_first_call_builds_gpkg_and_manifest(tmp_path):
    csv_path = tmp_path / "master_data.csv"
    cache_dir = tmp_path / "cache"
    _write_sample_csv(csv_path)

    gpkg_path = get_or_build_runtime_geopackage(csv_path, cache_dir)

    assert gpkg_path.name == RUNTIME_GPKG_FILENAME
    assert gpkg_path.is_file()
    assert (cache_dir / CACHE_MANIFEST_FILENAME).is_file()

    gdf = load_runtime_geopackage(gpkg_path, layer_name="aada_master")
    assert len(gdf) == 3


def test_second_call_reuses_cache_without_rebuilding(tmp_path, monkeypatch):
    csv_path = tmp_path / "master_data.csv"
    cache_dir = tmp_path / "cache"
    _write_sample_csv(csv_path)

    first_path = get_or_build_runtime_geopackage(csv_path, cache_dir)

    import aada_explorer.runtime_cache as runtime_cache_module

    def _fail_if_called(*args, **kwargs):
        raise AssertionError("save_runtime_geopackage() should NOT be called on a cache hit")

    monkeypatch.setattr(runtime_cache_module, "save_runtime_geopackage", _fail_if_called)

    second_path = get_or_build_runtime_geopackage(csv_path, cache_dir)
    assert second_path == first_path


def test_manifest_records_correct_hash_and_layer_name(tmp_path):
    csv_path = tmp_path / "master_data.csv"
    cache_dir = tmp_path / "cache"
    _write_sample_csv(csv_path)

    get_or_build_runtime_geopackage(csv_path, cache_dir, layer_name="custom_layer")

    with open(cache_dir / CACHE_MANIFEST_FILENAME) as f:
        manifest = json.load(f)

    assert manifest["layer_name"] == "custom_layer"
    assert isinstance(manifest["source_csv_hash"], str)
    assert len(manifest["source_csv_hash"]) == 32  # md5 hex digest length
    assert manifest["working_epsg"] == get_working_epsg()  # 4326, per the autouse reset fixture


# --- cache invalidation ------------------------------------------------------

def test_changed_csv_content_triggers_rebuild(tmp_path):
    csv_path = tmp_path / "master_data.csv"
    cache_dir = tmp_path / "cache"
    _write_sample_csv(csv_path)

    first_path = get_or_build_runtime_geopackage(csv_path, cache_dir)
    first_gdf = load_runtime_geopackage(first_path, layer_name="aada_master")
    assert len(first_gdf) == 3

    df = pd.read_csv(csv_path)
    extra_row = pd.DataFrame({
        "Phase": ["IA"], "Site id": [4], "Main number": [40],
        "Category": ["Beads"], "p": [""], "i": [""], "z": [""],
        "X": [23.5], "Y": [60.7],
    })
    pd.concat([df, extra_row], ignore_index=True).to_csv(csv_path, index=False)

    second_path = get_or_build_runtime_geopackage(csv_path, cache_dir)
    second_gdf = load_runtime_geopackage(second_path, layer_name="aada_master")
    assert len(second_gdf) == 4  # rebuilt, picked up the new row


def test_different_layer_name_triggers_rebuild(tmp_path):
    csv_path = tmp_path / "master_data.csv"
    cache_dir = tmp_path / "cache"
    _write_sample_csv(csv_path)

    get_or_build_runtime_geopackage(csv_path, cache_dir, layer_name="layer_a")
    gpkg_path = get_or_build_runtime_geopackage(csv_path, cache_dir, layer_name="layer_b")

    gdf = load_runtime_geopackage(gpkg_path, layer_name="layer_b")
    assert len(gdf) == 3


def test_force_rebuild_ignores_valid_cache(tmp_path, monkeypatch):
    csv_path = tmp_path / "master_data.csv"
    cache_dir = tmp_path / "cache"
    _write_sample_csv(csv_path)

    get_or_build_runtime_geopackage(csv_path, cache_dir)

    import aada_explorer.runtime_cache as runtime_cache_module
    original_save = runtime_cache_module.save_runtime_geopackage
    call_count = {"n": 0}

    def _counting_save(*args, **kwargs):
        call_count["n"] += 1
        return original_save(*args, **kwargs)

    monkeypatch.setattr(runtime_cache_module, "save_runtime_geopackage", _counting_save)

    get_or_build_runtime_geopackage(csv_path, cache_dir, force_rebuild=True)
    assert call_count["n"] == 1


def test_corrupted_manifest_triggers_rebuild_instead_of_crashing(tmp_path):
    csv_path = tmp_path / "master_data.csv"
    cache_dir = tmp_path / "cache"
    _write_sample_csv(csv_path)

    get_or_build_runtime_geopackage(csv_path, cache_dir)

    manifest_path = cache_dir / CACHE_MANIFEST_FILENAME
    with open(manifest_path, "w") as f:
        f.write("{not valid json")

    gpkg_path = get_or_build_runtime_geopackage(csv_path, cache_dir)
    gdf = load_runtime_geopackage(gpkg_path, layer_name="aada_master")
    assert len(gdf) == 3


def test_changing_working_crs_triggers_rebuild_even_with_unchanged_csv(tmp_path):
    csv_path = tmp_path / "master_data.csv"
    cache_dir = tmp_path / "cache"
    _write_sample_csv(csv_path)

    first_path = get_or_build_runtime_geopackage(csv_path, cache_dir)
    first_gdf = load_runtime_geopackage(first_path, layer_name="aada_master")
    assert first_gdf.crs.to_epsg() == 4326

    # CSV is UNCHANGED -- only the working CRS moved. A hash keyed only
    # on CSV content would (incorrectly) still consider this cache valid.
    set_working_epsg(3067)
    second_path = get_or_build_runtime_geopackage(csv_path, cache_dir)
    second_gdf = load_runtime_geopackage(second_path, layer_name="aada_master")
    assert second_gdf.crs.to_epsg() == 3067


# --- error handling -----------------------------------------------------------

def test_missing_csv_raises_file_not_found_error(tmp_path):
    cache_dir = tmp_path / "cache"
    with pytest.raises(FileNotFoundError):
        get_or_build_runtime_geopackage(tmp_path / "does_not_exist.csv", cache_dir)


def test_cache_dir_created_if_absent(tmp_path):
    csv_path = tmp_path / "master_data.csv"
    cache_dir = tmp_path / "nested" / "cache" / "dir"  # multiple missing levels
    _write_sample_csv(csv_path)

    gpkg_path = get_or_build_runtime_geopackage(csv_path, cache_dir)
    assert gpkg_path.is_file()


def test_on_missing_drop_passthrough(tmp_path):
    """A row with no usable coordinates should be dropped (default
    on_missing='drop'), not crash the cache build."""
    csv_path = tmp_path / "master_data.csv"
    cache_dir = tmp_path / "cache"

    df = pd.DataFrame({
        "Phase": ["SA", "BA"],
        "Site id": [1, 2],
        "Main number": [10, 20],
        "Category": ["Pottery", "Stone tools"],
        "p": ["", ""], "i": ["", ""], "z": ["", ""],
        "X": [22.2666, None],
        "Y": [60.4518, None],
    })
    df.to_csv(csv_path, index=False)

    gpkg_path = get_or_build_runtime_geopackage(csv_path, cache_dir)
    gdf = load_runtime_geopackage(gpkg_path, layer_name="aada_master")
    assert len(gdf) == 1  # row 2 dropped, no crash