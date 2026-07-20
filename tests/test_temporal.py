"""
tests/test_temporal.py
========================
Unit tests for aada_explorer.temporal.

Run with: pytest tests/test_temporal.py -v
"""

import pandas as pd
import pytest

from aada_explorer.temporal import (
    filter_by_period,
    get_period_density,
    PERIOD_ORDER,
    ERA_PERIODS,
    ERA_ORDER,
    get_periods_for_era,
    get_era_for_period
)


def _sample_df():
    return pd.DataFrame({
        "Phase": ["IA", "IA", "SA", "BA", "IA"],
        "Site id": [1, 2, 3, 4, 5],
        "Category": ["Pottery", "Iron artefacts", "Stone tools", "Bronze objects", "Beads"],
        "Ajoitusperuste": [None, None, "typology", None, None],
        # Row 0: flagged across MULTIPLE periods (Viking + Crusade)
        "Viking period": [True, False, False, False, False],
        "Merovingian period": [False, False, False, False, False],
        "Crusade period": [True, False, False, False, False],
        # Row 1: single flag
        "Migration period": [False, True, False, False, False],
        # Row 2 (Stone Age): NO boolean flags set at all, but has Ajoitusperuste
        "m1": [False, False, False, False, False],
        "n1": [False, False, False, False, False],
        # Row 3 (Bronze Age): NO boolean flags set, NO Ajoitusperuste either
        "p1": [False, False, False, False, False],
        "p2": [False, False, False, False, False],
        # Row 4: single flag, different column
        "1100-1300": [False, False, False, False, True],
    })


# --- filter_by_period() ---------------------------------------------------

def test_filter_by_period_row_flagged_across_multiple_periods():
    # Row 0 has BOTH Viking period and Crusade period True -- requesting
    # either one should return it exactly once (not duplicated).
    result = filter_by_period(_sample_df(), "Viking period")
    assert len(result) == 1
    assert result.iloc[0]["Site id"] == 1

    result2 = filter_by_period(_sample_df(), "Crusade period")
    assert len(result2) == 1
    assert result2.iloc[0]["Site id"] == 1


def test_filter_by_period_or_across_multiple_requested_periods():
    # Viking OR Migration -> rows 0 and 1
    result = filter_by_period(_sample_df(), ["Viking period", "Migration period"])
    assert len(result) == 2
    assert set(result["Site id"]) == {1, 2}


def test_filter_by_period_rows_with_no_flags_are_excluded():
    # Rows 2 and 3 have no boolean flags set at all -- filter_by_period
    # should never surface them, regardless of which period is queried,
    # since it only checks boolean columns (by design; see module docstring).
    result = filter_by_period(_sample_df(), PERIOD_ORDER)
    assert 3 not in result["Site id"].values  # Bronze Age, no flags, no Ajoitusperuste
    assert 4 not in result["Site id"].values  # Stone Age, no flags (Ajoitusperuste doesn't count)


def test_filter_by_period_empty_result():
    result = filter_by_period(_sample_df(), "Merovingian period")
    assert len(result) == 0


def test_filter_by_period_unknown_column_raises_key_error():
    with pytest.raises(KeyError):
        filter_by_period(_sample_df(), "Not A Real Period")


def test_filter_by_period_empty_list_returns_empty():
    result = filter_by_period(_sample_df(), [])
    assert len(result) == 0


def test_filter_by_period_valid_but_absent_column_warns_not_raises():
    df = _sample_df().drop(columns=["Viking period"])
    with pytest.warns(UserWarning):
        result = filter_by_period(df, "Viking period")
    assert len(result) == 0


# --- get_period_density() -------------------------------------------------

def test_density_counts_flagged_periods_correctly():
    density = get_period_density(_sample_df(), include_unspecified=False)
    assert density["Viking period"] == 1
    assert density["Crusade period"] == 1
    assert density["Migration period"] == 1
    assert density["1100-1300"] == 1
    assert density["Merovingian period"] == 0


def test_density_row_with_multiple_flags_counts_in_both_buckets():
    # Row 0 is flagged True for BOTH Viking period and Crusade period --
    # it should be counted once in EACH bucket (density markers are
    # per-period counts, not a partition of rows).
    density = get_period_density(_sample_df(), include_unspecified=False)
    assert density["Viking period"] == 1
    assert density["Crusade period"] == 1


def test_density_includes_unspecified_fallback_by_default():
    density = get_period_density(_sample_df())
    # Row 2 (Stone Age, has Ajoitusperuste="typology") -> "Stone Age — typology"
    assert "Stone Age — typology" in density.index
    assert density["Stone Age — typology"] == 1
    # Row 3 (Bronze Age, no Ajoitusperuste) -> "Bronze Age (unspecified)"
    assert "Bronze Age (unspecified)" in density.index
    assert density["Bronze Age (unspecified)"] == 1


def test_density_excludes_unspecified_when_disabled():
    density = get_period_density(_sample_df(), include_unspecified=False)
    assert "Stone Age — typology" not in density.index
    assert "Bronze Age (unspecified)" not in density.index


def test_density_with_custom_period_subset():
    density = get_period_density(
        _sample_df(), periods=["Viking period", "Crusade period"], include_unspecified=False
    )
    assert set(density.index) == {"Viking period", "Crusade period"}


def test_density_unknown_period_raises_key_error():
    with pytest.raises(KeyError):
        get_period_density(_sample_df(), periods=["Not A Real Period"])


def test_density_valid_but_absent_column_warns_and_reports_zero():
    df = _sample_df().drop(columns=["Migration period"])
    with pytest.warns(UserWarning):
        density = get_period_density(df, include_unspecified=False)
    assert density["Migration period"] == 0

# --- ERA_PERIODS structural integrity ------------------------------------------

def test_era_periods_exactly_partitions_period_order():
    flattened = [p for periods in ERA_PERIODS.values() for p in periods]
    assert set(flattened) == set(PERIOD_ORDER)
    assert len(flattened) == len(set(flattened))  # no column listed twice


def test_era_order_matches_era_periods_keys():
    assert set(ERA_ORDER) == set(ERA_PERIODS.keys())


def test_era_order_is_chronological():
    assert ERA_ORDER == ["Stone Age", "Bronze Age", "Iron Age"]


# --- get_periods_for_era() -----------------------------------------------------

def test_get_periods_for_era_stone_age():
    periods = get_periods_for_era("Stone Age")
    assert "m1" in periods
    assert "n4" in periods
    assert "Viking period" not in periods


def test_get_periods_for_era_iron_age():
    periods = get_periods_for_era("Iron Age")
    assert "Viking period" in periods
    assert "r1" in periods
    assert "m1" not in periods


def test_get_periods_for_era_preserves_period_order_sequence():
    periods = get_periods_for_era("Bronze Age")
    # Should appear in the same relative order as in PERIOD_ORDER, not
    # ERA_PERIODS's own dict insertion order.
    expected_order = [p for p in PERIOD_ORDER if p in ERA_PERIODS["Bronze Age"]]
    assert periods == expected_order


def test_get_periods_for_era_unknown_era_raises_key_error():
    with pytest.raises(KeyError):
        get_periods_for_era("Not A Real Era")


# --- get_era_for_period() (reverse lookup) -------------------------------------

def test_get_era_for_period_known_periods():
    assert get_era_for_period("m1") == "Stone Age"
    assert get_era_for_period("p2") == "Bronze Age"
    assert get_era_for_period("Viking period") == "Iron Age"


def test_get_era_for_period_unknown_period_raises_key_error():
    with pytest.raises(KeyError):
        get_era_for_period("Not A Real Period")


def test_get_era_for_period_is_consistent_with_get_periods_for_era():
    # Round-trip check: every period in every era's list should map back
    # to that same era via the reverse lookup.
    for era_name in ERA_ORDER:
        for period in get_periods_for_era(era_name):
            assert get_era_for_period(period) == era_name