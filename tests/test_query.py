"""
tests/test_query.py
=====================
Unit tests for aada_explorer.query.search_text.

Run with: pytest tests/test_query.py -v
"""

import pandas as pd
import pytest

from shapely.geometry import Polygon

from aada_explorer.query import search_text, DEFAULT_SEARCH_FIELDS, FINNISH_TYPE_FIELDS, filter_by_category, query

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


# --- query(): all filters empty -------------------------------------------

def test_query_all_filters_none_returns_full_df_unchanged():
    df = _combo_sample_df()
    result = query(df)
    assert len(result) == len(df)
    assert list(result["Site id"]) == list(df["Site id"])


# --- query(): single filter at a time (sanity check against 2.2-2.4) -----

def test_query_text_only():
    result = query(_combo_sample_df(), text="riihi")
    assert set(result["Site id"]) == {1, 2}


def test_query_category_only():
    result = query(_combo_sample_df(), categories="Pottery")
    assert set(result["Site id"]) == {1, 2, 5}


def test_query_periods_only():
    result = query(_combo_sample_df(), periods="Viking period")
    assert set(result["Site id"]) == {1, 5}


# --- query(): combined AND logic ------------------------------------------

def test_query_text_and_category_combined():
    # "ware" matches rows 1, 2, 5 (Type contains "ware"); category
    # "Pottery" also matches 1, 2, 5 -- intersection is still 1, 2, 5
    result = query(_combo_sample_df(), text="ware", categories="Pottery")
    assert set(result["Site id"]) == {1, 2, 5}


def test_query_text_and_category_narrows_further():
    # "riihi" (site name) matches rows 1, 2; category "Pottery" matches
    # 1, 2, 5 -- intersection is 1, 2
    result = query(_combo_sample_df(), text="riihi", categories="Pottery")
    assert set(result["Site id"]) == {1, 2}


def test_query_all_three_filters_combined():
    # text "riihi" -> {1, 2}; categories "Pottery" -> {1, 2, 5};
    # periods "Viking period" -> {1, 5}
    # Intersection of all three -> {1}
    result = query(
        _combo_sample_df(),
        text="riihi",
        categories="Pottery",
        periods="Viking period",
    )
    assert set(result["Site id"]) == {1}


def test_query_conflicting_filters_returns_empty():
    # Category "Stone tools" is only row 3, which has no period flags
    # set at all -- combined with any period filter, no row can satisfy
    # both, so this should be empty.
    result = query(
        _combo_sample_df(),
        categories="Stone tools",
        periods="Viking period",
    )
    assert len(result) == 0


def test_query_mutually_exclusive_categories_and_text_returns_empty():
    # "axe" only appears on row 3 (Stone tools); requesting category
    # "Bronze objects" at the same time can never match.
    result = query(
        _combo_sample_df(),
        text="axe",
        categories="Bronze objects",
    )
    assert len(result) == 0


def test_query_explicit_empty_categories_list_matches_nothing():
    # Distinguish "categories=None" (skip filter) from "categories=[]"
    # (explicit empty selection -> filter_by_category's own contract:
    # match nothing).
    result = query(_combo_sample_df(), categories=[])
    assert len(result) == 0


def test_query_explicit_empty_text_matches_nothing():
    # Same distinction for text: text=None skips the filter entirely,
    # but text="" is an explicit empty query -> search_text's own
    # contract of zero rows applies.
    result = query(_combo_sample_df(), text="")
    assert len(result) == 0


def test_query_row_order_preserved():
    result = query(_combo_sample_df(), categories="Pottery")
    assert list(result["Site id"]) == [1, 2, 5]  # original order, not sorted


def test_query_unknown_period_still_raises_key_error():
    with pytest.raises(KeyError):
        query(_combo_sample_df(), periods="Not A Real Period")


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
    # Rows 2 and 4 have None in Subtype / Subtype (Finnish); searching
    # those fields should not raise and should just skip null cells.
    result = search_text(_sample_df(), "morby", fields=["Subtype"])
    assert len(result) == 1
    assert result.iloc[0]["Type"] == "Kärki ware"


def test_search_unknown_field_raises_key_error():
    with pytest.raises(KeyError):
        search_text(_sample_df(), "axe", fields=["Not A Real Column"])


# --- Finnish vs. English field variant coverage ---------------------------

def test_search_default_fields_do_not_match_finnish_only_terms():
    # "Kampakeramiikka" only appears in Type (Finnish), which is NOT in
    # DEFAULT_SEARCH_FIELDS -- default search should miss it.
    result = search_text(_sample_df(), "kampakeramiikka")
    assert len(result) == 0


def test_search_english_field_variant_matches_by_default():
    # "Comb ware" is in the default English Type column.
    result = search_text(_sample_df(), "comb ware")
    assert len(result) == 1
    assert result.iloc[0]["Site id"] == 1


def test_search_finnish_field_variant_matches_when_explicitly_requested():
    # Same underlying artefact, Finnish name, explicit Finnish field list.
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
    # Widen the search to cover both English and Finnish typology columns
    # at once, as suggested in the module docstring.
    combined_fields = DEFAULT_SEARCH_FIELDS + FINNISH_TYPE_FIELDS
    result_en = search_text(_sample_df(), "axe", fields=combined_fields)
    # Use a term that is NOT a substring of any other row's Finnish
    # fields, to isolate a single match rather than accidentally
    # exercising Finnish's compounding behaviour (see test above for that).
    result_fi = search_text(_sample_df(), "olkakirves", fields=combined_fields)
    assert len(result_en) == 1
    assert len(result_fi) == 1
    assert result_en.iloc[0]["Site id"] == 2
    assert result_fi.iloc[0]["Site id"] == 4


def test_search_finnish_diacritics_case_insensitive():
    # Ä/ä should still match case-insensitively via plain .lower()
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


def _combo_sample_gdf_with_geometry():
    """Extends the Phase 2.5 combo fixture with real point geometry, for
    area-filter integration tests."""
    import geopandas as gpd
    from aada_explorer.geometry import WORKING_EPSG
    from shapely.geometry import Point

    df = _combo_sample_df()
    # Site ids 1..5 -- deliberately spread so an area filter can isolate
    # a meaningful subset, distinct from the text/category subsets.
    geometry = [Point(0, 0), Point(1, 1), Point(50, 50), Point(2, 2), Point(0.5, 0.5)]
    return gpd.GeoDataFrame(df, geometry=geometry, crs=f"EPSG:{WORKING_EPSG}")


# --- query(): area filter ------------------------------------------------------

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
    # text "riihi" -> {1,2}; categories "Pottery" -> {1,2,5}; area -> {1,2}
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
    import geopandas as gpd
    from aada_explorer.geometry import WORKING_EPSG
    from shapely.geometry import Point

    df = pd.DataFrame({"Site id": [1]})
    boundary_point_gdf = gpd.GeoDataFrame(df, geometry=[Point(10, 5)], crs=f"EPSG:{WORKING_EPSG}")
    box = Polygon([(0, 0), (10, 0), (10, 10), (0, 10)])

    result_intersects = query(boundary_point_gdf, area=box, area_predicate="intersects")
    result_within = query(boundary_point_gdf, area=box, area_predicate="within")

    assert len(result_intersects) == 1  # boundary point included
    assert len(result_within) == 0      # boundary point excluded