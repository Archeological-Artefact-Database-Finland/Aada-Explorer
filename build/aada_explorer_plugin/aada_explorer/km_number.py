"""
aada_explorer.km_number
==========================

Recognises and matches museum accession-number style search terms --
e.g. "KM 6746_3", "km6746:3", or a bare "6746" -- against the
Collection / Main number / Subnumber columns directly, instead of the
usual free-text substring search across Type/Subtype/Site
name/Municipality (which never contain accession numbers at all, so a
query like "KM 6746_3" would otherwise silently match nothing).

WHY A SEPARATE MODULE FROM query_language.py
--------------------------------------------------
Keeps the accession-number recognition/matching logic (which is
AADA-schema-specific: it knows about Collection/Main number/Subnumber
and the museum collection code vocabulary) separate from the generic
boolean-query grammar (which knows nothing about AADA's schema at
all) -- query_language.TermNode calls into this module rather than
embedding schema knowledge in the parser.

FORMAT RECOGNISED
--------------------
    [<collection code>] <main number> [<separator> <subnumber>]

- <collection code> is optional; when given, it must match one of
  COLLECTION_CODES case-insensitively (see below) -- an unrecognised
  alphabetic prefix means this ISN'T treated as an accession number at
  all (falls through to a normal substring search instead), so a
  coincidentally alphanumeric search word (e.g. "Bronze123") is never
  misread as an accession-number lookup.
- <main number> is one or more digits (Main number).
- <separator><subnumber> is optional: one of the characters
  "_:-/. " (underscore, colon, hyphen, slash, period, space) followed
  by one or more digits (Subnumber) -- AADA's own PhotoID convention
  uses "_" (e.g. "KM 12345_5"), but ":" and "-" are also accepted since
  they're common in how museum numbers get typed/cited elsewhere.

Examples that parse as accession-number lookups:
    "KM 6746"     -> Collection == "KM", Main number == "6746"
    "KM 6746_3"   -> + Subnumber == "3"
    "km 6746:3"   -> same as above, case-insensitive collection code
    "6746_3"      -> Main number == "6746", Subnumber == "3", no
                     Collection constraint (matches any collection)
Examples that do NOT (fall through to ordinary substring search):
    "Bronze123"   -> "Bronze" isn't a known collection code
    "axe"         -> no digits at all
    "kirves"      -> no digits at all

COLLECTION_CODES
-------------------
Taken verbatim from the AADA README's Museum Collection Codes table.
Matching is case-insensitive; the canonical (README) casing is what
gets compared against the Collection column's actual values, so this
assumes the Collection column stores these exact codes -- if the real
data uses different casing/spacing, widen COLLECTION_CODES accordingly
rather than the matching logic.
"""

from __future__ import annotations

import re
from typing import NamedTuple, Optional

import pandas as pd

# Verbatim from the README's Museum Collection Codes table.
COLLECTION_CODES = [
    "KM", "ÅM", "TYA", "TMM", "SatM", "KHMESIE", "EKM", "BM", "HM",
    "Hal", "Per", "Linder", "Nyberg", "SII", "KARTT/VI", "KIUR",
    "Lauri Nautela kok", "SHH",
]
_COLLECTION_CODES_LOWER = {code.lower(): code for code in COLLECTION_CODES}

# Lazy (.*?) prefix, then a trailing run of digits (main number), then
# optionally one separator char and another run of digits (subnumber).
# Anchored to the WHOLE (stripped) term -- this must be the entire
# term, not a substring of a longer phrase, or plain text containing
# incidental digits (e.g. "Iron Age 500 BC pottery") would get
# misread as an accession number.
_TERM_PATTERN = re.compile(
    r'^(?P<prefix>.*?)\s*(?P<main>\d+)(?:\s*[_:\-/. ]\s*(?P<sub>\d+))?$'
)


class KmNumberQuery(NamedTuple):
    collection: Optional[str]  # canonical README casing, or None = any collection
    main_number: str
    subnumber: Optional[str]


def parse_km_number_term(text: str) -> Optional[KmNumberQuery]:
    """
    Try to read `text` as an accession-number lookup. Returns None if
    it doesn't look like one (no digits, or an alphabetic prefix that
    isn't a recognised collection code) -- callers should fall back to
    an ordinary substring search in that case, not treat None as an
    error.
    """
    text = text.strip()
    if not text:
        return None

    match = _TERM_PATTERN.match(text)
    if not match:
        return None

    prefix = match.group("prefix").strip()
    main_number = match.group("main")
    subnumber = match.group("sub")

    if not prefix:
        return KmNumberQuery(collection=None, main_number=main_number, subnumber=subnumber)

    canonical = _COLLECTION_CODES_LOWER.get(prefix.lower())
    if canonical is None:
        # Alphabetic prefix that isn't a known collection code -- this
        # is NOT an accession-number term (see module docstring).
        return None

    return KmNumberQuery(collection=canonical, main_number=main_number, subnumber=subnumber)


def _normalize_id_column(series: pd.Series) -> pd.Series:
    """
    Main number / Subnumber load as pandas "string" dtype per
    schema.py -- but the RUNTIME GeoPackage this actually gets read
    back from (via geometry.load_runtime_geopackage(), not shown here)
    round-trips through OGR/GeoPackage attribute typing, which
    sometimes promotes an integer-like column with any null values to
    a float type. If that happens, a value like 6746 comes back as
    "6746.0" once stringified, which would never equal a user's typed
    "6746". Stripping a trailing ".0" is a cheap defensive normalise
    against that specific, plausible failure mode -- harmless if it
    never actually occurs.
    """
    text = series.astype("string").str.strip()
    return text.str.replace(r"\.0$", "", regex=True)


def km_number_mask(df: pd.DataFrame, km_query: KmNumberQuery) -> pd.Series:
    """
    Build the boolean row mask for a parsed KmNumberQuery: Main number
    always required to match; Collection and Subnumber are additional
    AND'd constraints only when the query actually specified them.
    """
    mask = pd.Series(True, index=df.index)

    if "Main number" not in df.columns:
        raise KeyError("km_number_mask() requires a 'Main number' column")
    main_col = _normalize_id_column(df["Main number"])
    mask &= main_col == km_query.main_number

    if km_query.subnumber is not None:
        if "Subnumber" not in df.columns:
            raise KeyError("km_number_mask() requires a 'Subnumber' column")
        sub_col = _normalize_id_column(df["Subnumber"])
        mask &= sub_col == km_query.subnumber

    if km_query.collection is not None:
        if "Collection" not in df.columns:
            raise KeyError("km_number_mask() requires a 'Collection' column")
        collection_col = df["Collection"].astype("string").str.strip().str.lower()
        mask &= collection_col == km_query.collection.lower()

    return mask