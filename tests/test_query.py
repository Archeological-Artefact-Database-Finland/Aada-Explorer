"""
tests/test_query.py
=====================
Unit tests for aada_explorer.query (search_text, filter_by_category,
and the combined query() function, including area filtering).

Run with: pytest tests/test_query.py -v
"""

import geopandas as gpd
import pandas as pd
import pytest
from shapely.geometry import Point, Polygon

from aada_explorer.query import (
    search_text,
    filter_by_category,
    query,
    DEFAULT_SEARCH_FIELDS,
    FINNISH_TYPE_FIELDS,
)
from aada_explorer.crs_config import get_working_epsg


def _sample_df():
    return pd.DataFrame({
        "Site id": [1, 2, 3, 4],
        "Category": ["Pottery", "Stone tools", "Pottery", "Bronze objects"],
        "Type": ["Comb ware", "Axe", "Kärki ware", "Palstave"],
        "Type (Finnish)": ["Kampakeramiikka", "Kirves", "Kärkikeramiikka", "Olkakirves"],
        "Subtype": ["Pyheensilta", None, "Morby", None],
        "Subtype (Finnish)": ["Pyheensiltan tyyppi", None, "Morbyn tyyppi", None],
        "Site name": ["Riihi", "Kalliomäki", "Riihi", "Hovi"],
        "Municipality": ["Turku", "Espoo", "Turku", "Vantaa"],
    })


# --- basic case-insensitive / partial match behaviour --------------------

def test_search_single_match():
    result = search_text(_sample_df(), "axe")
    assert len(result) == 1
    assert result.iloc[0]["Type"] == "Axe"


def test_search_multiple_matches():
    result = search_text(_sample_df(), "riihi")  # Site name shared by two rows
    assert len(result) == 2
    assert set(result["Type"]) == {"Comb ware", "Kärki ware"}


def test_search_empty_result():
    result = search_text(_sample_df(), "nonexistent_query_xyz")
    assert len(result) == 0


def test_search_is_case_insensitive():
    lower = search_text(_sample_df(), "axe")
    upper = search_text(_sample_df(), "AXE")
    mixed = search_text(_sample_df(), "AxE")
    assert len(lower) == len(upper) == len(mixed) == 1


def test_search_is_partial_match():
    # "ware" is a substring of "Comb ware" and "Kärki ware", not a full match
    result = search_text(_sample_df(), "ware")
    assert len(result) == 2


def test_search_empty_query_returns_empty():
    result = search_text(_sample_df(), "")
    assert len(result) == 0


def test_search_whitespace_query_returns_empty():
    result = search_text(_sample_df(), "   ")
    assert len(result) == 0


def test_search_none_row_values_are_skipped_safely():
    result = search_text(_sample_df(), "morby", fields=["Subtype"])
    assert len(result) == 1
    assert result.iloc[0]["Type"] == "Kärki ware"


def test_search_unknown_field_raises_key_error():
    with pytest.raises(KeyError):
        search_text(_sample_df(), "axe", fields=["Not A Real Column"])


# --- Finnish vs. English field variant coverage ---------------------------

def test_search_default_fields_do_not_match_finnish_only_terms():
    result = search_text(_sample_df(), "kampakeramiikka")
    assert len(result) == 0


def test_search_english_field_variant_matches_by_default():
    result = search_text(_sample_df(), "comb ware")
    assert len(result) == 1
    assert result.iloc[0]["Site id"] == 1


def test_search_finnish_field_variant_matches_when_explicitly_requested():
    result = search_text(
        _sample_df(), "kampakeramiikka", fields=FINNISH_TYPE_FIELDS
    )
    assert len(result) == 1
    assert result.iloc[0]["Site id"] == 1


def test_search_finnish_field_exact_compound_is_not_falsely_isolated():
    """
    'kirves' is a substring of both 'Kirves' (row 2) and 'Olkakirves'
    (row 4) -- Finnish compounds words together, so a short generic term
    legitimately matches multiple distinct types. This is correct
    partial-match behaviour, not a bug: verify both rows come back.
    """
    combined_fields = DEFAULT_SEARCH_FIELDS + FINNISH_TYPE_FIELDS
    result = search_text(_sample_df(), "kirves", fields=combined_fields)
    assert len(result) == 2
    assert set(result["Site id"]) == {2, 4}


def test_search_combined_english_and_finnish_fields():
    combined_fields = DEFAULT_SEARCH_FIELDS + FINNISH_TYPE_FIELDS
    result_en = search_text(_sample_df(), "axe", fields=combined_fields)
    # Use a term that is NOT a substring of any other row's Finnish
    # fields, to isolate a single match rather than accidentally
    # exercising Finnish's compounding behaviour (see test above).
    result_fi = search_text(_sample_df(), "olkakirves", fields=combined_fields)
    assert len(result_en) == 1
    assert len(result_fi) == 1
    assert result_en.iloc[0]["Site id"] == 2
    assert result_fi.iloc[0]["Site id"] == 4


def test_search_finnish_diacritics_case_insensitive():
    lower = search_text(_sample_df(), "kärki")
    upper = search_text(_sample_df(), "KÄRKI")
    assert len(lower) == len(upper) == 1
    assert lower.iloc[0]["Site id"] == 3


# --- filter_by_category() -------------------------------------------------

def test_filter_by_category_single_match():
    result = filter_by_category(_sample_df(), "Stone tools")
    assert len(result) == 1
    assert result.iloc[0]["Type"] == "Axe"


def test_filter_by_category_multiple_matches():
    result = filter_by_category(_sample_df(), "Pottery")
    assert len(result) == 2


def test_filter_by_category_multiple_categories():
    result = filter_by_category(_sample_df(), ["Stone tools", "Bronze objects"])
    assert len(result) == 2


def test_filter_by_category_case_insensitive():
    result = filter_by_category(_sample_df(), "pottery")
    assert len(result) == 2


def test_filter_by_category_is_exact_not_partial():
    # "Pot" should NOT match "Pottery" -- exact match, unlike search_text
    result = filter_by_category(_sample_df(), "Pot")
    assert len(result) == 0


def test_filter_by_category_empty_result():
    result = filter_by_category(_sample_df(), "Not A Real Category")
    assert len(result) == 0


def test_filter_by_category_empty_list_returns_empty():
    result = filter_by_category(_sample_df(), [])
    assert len(result) == 0


def test_filter_by_category_missing_column_raises_key_error():
    df = _sample_df().drop(columns=["Category"])
    with pytest.raises(KeyError):
        filter_by_category(df, "Pottery")


# --- query(): combined search + category + period -------------------------

def _combo_sample_df():
    return pd.DataFrame({
        "Site id": [1, 2, 3, 4, 5],
        "Category": ["Pottery", "Pottery", "Stone tools", "Bronze objects", "Pottery"],
        "Type": ["Comb ware", "Kärki ware", "Axe", "Palstave", "Pyheensilta ware"],
        "Subtype": ["Pyheensilta", "Morby", None, None, "Pyheensilta"],
        "Site name": ["Riihi", "Riihi", "Kalliomäki", "Hovi", "Ranta"],
        "Municipality": ["Turku", "Turku", "Espoo", "Vantaa", "Turku"],
        "Viking period": [True, False, False, False, True],
        "Merovingian period": [False, True, False, False, False],
        "Crusade period": [False, False, False, True, False],
    })


def test_query_all_filters_none_returns_full_df_unchanged():
    df = _combo_sample_df()
    result = query(df)
    assert len(result) == len(df)
    assert list(result["Site id"]) == list(df["Site id"])


def test_query_text_only():
    result = query(_combo_sample_df(), text="riihi")
    assert set(result["Site id"]) == {1, 2}


def test_query_category_only():
    result = query(_combo_sample_df(), categories="Pottery")
    assert set(result["Site id"]) == {1, 2, 5}


def test_query_periods_only():
    result = query(_combo_sample_df(), periods="Viking period")
    assert set(result["Site id"]) == {1, 5}


def test_query_text_and_category_combined():
    result = query(_combo_sample_df(), text="ware", categories="Pottery")
    assert set(result["Site id"]) == {1, 2, 5}


def test_query_text_and_category_narrows_further():
    result = query(_combo_sample_df(), text="riihi", categories="Pottery")
    assert set(result["Site id"]) == {1, 2}


def test_query_all_three_filters_combined():
    result = query(
        _combo_sample_df(),
        text="riihi",
        categories="Pottery",
        periods="Viking period",
    )
    assert set(result["Site id"]) == {1}


def test_query_conflicting_filters_returns_empty():
    result = query(
        _combo_sample_df(),
        categories="Stone tools",
        periods="Viking period",
    )
    assert len(result) == 0


def test_query_mutually_exclusive_categories_and_text_returns_empty():
    result = query(
        _combo_sample_df(),
        text="axe",
        categories="Bronze objects",
    )
    assert len(result) == 0


def test_query_explicit_empty_categories_list_matches_nothing():
    result = query(_combo_sample_df(), categories=[])
    assert len(result) == 0


def test_query_explicit_empty_text_matches_nothing():
    result = query(_combo_sample_df(), text="")
    assert len(result) == 0


def test_query_row_order_preserved():
    result = query(_combo_sample_df(), categories="Pottery")
    assert list(result["Site id"]) == [1, 2, 5]  # original order, not sorted


def test_query_unknown_period_still_raises_key_error():
    with pytest.raises(KeyError):
        query(_combo_sample_df(), periods="Not A Real Period")


# --- query(): area filter ------------------------------------------------------

def _combo_sample_gdf_with_geometry():
    """Extends the combo fixture with real point geometry, in the
    CURRENT working CRS, for area-filter integration tests."""
    df = _combo_sample_df()
    geometry = [Point(0, 0), Point(1, 1), Point(50, 50), Point(2, 2), Point(0.5, 0.5)]
    return gpd.GeoDataFrame(df, geometry=geometry, crs=f"EPSG:{get_working_epsg()}")


def test_query_area_only():
    gdf = _combo_sample_gdf_with_geometry()
    box = Polygon([(-1, -1), (3, -1), (3, 3), (-1, 3)])  # covers ids 1,2,4,5; excludes 3
    result = query(gdf, area=box)
    assert set(result["Site id"]) == {1, 2, 4, 5}


def test_query_area_combined_with_category():
    gdf = _combo_sample_gdf_with_geometry()
    box = Polygon([(-1, -1), (3, -1), (3, 3), (-1, 3)])
    # area -> {1,2,4,5}; category "Pottery" -> {1,2,5}; intersection {1,2,5}
    result = query(gdf, categories="Pottery", area=box)
    assert set(result["Site id"]) == {1, 2, 5}


def test_query_area_combined_with_text_and_category():
    gdf = _combo_sample_gdf_with_geometry()
    box = Polygon([(-1, -1), (1.5, -1), (1.5, 1.5), (-1, 1.5)])  # covers only ids 1,2
    result = query(gdf, text="riihi", categories="Pottery", area=box)
    assert set(result["Site id"]) == {1, 2}


def test_query_area_excludes_everything_outside_box():
    gdf = _combo_sample_gdf_with_geometry()
    tiny_box = Polygon([(100, 100), (101, 100), (101, 101), (100, 101)])
    result = query(gdf, area=tiny_box)
    assert len(result) == 0


def test_query_area_none_skips_area_filter_entirely():
    gdf = _combo_sample_gdf_with_geometry()
    result = query(gdf, area=None)
    assert len(result) == len(gdf)


def test_query_area_predicate_within_vs_intersects():
    df = pd.DataFrame({"Site id": [1]})
    boundary_point_gdf = gpd.GeoDataFrame(
        df, geometry=[Point(10, 5)], crs=f"EPSG:{get_working_epsg()}"
    )
    box = Polygon([(0, 0), (10, 0), (10, 10), (0, 10)])

    result_intersects = query(boundary_point_gdf, area=box, area_predicate="intersects")
    result_within = query(boundary_point_gdf, area=box, area_predicate="within")

    assert len(result_intersects) == 1  # boundary point included
    assert len(result_within) == 0      # boundary point excluded

def test_search_explicit_empty_fields_list_matches_nothing():
    result = search_text(_sample_df(), "axe", fields=[])
    assert len(result) == 0


def test_search_fields_none_still_uses_default():
    result = search_text(_sample_df(), "axe", fields=None)
    assert len(result) == 1


# --- query(): search_fields parameter ---------------------------------------

def test_query_search_fields_scopes_search():
    df = _combo_sample_df()
    # "riihi" only appears in Site name -- scoping search to Subtype
    # only should find nothing.
    result = query(df, text="riihi", search_fields=["Subtype"])
    assert len(result) == 0


def test_query_search_fields_none_uses_default():
    df = _combo_sample_df()
    result_default = query(df, text="riihi")
    result_explicit_none = query(df, text="riihi", search_fields=None)
    assert list(result_default["Site id"]) == list(result_explicit_none["Site id"])


def test_query_search_fields_empty_list_matches_nothing():
    df = _combo_sample_df()
    result = query(df, text="riihi", search_fields=[])
    assert len(result) == 0


def test_query_search_fields_ignored_when_text_is_none():
    df = _combo_sample_df()
    # search_fields should have no effect at all when text=None, since
    # search_text() is never invoked in that case.
    result = query(df, text=None, search_fields=[])
    assert len(result) == len(df)


def test_searchable_field_options_includes_default_and_finnish_fields():
    from aada_explorer.query import SEARCHABLE_FIELD_OPTIONS
    assert set(DEFAULT_SEARCH_FIELDS) <= set(SEARCHABLE_FIELD_OPTIONS)
    assert set(FINNISH_TYPE_FIELDS) <= set(SEARCHABLE_FIELD_OPTIONS)