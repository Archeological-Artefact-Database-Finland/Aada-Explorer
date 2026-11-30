"""
aada_explorer.query
=====================

Free-function search logic, kept separate from DataProvider so it's
directly testable/usable in a notebook without needing a GeoPackage on
disk, and so LocalCsvProvider.search() (and any future provider) can
delegate to a single shared implementation.

SEARCH SEMANTICS (documented per Phase 2.2 checklist item; extended for
the boolean query language and KM-number lookups)
------------------------------------------------------------------------
- Case-insensitivity by default: both the query and every searched
  field's values are lowercased before comparison, UNLESS a term is
  "quoted", which makes that specific term case-sensitive. This is a
  simple ASCII-plus-Latin-1-style lower(), not locale-aware casefold();
  it is sufficient for AADA's Finnish text because Finnish orthography
  does not use the Turkish/Azeri dotted vs dotless I distinction that
  is the main case where .lower() and locale-aware casing diverge.
- Partial match: substring containment by default (e.g. query "ware"
  matches "Comb ware"). '*' inside a term acts as a wildcard for any
  sequence of characters (including none), e.g. "kirv*es" -- see
  query_language.py's module docstring for the exact rule.
- Multiple terms can be combined with AND / OR (AND binds tighter,
  parentheses override), e.g. `axe AND (bronze OR iron)`. Plain,
  unquoted, unparenthesised words with no AND/OR between them are
  still treated as ONE multi-word phrase (the pre-existing behaviour,
  unaffected by any of this) -- AND/OR/quotes are opt-in, not required
  for a simple search to keep working exactly as before.
- A bare (unquoted) term that looks like a museum accession number
  (e.g. "KM 6746_3", or a bare "6746") is matched against
  Collection/Main number/Subnumber directly instead of the usual
  text-field substring search -- see km_number.py's module docstring.
  This happens regardless of which search fields are selected, since
  accession numbers aren't among the free-text fields at all.
- Empty or whitespace-only query returns zero rows, not the whole
  table -- an explicit "no results" rather than treating blank as
  "match all".
- Null/NaN values in a searched field never match (safely skipped).
- A malformed query (unbalanced quotes/parens, a dangling AND/OR, two
  terms with no operator between them, etc) raises
  query_language.QuerySyntaxError (re-exported from this module) with
  a message meant to be shown directly to the person searching, rather
  than an opaque traceback.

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
from .query_language import parse_query, QuerySyntaxError

import pandas as pd

DEFAULT_SEARCH_FIELDS: List[str] = ["Type", "Subtype", "Site name", "Municipality"]

# Convenience constant for callers who want to widen a search to also
# cover the Finnish-named typology columns; not included in
# DEFAULT_SEARCH_FIELDS itself (see module docstring).
FINNISH_TYPE_FIELDS: List[str] = ["Type (Finnish)", "Subtype (Finnish)"]

# Fields offered to the UI as searchable-field checkboxes: the default
# English fields plus the opt-in Finnish variants. English fields are
# checked by default in the UI (matching DEFAULT_SEARCH_FIELDS); Finnish
# fields are available but unchecked by default, consistent with the
# Phase 2.2 decision not to assume they're reliably populated per category.
SEARCHABLE_FIELD_OPTIONS: List[str] = list(DEFAULT_SEARCH_FIELDS) + list(FINNISH_TYPE_FIELDS)


def search_text(
    df: pd.DataFrame,
    query: str,
    fields: Optional[Sequence[str]] = None,
) -> pd.DataFrame:
    """
    Boolean, wildcard-capable, case-insensitive-by-default text search
    across one or more columns -- see module docstring for the full
    syntax (AND/OR/parentheses, "quoted" case-sensitivity, '*'
    wildcards, and KM-number/accession-number terms).

    Parameters
    ----------
    df : pd.DataFrame
        Table to search (a GeoDataFrame works too, since it's a
        DataFrame subclass -- geometry column is untouched).
    query : str
        Search string, in the boolean query language described in the
        module docstring. Empty/whitespace-only -> zero rows.
    fields : sequence of str, optional
        Columns to search for plain (non-accession-number) terms.
        None (default) -> DEFAULT_SEARCH_FIELDS. An explicit empty
        list ([]) means "search zero fields for plain terms" -> those
        terms always contribute zero matches -- this mirrors the
        None-means-skip / explicit-empty-means-match-nothing convention
        query()'s own categories/periods arguments already use, rather
        than silently falling back to the default. This does NOT
        suppress KM-number terms, which never consult `fields` at all.

    Returns
    -------
    pd.DataFrame
        Subset of df satisfying the parsed query. Row order preserved.

    Raises
    ------
    KeyError
        If any requested field is not a column in df (only checked
        against fields actually used by a plain-text term; an
        all-accession-number query never touches `fields` and so never
        raises this).
    query_language.QuerySyntaxError
        If `query` is not a valid query (unbalanced quotes/parens, a
        dangling AND/OR, two terms with no operator between them,
        etc). The exception's message is written to be shown directly
        to the person searching.
    """
    search_fields = list(fields) if fields is not None else list(DEFAULT_SEARCH_FIELDS)

    if query is None or not query.strip():
        return df.iloc[0:0].copy()

    ast = parse_query(query)
    if ast is None:
        return df.iloc[0:0].copy()

    mask = ast.mask(df, search_fields)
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
    search_fields: Optional[Sequence[str]] = None,
) -> pd.DataFrame:
    """
    Combined search/category/temporal/area query with AND logic across
    the filters that are actually supplied.

    Parameters
    ----------
    df : pd.DataFrame
        Table to query (a GeoDataFrame works too).
    text : str, optional
        Passed to search_text() if not None -- see that function's
        docstring (and this module's) for the boolean query syntax.
    categories : str or sequence of str, optional
        Passed to filter_by_category() if not None.
    periods : str or sequence of str, optional
        Passed to filter_by_period() if not None.
    area : shapely.geometry.Polygon or MultiPolygon, optional
        Passed to filter_by_area() if not None.
    area_predicate : {"intersects", "within"}
        Passed to filter_by_area() if `area` is supplied.
    search_fields : sequence of str, optional
        Passed to search_text() as its `fields` argument, ONLY when
        `text` is not None (ignored entirely otherwise). None (default)
        -> search_text()'s own default fields. An explicit list --
        including an empty list -- scopes (or, if empty, zeroes out)
        which columns are searched for PLAIN terms, following the same
        convention `categories`/`periods` already use. KM-number terms
        within `text` are unaffected either way (see search_text()).

    Returns
    -------
    pd.DataFrame
        Rows satisfying ALL supplied filters (AND logic). Row order
        preserved throughout.

    Raises
    ------
    query_language.QuerySyntaxError
        Propagated from search_text() if `text` is not a valid query.
        Callers (e.g. the dock widget) should catch this and show
        str(exc) to the user rather than letting it surface as an
        unhandled exception.
    """
    result = df

    if text is not None:
        result = search_text(result, text, fields=search_fields)

    if categories is not None:
        result = filter_by_category(result, categories)

    if periods is not None:
        result = filter_by_period(result, periods)

    if area is not None:
        result = filter_by_area(result, area, predicate=area_predicate)

    return result.copy()