"""
aada_explorer.query
=====================

Free-function search logic, kept separate from DataProvider so it's
directly testable/usable in a notebook without needing a GeoPackage on
disk, and so LocalCsvProvider.search() (and any future provider) can
delegate to a single shared implementation.

SEARCH SEMANTICS (documented per Phase 2.2 checklist item)
------------------------------------------------------------
- Case-insensitivity: both the query string and every searched field's
  values are lowercased via str.lower() before comparison. This is a
  simple ASCII-plus-Latin-1-style lower(), not locale-aware casefold();
  it is sufficient for AADA's Finnish text because Finnish orthography
  does not use the Turkish/Azeri dotted vs dotless I distinction that is
  the main case where .lower() and locale-aware casing diverge.
- Partial match: substring containment only (e.g. query "ware" matches
  "Comb ware"). No tokenization, no word-boundary anchoring, no fuzzy /
  edit-distance matching. A row matches if ANY of the searched fields
  contains the query as a substring (OR across fields).
- Empty or whitespace-only query returns zero rows, not the whole table
  -- an explicit "no results" rather than treating blank as "match all".
- Null/NaN values in a searched field never match (safely skipped).

DEFAULT FIELDS
---------------
Per the implementation plan, the default search fields are the English
Type / Subtype / Site name / Municipality columns:
    ["Type", "Subtype", "Site name", "Municipality"]
This does NOT include "Type (Finnish)" / "Subtype (Finnish)" by default.
Some AADA rows may only have one of the English/Finnish typology columns
reliably populated depending on artefact category (see Phase 1.3's
category-specific field mapping) -- if searches feel like they're missing
obvious matches, pass fields=DEFAULT_SEARCH_FIELDS + FINNISH_TYPE_FIELDS
explicitly, or extend the default; this is flagged as a decision point,
not settled here.
"""

from __future__ import annotations

from typing import List, Optional, Sequence

from .spatial import filter_by_area, DEFAULT_AREA_PREDICATE

import pandas as pd

DEFAULT_SEARCH_FIELDS: List[str] = ["Type", "Subtype", "Site name", "Municipality"]

# Convenience constant for callers who want to widen a search to also
# cover the Finnish-named typology columns; not included in
# DEFAULT_SEARCH_FIELDS itself (see module docstring).
FINNISH_TYPE_FIELDS: List[str] = ["Type (Finnish)", "Subtype (Finnish)"]


def search_text(
    df: pd.DataFrame,
    query: str,
    fields: Optional[Sequence[str]] = None,
) -> pd.DataFrame:
    """
    Case-insensitive, partial-match text search across one or more columns.

    Parameters
    ----------
    df : pd.DataFrame
        Table to search (a GeoDataFrame works too, since it's a
        DataFrame subclass -- geometry column is untouched).
    query : str
        Search string. Matched as a case-insensitive substring against
        each field in `fields`. Empty/whitespace-only -> zero rows.
    fields : sequence of str, optional
        Columns to search. Defaults to DEFAULT_SEARCH_FIELDS
        (Type, Subtype, Site name, Municipality) if not given.

    Returns
    -------
    pd.DataFrame
        Subset of df where at least one requested field contains the
        query as a case-insensitive substring. Row order preserved.

    Raises
    ------
    KeyError
        If any requested field is not a column in df.
    """
    search_fields = list(fields) if fields else list(DEFAULT_SEARCH_FIELDS)

    missing = [f for f in search_fields if f not in df.columns]
    if missing:
        raise KeyError(f"search_text() field(s) not present in data: {missing}")

    if query is None or not query.strip():
        return df.iloc[0:0].copy()

    query_lower = query.strip().lower()

    mask = pd.Series(False, index=df.index)
    for field in search_fields:
        col = df[field].astype("string").str.lower()
        mask = mask | col.str.contains(query_lower, na=False, regex=False)

    return df.loc[mask].copy()

def filter_by_category(
    df: pd.DataFrame,
    categories,
) -> pd.DataFrame:
    """
    Return rows whose Category matches one or more requested values.

    Parameters
    ----------
    df : pd.DataFrame
        Table to filter (a GeoDataFrame works too).
    categories : str or sequence of str
        One category name, or a list of category names. Matching is
        case-insensitive and exact (not substring/partial) -- Category
        is a controlled-vocabulary field, unlike the free-text fields
        search_text() operates on, so exact matching is the correct
        default here.

    Returns
    -------
    pd.DataFrame
        Subset of df where Category matches (case-insensitively) one of
        the requested values. Row order preserved. Empty categories
        input, or no matches, both return zero rows.

    Raises
    ------
    KeyError
        If df has no 'Category' column.
    """
    if "Category" not in df.columns:
        raise KeyError("filter_by_category() requires a 'Category' column")

    if isinstance(categories, str):
        categories = [categories]
    if not categories:
        return df.iloc[0:0].copy()

    wanted = {c.strip().lower() for c in categories}
    col_lower = df["Category"].astype("string").str.lower()
    mask = col_lower.isin(wanted)

    return df.loc[mask].copy()

# Add to the top of aada_explorer/query.py, alongside the existing imports:
from .temporal import filter_by_period


def query(
    df: pd.DataFrame,
    text: Optional[str] = None,
    categories=None,
    periods=None,
    area=None,
    area_predicate: str = DEFAULT_AREA_PREDICATE,
) -> pd.DataFrame:
    """
    Combined search/category/temporal/area query with AND logic across
    the filters that are actually supplied.

    Parameters
    ----------
    df : pd.DataFrame
        Table to query (a GeoDataFrame works too -- REQUIRED to be one,
        with a 'geometry' column in EPSG:4326, if `area` is supplied).
    text : str, optional
        Passed to search_text() if not None. See search_text()'s own
        docstring for its empty-string contract.
    categories : str or sequence of str, optional
        Passed to filter_by_category() if not None.
    periods : str or sequence of str, optional
        Passed to filter_by_period() if not None.
    area : shapely.geometry.Polygon or MultiPolygon, optional
        Passed to filter_by_area() if not None. df must be a
        GeoDataFrame with geometry already in EPSG:4326 -- see
        aada_explorer.spatial.filter_by_area's CRS CONTRACT for why this
        function does not reproject anything on the caller's behalf.
    area_predicate : {"intersects", "within"}
        Passed to filter_by_area() if `area` is supplied. Ignored
        otherwise. Defaults to "intersects".

    Returns
    -------
    pd.DataFrame
        Rows satisfying ALL supplied filters (AND logic). If every
        filter argument is None, returns df unchanged (a copy). Row
        order preserved throughout.

    Raises
    ------
    KeyError, ValueError, TypeError
        Propagated from whichever underlying filter raised it.
    """
    result = df

    if text is not None:
        result = search_text(result, text)

    if categories is not None:
        result = filter_by_category(result, categories)

    if periods is not None:
        result = filter_by_period(result, periods)

    if area is not None:
        result = filter_by_area(result, area, predicate=area_predicate)

    return result.copy()