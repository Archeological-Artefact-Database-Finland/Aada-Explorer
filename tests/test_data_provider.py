"""
tests/test_data_provider.py
=============================
Unit tests for aada_explorer.data_provider.LocalCsvProvider.

Run with: pytest tests/test_data_provider.py -v
Each test builds its own tiny GeoPackage in a pytest tmp_path fixture,
so nothing here depends on the real master_data.csv.
"""

import pandas as pd
import pytest

from aada_explorer.geometry import save_runtime_geopackage
from aada_explorer.data_provider import LocalCsvProvider


def _sample_df():
    return pd.DataFrame({
        "Phase": ["SA", "BA", "IA", "IA"],
        "Site id": [1, 2, 3, 4],
        "Main number": [10, 20, 30, 40],
        "Category": ["Pottery", "Stone tools", "Pottery", "Bronze objects"],
        "Type": ["Comb ware", "Axe", "Kärki ware", "Palstave"],
        "Subtype": ["Pyheensilta", None, "Morby", None],
        "Site name": ["Riihi", "Kalliomäki", "Riihi", "Hovi"],
        "Municipality": ["Turku", "Espoo", "Turku", "Vantaa"],
        "X": [22.2666, 24.9384, 22.27, 24.90],
        "Y": [60.4518, 60.1699, 60.45, 60.30],
        "Viking period": [False, False, True, False],
        "Merovingian period": [False, False, False, True],
        "Crusade period": [False, False, True, True],
    })


@pytest.fixture
def provider(tmp_path):
    df = _sample_df()
    gpkg_path = tmp_path / "aada_test.gpkg"
    save_runtime_geopackage(df, gpkg_path)
    return LocalCsvProvider(gpkg_path)


# --- search() -----------------------------------------------------------

def test_search_single_match(provider):
    result = provider.search("axe")
    assert len(result) == 1
    assert result.iloc[0]["Type"] == "Axe"


def test_search_multiple_matches(provider):
    result = provider.search("riihi")  # Site name shared by two rows
    assert len(result) == 2
    assert set(result["Type"]) == {"Comb ware", "Kärki ware"}


def test_search_empty_result(provider):
    result = provider.search("nonexistent_query_xyz")
    assert len(result) == 0


def test_search_empty_query_returns_empty(provider):
    result = provider.search("")
    assert len(result) == 0


def test_search_unknown_field_raises(provider):
    with pytest.raises(KeyError):
        provider.search("axe", fields=["Not A Real Column"])


# --- filter_by_category() ------------------------------------------------

def test_filter_by_category_single_match(provider):
    result = provider.filter_by_category("Stone tools")
    assert len(result) == 1
    assert result.iloc[0]["Type"] == "Axe"


def test_filter_by_category_multiple_matches(provider):
    result = provider.filter_by_category("Pottery")
    assert len(result) == 2


def test_filter_by_category_multiple_categories(provider):
    result = provider.filter_by_category(["Stone tools", "Bronze objects"])
    assert len(result) == 2


def test_filter_by_category_empty_result(provider):
    result = provider.filter_by_category("Not A Real Category")
    assert len(result) == 0


def test_filter_by_category_empty_list_returns_empty(provider):
    result = provider.filter_by_category([])
    assert len(result) == 0


# --- filter_by_temporal_range() ------------------------------------------

def test_filter_by_temporal_range_single_match(provider):
    result = provider.filter_by_temporal_range("Merovingian period")
    assert len(result) == 1
    assert result.iloc[0]["Type"] == "Palstave"


def test_filter_by_temporal_range_multiple_matches(provider):
    # Both rows 3 and 4 (0-indexed 2, 3) have Crusade period == True
    result = provider.filter_by_temporal_range("Crusade period")
    assert len(result) == 2


def test_filter_by_temporal_range_or_across_periods(provider):
    # Viking OR Merovingian -> rows 3 and 4
    result = provider.filter_by_temporal_range(["Viking period", "Merovingian period"])
    assert len(result) == 2


def test_filter_by_temporal_range_empty_result(provider):
    # No row has both flags in this sample, but an unused-but-valid period
    # column with no True values gives a clean empty result.
    result = provider.filter_by_temporal_range("Migration period")
    assert len(result) == 0


def test_filter_by_temporal_range_unknown_column_raises(provider):
    with pytest.raises(KeyError):
        provider.filter_by_temporal_range("Not A Real Period")