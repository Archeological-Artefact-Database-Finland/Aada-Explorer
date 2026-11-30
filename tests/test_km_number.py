"""
tests/test_km_number.py
==========================
Unit tests for aada_explorer.km_number: recognising and matching
museum accession-number ("KM number") search terms against
Collection / Main number / Subnumber.

Run with: pytest tests/test_km_number.py -v
"""

import pandas as pd
import pytest

from aada_explorer.km_number import (
    parse_km_number_term,
    km_number_mask,
    KmNumberQuery,
    COLLECTION_CODES,
)


# --- parse_km_number_term(): recognised formats -----------------------------

def test_collection_main_and_subnumber():
    result = parse_km_number_term("KM 6746_3")
    assert result == KmNumberQuery(collection="KM", main_number="6746", subnumber="3")


def test_collection_and_main_only():
    result = parse_km_number_term("KM 6746")
    assert result == KmNumberQuery(collection="KM", main_number="6746", subnumber=None)


def test_bare_main_and_subnumber_no_collection():
    result = parse_km_number_term("6746_3")
    assert result == KmNumberQuery(collection=None, main_number="6746", subnumber="3")


def test_bare_main_number_only():
    result = parse_km_number_term("6746")
    assert result == KmNumberQuery(collection=None, main_number="6746", subnumber=None)


def test_collection_code_matching_is_case_insensitive():
    result = parse_km_number_term("km 6746_3")
    assert result.collection == "KM"  # canonical README casing, not the lowercase input


@pytest.mark.parametrize("separator", ["_", ":", "-", ".", " "])
def test_all_accepted_subnumber_separators(separator):
    result = parse_km_number_term(f"KM 6746{separator}3")
    assert result == KmNumberQuery(collection="KM", main_number="6746", subnumber="3")


def test_leading_and_trailing_whitespace_is_trimmed():
    result = parse_km_number_term("  KM 6746_3  ")
    assert result == KmNumberQuery(collection="KM", main_number="6746", subnumber="3")


def test_multiword_collection_code_recognised():
    # "Lauri Nautela kok" is a real (if unusual) collection code with
    # spaces in it -- the whole thing merges into one search term
    # upstream in query_language.py, so it must be recognised here too.
    result = parse_km_number_term("Lauri Nautela kok 100_2")
    assert result == KmNumberQuery(collection="Lauri Nautela kok", main_number="100", subnumber="2")


def test_slash_containing_collection_code_recognised():
    result = parse_km_number_term("KARTT/VI 55")
    assert result == KmNumberQuery(collection="KARTT/VI", main_number="55", subnumber=None)


def test_all_readme_collection_codes_are_recognised():
    for code in COLLECTION_CODES:
        result = parse_km_number_term(f"{code} 1")
        assert result is not None, code
        assert result.collection == code, code


# --- parse_km_number_term(): rejected / non-accession-number input ------------

def test_no_digits_at_all_returns_none():
    assert parse_km_number_term("axe") is None
    assert parse_km_number_term("kirves") is None


def test_unrecognised_alphabetic_prefix_returns_none():
    # "Bronze" isn't a known collection code -- this must NOT be
    # misread as an accession-number lookup for main number 123.
    assert parse_km_number_term("Bronze123") is None


def test_empty_or_whitespace_only_returns_none():
    assert parse_km_number_term("") is None
    assert parse_km_number_term("   ") is None


# --- km_number_mask() -----------------------------------------------------------

def _sample_df():
    return pd.DataFrame({
        "Collection": ["KM", "KM", "TYA", "KM"],
        "Main number": ["6746", "6746", "6746", "9999"],
        "Subnumber": ["3", "4", "3", "1"],
    })


def test_mask_matches_collection_main_and_subnumber():
    query = KmNumberQuery(collection="KM", main_number="6746", subnumber="3")
    mask = km_number_mask(_sample_df(), query)
    assert list(mask) == [True, False, False, False]


def test_mask_without_subnumber_matches_all_subnumbers():
    query = KmNumberQuery(collection="KM", main_number="6746", subnumber=None)
    mask = km_number_mask(_sample_df(), query)
    assert list(mask) == [True, True, False, False]


def test_mask_without_collection_ignores_collection():
    query = KmNumberQuery(collection=None, main_number="6746", subnumber=None)
    mask = km_number_mask(_sample_df(), query)
    assert list(mask) == [True, True, True, False]


def test_mask_collection_comparison_is_case_insensitive():
    df = _sample_df()
    df["Collection"] = df["Collection"].str.lower()
    query = KmNumberQuery(collection="KM", main_number="6746", subnumber="3")
    mask = km_number_mask(df, query)
    assert list(mask) == [True, False, False, False]


def test_mask_no_match_returns_all_false():
    query = KmNumberQuery(collection="KM", main_number="1", subnumber=None)
    mask = km_number_mask(_sample_df(), query)
    assert not mask.any()


def test_mask_missing_main_number_column_always_raises():
    df = _sample_df().drop(columns=["Main number"])
    query = KmNumberQuery(collection=None, main_number="6746", subnumber=None)
    with pytest.raises(KeyError):
        km_number_mask(df, query)


def test_mask_missing_subnumber_column_raises_only_when_requested():
    df = _sample_df().drop(columns=["Subnumber"])

    query_no_sub = KmNumberQuery(collection=None, main_number="6746", subnumber=None)
    km_number_mask(df, query_no_sub)  # should NOT raise -- subnumber wasn't requested

    query_with_sub = KmNumberQuery(collection=None, main_number="6746", subnumber="3")
    with pytest.raises(KeyError):
        km_number_mask(df, query_with_sub)


def test_mask_missing_collection_column_raises_only_when_requested():
    df = _sample_df().drop(columns=["Collection"])

    query_no_collection = KmNumberQuery(collection=None, main_number="6746", subnumber=None)
    km_number_mask(df, query_no_collection)  # should NOT raise

    query_with_collection = KmNumberQuery(collection="KM", main_number="6746", subnumber=None)
    with pytest.raises(KeyError):
        km_number_mask(df, query_with_collection)


# --- trailing ".0" normalisation (defensive GeoPackage round-trip guard) -------

def test_mask_normalises_trailing_dot_zero_in_main_number():
    # Simulates a GeoPackage round-trip that promoted an integer-like
    # column to float, so "6746" comes back as 6746.0 -- see
    # _normalize_id_column()'s docstring for why this is defended
    # against even though it may never actually happen.
    df = pd.DataFrame({
        "Collection": ["KM"],
        "Main number": [6746.0],
        "Subnumber": ["3"],
    })
    query = KmNumberQuery(collection=None, main_number="6746", subnumber=None)
    mask = km_number_mask(df, query)
    assert list(mask) == [True]


def test_mask_normalises_trailing_dot_zero_in_subnumber():
    df = pd.DataFrame({
        "Collection": ["KM"],
        "Main number": ["6746"],
        "Subnumber": [3.0],
    })
    query = KmNumberQuery(collection=None, main_number="6746", subnumber="3")
    mask = km_number_mask(df, query)
    assert list(mask) == [True]


def test_mask_does_not_strip_a_genuine_decimal_that_isnt_dot_zero():
    # Only a trailing ".0" is stripped -- this isn't a general float
    # formatter, just a guard against the specific integer-promoted-to-
    # float failure mode.
    df = pd.DataFrame({
        "Collection": ["KM"],
        "Main number": ["6746.5"],
        "Subnumber": ["3"],
    })
    query = KmNumberQuery(collection=None, main_number="6746", subnumber=None)
    mask = km_number_mask(df, query)
    assert not mask.any()