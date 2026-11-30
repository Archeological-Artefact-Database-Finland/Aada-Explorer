"""
aada_explorer.temporal
========================

Period-bucket filtering and timeline density helpers (Phase 2.4).

SCOPE / DIVISION OF RESPONSIBILITY
------------------------------------
- filter_by_period(df, periods): operates ONLY on the boolean period-flag
  columns already defined in schema.DATING_PERIOD_FIELDS (m1..r2, Mon1..6,
  Preroman IA..Crusade period, 1100-1300, 1400-1500). A row with none of
  these flags set simply will not match any period filter -- that is
  correct behaviour for a filter, not a gap to patch here.
- get_period_density(df): drives the timeline widget's density markers,
  which needs to represent EVERY row, including rows with no boolean flag
  set at all. For those rows, this function falls back to Phase +
  Ajoitusperuste (see "STONE AGE / BRONZE AGE FALLBACK" below).

WHY THE FALLBACK IS NEEDED
----------------------------
The fine-grained Iron Age columns (Preroman IA .. Crusade period,
1100-1300, 1400-1500) and the coarser r1/r2 flags cover the Iron Age
reasonably densely. Stone Age and Bronze Age rows are mostly represented
by coarser flags (m1..n4, p1/p2, Mon1..Mon6), per the AADA README's own
dating-code table -- but nothing guarantees every Stone/Bronze Age row
has one of those flags populated; some rows may only carry a free-text
Ajoitusperuste (dating criterion) value and a Phase code.

STONE AGE / BRONZE AGE FALLBACK (the checklist decision)
------------------------------------------------------------
For any row where NONE of DATING_PERIOD_FIELDS is True.
get_period_density buckets it as:
  - "{Phase label} — {Ajoitusperuste text}" if Ajoitusperuste is populated
    (groups rows by their actual stated dating criterion, e.g. multiple
    "Stone Age — typology" rows collapse into one density bucket)
  - "{Phase label} (unspecified)" if Ajoitusperuste is also null/blank

This is a judgment call, not a settled design -- it surfaces every row
somewhere on the timeline rather than silently excluding unflagged rows,
but the resulting buckets are coarser and less precise than the flagged
Iron Age buckets. Revisit once Phase 1.3's real-data cross-check clarifies
how often Stone/Bronze Age rows actually lack any boolean flag.

CHRONOLOGICAL ORDERING CAVEAT
--------------------------------
PERIOD_ORDER below places every DATING_PERIOD_FIELDS column in one best-
effort chronological sequence using the start years given in the AADA
README's dating-code table. Note that this ordering mixes columns at
different granularities that may overlap in the real data -- e.g. r1
("Early Iron Age", 500BC-400AD, a coarse flag) covers the same span as
the finer Preroman IA / Early Roman IA / Late Roman IA columns, and
Mon1-Mon6 (Montelius sub-periods) subdivide p1/p2. A row could plausibly
have both a coarse and a fine flag set for the same actual date range.
PERIOD_ORDER is meant only for a left-to-right timeline axis ordering,
not as a claim that these categories are mutually exclusive.
"""

from __future__ import annotations

import warnings
from typing import Dict, List, Optional, Sequence, Union

import pandas as pd

from .schema import DATING_PERIOD_FIELDS, DATING_CRITERION_FIELD

# ---------------------------------------------------------------------------
# Chronological ordering (see CHRONOLOGICAL ORDERING CAVEAT above)
# ---------------------------------------------------------------------------

PERIOD_ORDER: List[str] = [
    "m1", "m2", "m3",
    "n1", "n2", "n3", "n4",
    "p1",
    "Mon1", "Mon2", "Mon3",
    "p2",
    "Mon4", "Mon5", "Mon6",
    "r1",
    "Preroman IA", "Early Roman IA", "Late Roman IA",
    "Migration period", "Merovingian period", "Viking period",
    "Crusade period", "1100-1300", "1400-1500",
    "r2",
]

# Display order for era-selector UI buttons (chronological).
ERA_ORDER: List[str] = ["Stone Age", "Bronze Age", "Iron Age"]

# Sanity check: PERIOD_ORDER and DATING_PERIOD_FIELDS must contain exactly
# the same set of columns (order may differ; membership must not).
assert set(PERIOD_ORDER) == set(DATING_PERIOD_FIELDS), (
    "PERIOD_ORDER must be a reordering of schema.DATING_PERIOD_FIELDS, "
    f"missing={set(DATING_PERIOD_FIELDS) - set(PERIOD_ORDER)}, "
    f"extra={set(PERIOD_ORDER) - set(DATING_PERIOD_FIELDS)}"
)

PHASE_LABELS: Dict[str, str] = {
    "SA": "Stone Age",
    "BA": "Bronze Age",
    "IA": "Iron Age",
}

PERIOD_TIMES: Dict[str, str] = {
    "m1" : "Early Mesolithic: 8900-8200 BC",
    "m2" : "Middle Mesolithic: 8200-6200 BC",
    "m3" : "Late Mesolithic: 6200-5100 BC",
    "n1": "Early Neolithic: 5100-3900 BC",
    "n2": "Middle Neolithic: 3900-2900 BC",
    "n3" : "Late Neolithic: 2900-2400 BC",
    "n4" : "Final Neolithic: 2400-1700 BC",
    "p1" : "Early Bronze Age (Montelius I-III): 1700-1100 BC",
    "Mon1" : "Montelius Bronze Age sub-period 1", 
    "Mon2" : "Montelius Bronze Age sub-period 2", 
    "Mon3" : "Montelius Bronze Age sub-period 3",
    "p2" : "Late Bronze Age (Montelius IV-VI): 1100-500 BC",
    "Mon4" : "Montelius Bronze Age sub-period 4", 
    "Mon5" : "Montelius Bronze Age sub-period 5", 
    "Mon6" : "Montelius Bronze Age sub-period 6",
    "r1" : "Early Iron Age (Pre-Roman through Late Roman): 500 BC-400 AD",
    "Preroman IA" : "Pre-Roman Iron Age: 500-1 BC", 
    "Early Roman IA" : "Early Roman Iron Age: 0-200 AD", 
    "Late Roman IA" : "Late Roman Iron Age: 200-400 AD",
    "Migration period" : "Migration period: 400-600 AD", 
    "Merovingian period" : "Merovingian period: 600-800 AD", 
    "Viking period" : "Viking period: 800-1050 AD",
    "Crusade period" : "Crusade period 1050-1150/1300 AD", 
    "1100-1300" : "1100-1300 AD",
    "1400-1500" : "1400-1500 AD",
    "r2" : "Late Iron Age (Merovingian through Medieval): 600-1530 AD"
}

# ---------------------------------------------------------------------------
# ERA_PERIODS -- broad-era grouping of PERIOD_ORDER columns
# ---------------------------------------------------------------------------
#
# Lets a UI offer "select the whole Stone Age / Bronze Age / Iron Age"
# as a single click, for users who aren't familiar with (or don't care
# to distinguish between) the finer-grained sub-period columns. Derived
# directly from the AADA README's own dating-code table -- the same
# source PERIOD_ORDER itself was built from -- so the three era lists
# below use exactly the columns that table associates with each period.
#
# The module-level assertion after this dict guarantees ERA_PERIODS
# exactly partitions PERIOD_ORDER (every column assigned to exactly one
# era, no gaps, no overlaps) -- if PERIOD_ORDER is ever extended without
# updating ERA_PERIODS to match, that assertion fails loudly at import
# time rather than letting the era buttons silently miss a column.

ERA_PERIODS: Dict[str, List[str]] = {
    "Stone Age": ["m1", "m2", "m3", "n1", "n2", "n3", "n4"],
    "Bronze Age": ["p1", "Mon1", "Mon2", "Mon3", "p2", "Mon4", "Mon5", "Mon6"],
    "Iron Age": [
        "r1",
        "Preroman IA", "Early Roman IA", "Late Roman IA",
        "Migration period", "Merovingian period", "Viking period",
        "Crusade period", "1100-1300", "1400-1500",
        "r2",
    ],
}

_era_periods_flat = [p for periods in ERA_PERIODS.values() for p in periods]
assert set(_era_periods_flat) == set(PERIOD_ORDER), (
    "ERA_PERIODS must exactly partition PERIOD_ORDER: "
    f"missing from ERA_PERIODS={set(PERIOD_ORDER) - set(_era_periods_flat)}, "
    f"extra in ERA_PERIODS={set(_era_periods_flat) - set(PERIOD_ORDER)}"
)
assert len(_era_periods_flat) == len(set(_era_periods_flat)), (
    "ERA_PERIODS has a period column listed under more than one era"
)
assert set(ERA_ORDER) == set(ERA_PERIODS.keys()), (
    "ERA_ORDER must list exactly the same eras as ERA_PERIODS's keys"
)


def get_periods_for_era(era_name: str) -> List[str]:
    """
    Return the list of PERIOD_ORDER column names belonging to a given
    broad era ("Stone Age", "Bronze Age", or "Iron Age"), in PERIOD_ORDER
    order (not ERA_PERIODS's own dict insertion order, which doesn't
    matter but this does, for consistent UI marker ordering).

    Raises
    ------
    KeyError
        If era_name is not one of ERA_PERIODS's keys.
    """
    if era_name not in ERA_PERIODS:
        raise KeyError(
            f"get_periods_for_era() got unrecognised era '{era_name}'; "
            f"expected one of {ERA_ORDER}"
        )
    era_set = set(ERA_PERIODS[era_name])
    return [p for p in PERIOD_ORDER if p in era_set]


def get_era_for_period(period_name: str) -> str:
    """
    Reverse lookup: return the broad era name a given PERIOD_ORDER
    column belongs to.

    Raises
    ------
    KeyError
        If period_name is not a recognised PERIOD_ORDER column.
    """
    if period_name not in PERIOD_ORDER:
        raise KeyError(
            f"get_era_for_period() got unrecognised period column "
            f"'{period_name}'; expected one of schema.DATING_PERIOD_FIELDS"
        )
    for era_name, periods in ERA_PERIODS.items():
        if period_name in periods:
            return era_name
    raise AssertionError(
        f"Unreachable: '{period_name}' is in PERIOD_ORDER but not found in "
        "any ERA_PERIODS entry -- this should be impossible given the "
        "module-level partition assertion above; if you see this, "
        "ERA_PERIODS and PERIOD_ORDER have gone out of sync."
    )


# ---------------------------------------------------------------------------
# filter_by_period -- strictly boolean-flag based
# ---------------------------------------------------------------------------

def filter_by_period(
    df: pd.DataFrame,
    periods: Union[str, Sequence[str]],
) -> pd.DataFrame:
    """
    Return rows where ANY of the requested boolean period-flag columns
    is True.

    Parameters
    ----------
    df : pd.DataFrame
        Table to filter (a GeoDataFrame works too).
    periods : str or sequence of str
        One or more column names from schema.DATING_PERIOD_FIELDS
        (e.g. "Viking period", "m1", "p2").

    Returns
    -------
    pd.DataFrame
        Subset of df where at least one requested period flag is True.
        Row order preserved. Rows with no flags set at all (across the
        WHOLE schema, not just the requested periods) are excluded here
        by design -- see get_period_density() for how such rows are
        still represented on the timeline widget.

    Raises
    ------
    KeyError
        If any requested period name is not a recognised column in
        schema.DATING_PERIOD_FIELDS at all (a genuine typo/invalid name).
        A period name that IS valid but simply absent as a column in
        this particular df is NOT an error -- it contributes zero
        matches for that period (with a warning), consistent with
        data_provider.LocalCsvProvider.filter_by_temporal_range.
    """
    if isinstance(periods, str):
        periods = [periods]
    if not periods:
        return df.iloc[0:0].copy()

    unknown = [p for p in periods if p not in DATING_PERIOD_FIELDS]
    if unknown:
        raise KeyError(
            f"filter_by_period() got unrecognised period column(s) "
            f"{unknown}; expected values from schema.DATING_PERIOD_FIELDS"
        )

    mask = pd.Series(False, index=df.index)
    for period in periods:
        if period not in df.columns:
            warnings.warn(
                f"filter_by_period(): period column '{period}' is valid "
                "but not present in this dataset; contributing zero "
                "matches for it.",
                stacklevel=2,
            )
            continue
        flag = df[period]
        mask = mask | flag.fillna(False).astype(bool)

    return df.loc[mask].copy()


# ---------------------------------------------------------------------------
# get_period_density -- for the timeline widget's density markers
# ---------------------------------------------------------------------------

def _no_flags_mask(df: pd.DataFrame) -> pd.Series:
    """True for rows where every present DATING_PERIOD_FIELDS column is
    False/NaN (i.e. the row has no boolean period flag set at all)."""
    present_period_cols = [c for c in DATING_PERIOD_FIELDS if c in df.columns]
    if not present_period_cols:
        # No period columns exist in this df at all -> every row counts
        # as "no flags set".
        return pd.Series(True, index=df.index)

    any_flag = pd.Series(False, index=df.index)
    for col in present_period_cols:
        any_flag = any_flag | df[col].fillna(False).astype(bool)
    return ~any_flag


def _fallback_bucket_label(row: pd.Series) -> str:
    """
    Build the Phase + Ajoitusperuste fallback bucket label for a single
    row with no boolean period flags set. See module docstring's
    "STONE AGE / BRONZE AGE FALLBACK" section for the rationale.
    """
    phase_code = row.get("Phase")
    phase_label = PHASE_LABELS.get(phase_code, str(phase_code) if pd.notna(phase_code) else "Unknown phase")

    criterion = row.get(DATING_CRITERION_FIELD) if DATING_CRITERION_FIELD in row.index else None
    if pd.notna(criterion) and str(criterion).strip():
        return f"{phase_label} — {str(criterion).strip()}"
    return f"{phase_label} (unspecified)"


def get_period_density(
    df: pd.DataFrame,
    periods: Optional[Sequence[str]] = None,
    *,
    include_unspecified: bool = True,
) -> "pd.Series":
    """
    Count rows per period bucket, for the timeline widget's density
    markers.

    Parameters
    ----------
    df : pd.DataFrame
        Table to summarise.
    periods : sequence of str, optional
        Subset (and/or ordering) of DATING_PERIOD_FIELDS to count.
        Defaults to PERIOD_ORDER (every period column, chronologically
        ordered -- see the module's CHRONOLOGICAL ORDERING CAVEAT).
    include_unspecified : bool, default True
        If True, also include fallback buckets (see module docstring)
        for rows with no boolean period flag set at all, appended after
        the flagged buckets. If False, such rows are simply not counted
        anywhere (matches filter_by_period's strict behaviour).

    Returns
    -------
    pd.Series
        Index = bucket label (period column name, or a fallback label
        like "Stone Age — typology" / "Stone Age (unspecified)"),
        values = row count. Ordered: flagged periods first (in
        `periods` order), fallback buckets last, sorted by descending
        count within the fallback group.
    """
    period_cols = list(periods) if periods is not None else list(PERIOD_ORDER)

    unknown = [p for p in period_cols if p not in DATING_PERIOD_FIELDS]
    if unknown:
        raise KeyError(
            f"get_period_density() got unrecognised period column(s) "
            f"{unknown}; expected values from schema.DATING_PERIOD_FIELDS"
        )

    counts: Dict[str, int] = {}
    for col in period_cols:
        if col not in df.columns:
            warnings.warn(
                f"get_period_density(): period column '{col}' is valid "
                "but not present in this dataset; reporting a count of 0.",
                stacklevel=2,
            )
            counts[col] = 0
            continue
        counts[col] = int(df[col].fillna(False).astype(bool).sum())

    if include_unspecified:
        unflagged_mask = _no_flags_mask(df)
        if unflagged_mask.any():
            unflagged_rows = df.loc[unflagged_mask]
            fallback_labels = unflagged_rows.apply(_fallback_bucket_label, axis=1)
            fallback_counts = fallback_labels.value_counts()
            for label, count in fallback_counts.sort_values(ascending=False).items():
                counts[label] = int(count)

    return pd.Series(counts, name="count")