"""
tests/qgis_plugin/test_resolve_gpkg_path.py
================================================
Unit tests for AadaExplorerDockWidget._resolve_runtime_gpkg_path().

Tests the three branches: bundled CSV present (preferred path), dev
fallback GeoPackage present (no bundled CSV), and neither present.

Run with: pytest tests/qgis_plugin/test_resolve_gpkg_path.py -v
"""

import os
from unittest.mock import MagicMock

import pandas as pd
import pytest

import qgis_plugin.dock_widget as dock_widget_module
from qgis_plugin.dock_widget import AadaExplorerDockWidget


def _make_widget_without_init(monkeypatch):
    """
    Construct an AadaExplorerDockWidget-like object WITHOUT running the
    real __init__ (which builds the full UI and calls _load_provider).
    _resolve_runtime_gpkg_path() only needs `self` to exist; it reads no
    instance state, so object.__new__ is sufficient here.
    """
    return AadaExplorerDockWidget.__new__(AadaExplorerDockWidget)


def test_prefers_bundled_csv_when_present(tmp_path, monkeypatch, fake_qgis_core):
    bundled_csv = tmp_path / "data" / "master_data.csv"
    bundled_csv.parent.mkdir(parents=True)
    pd.DataFrame({
        "Phase": ["SA"], "Site id": [1], "Main number": [10],
        "Category": ["Pottery"], "X": [22.0], "Y": [60.0],
    }).to_csv(bundled_csv, index=False)

    monkeypatch.setattr(dock_widget_module, "BUNDLED_CSV_PATH", str(bundled_csv))

    fake_qgis_core.QgsApplication.qgisSettingsDirPath.return_value = str(tmp_path / "profile")

    widget = _make_widget_without_init(monkeypatch)
    path, status = widget._resolve_runtime_gpkg_path()

    assert path is not None
    assert path.endswith("aada_runtime.gpkg")
    assert "bundled dataset" in status.lower()


def test_falls_back_to_dev_gpkg_when_no_bundled_csv(tmp_path, monkeypatch):
    monkeypatch.setattr(dock_widget_module, "BUNDLED_CSV_PATH", str(tmp_path / "does_not_exist.csv"))

    dev_gpkg = tmp_path / "dev_fallback.gpkg"
    dev_gpkg.write_bytes(b"")  # existence is all _resolve_runtime_gpkg_path checks
    monkeypatch.setattr(dock_widget_module, "DEV_FALLBACK_GPKG_PATH", str(dev_gpkg))

    widget = _make_widget_without_init(monkeypatch)
    path, status = widget._resolve_runtime_gpkg_path()

    assert path == str(dev_gpkg)
    assert "dev mode" in status.lower()


def test_returns_none_when_neither_source_exists(tmp_path, monkeypatch):
    monkeypatch.setattr(dock_widget_module, "BUNDLED_CSV_PATH", str(tmp_path / "no_csv.csv"))
    monkeypatch.setattr(dock_widget_module, "DEV_FALLBACK_GPKG_PATH", str(tmp_path / "no_gpkg.gpkg"))

    widget = _make_widget_without_init(monkeypatch)
    path, status = widget._resolve_runtime_gpkg_path()

    assert path is None
    assert "no dataset found" in status.lower()


def test_bundled_csv_build_failure_returns_none_with_error_message(tmp_path, monkeypatch, fake_qgis_core):
    bundled_csv = tmp_path / "data" / "master_data.csv"
    bundled_csv.parent.mkdir(parents=True)
    bundled_csv.write_text("not,a,valid,aada,csv\n1,2,3,4")  # missing required columns

    monkeypatch.setattr(dock_widget_module, "BUNDLED_CSV_PATH", str(bundled_csv))
    fake_qgis_core.QgsApplication.qgisSettingsDirPath.return_value = str(tmp_path / "profile")

    widget = _make_widget_without_init(monkeypatch)
    path, status = widget._resolve_runtime_gpkg_path()

    assert path is None
    assert "failed to build" in status.lower()