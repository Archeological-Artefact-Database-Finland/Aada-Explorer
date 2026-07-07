"""
aada_explorer.schema
=====================

Canonical schema definition for the AADA (Archaeological Artefact Database of
Finland) master data table, plus a loader and a validator built on top of it.

WHERE THIS SCHEMA COMES FROM
-----------------------------
ALL_COLUMNS below is the literal, ordered header of the current
master_data.csv (the merged/canonical file, photo_id already aligned in),
as provided directly — not reconstructed or guessed. FIELD_GROUPS is a
semantic grouping on top of that same column set, used only for
documentation and for assigning each column to a dtype bucket
(NUMERIC_COLUMNS / BOOLEAN_COLUMNS / STRING_COLUMNS); it does not need to
(and does not) match the real file's column order, only its membership.

REMAINING ASSUMPTIONS — please confirm
----------------------------------------
1. Coordinate systems — p/i/z vs X/Y: COORDINATE_EPSG assumes p/i are
   ETRS-TM35FIN (EPSG:2393 / KKJ) and X/Y are WGS 84 (EPSG:4326), with z as a
   possible elevation value. Update COORDINATE_PAIRS / COORDINATE_EPSG if
   this is wrong.
2. Boolean flag encoding — period flag columns (Preroman IA ... 1400-1500,
   m1...r2), site-context columns, decoration presence flags, and integrity
   are assumed to be "presence" flags where a blank cell means False.
"""

from __future__ import annotations

import warnings
from pathlib import Path
from typing import Dict, List, Sequence, Union

import pandas as pd


# ---------------------------------------------------------------------------
# 1. ALL_COLUMNS — literal, ordered master_data.csv header
# ---------------------------------------------------------------------------

ALL_COLUMNS: List[str] = [
    "Phase", "Site id", "Municipality", "Site name", "Collection",
    "Main number", "Subnumber",
    "p", "i", "z",
    "m1", "m2", "m3", "n1", "n2", "n3", "n4", "p1", "p2", "r1", "r2",
    "Category", "Type", "Subtype", "Subtype (Finnish)",
    "Certainty", "Integrity",
    "Length (mm)", "Width (mm)", "Thickness (mm)",
    "Fragment length (mm)", "Fragment width (mm)", "Fragment thickness (mm)",
    "Other notes (Finnish)",
    "X", "Y",
    "Main temper (Finnish)", "Other tempers (Finnish)",
    "Count (1-10)", "Count (10-100)", "Count (>100)",
    "Subtype 2", "Subtype 2 (Finnish)", "Rock type (Finnish)",
    "Length",
    "Mon1", "Mon2", "Mon3", "Mon4", "Mon5", "Mon6",
    "Ajoitusperuste", "Type (Finnish)",
    "Preroman IA", "Early Roman IA", "Late Roman IA", "Migration period",
    "Merovingian period", "Viking period", "Crusade period",
    "1100-1300", "1400-1500",
    "Settlement site", "Cremation cemetery", "Inhumation cemetery",
    "Stray find", "Cairn", "Hoard", "Other context",
    "Decoration", "Wave motif", "Grid motif", "Cord impression",
    "Decoration elements (Finnish)",
    "Wall thickness 1 (mm)", "Wall thickness 2 (mm)",
    "Rim thickness 1 (mm)", "Rim thickness 2 (mm)",
    "Crust", "Stone art (Finnish)",
    "photo_id",
]


# ---------------------------------------------------------------------------
# 2. Semantic field groups (documentation + dtype assignment; order-agnostic)
# ---------------------------------------------------------------------------

IDENTIFICATION_FIELDS: List[str] = [
    "Phase", "Site id", "Municipality", "Site name", "Collection",
    "Main number", "Subnumber",
]

LOCATION_FIELDS: List[str] = ["p", "i", "z", "X", "Y"]
COORDINATE_PAIRS: Dict[str, Sequence[str]] = {
    "kkj": ("p", "i"),  # EPSG:2393
    "wgs84": ("X", "Y"), # EPSG:4326
}
COORDINATE_EPSG: Dict[str, int] = {
    "kkj": 2393,
    "wgs84": 4326,
}

TYPOLOGY_FIELDS: List[str] = [
    "Category", "Type", "Type (Finnish)",
    "Subtype", "Subtype (Finnish)", "Subtype 2", "Subtype 2 (Finnish)",
    "Rock type (Finnish)", "Main temper (Finnish)", "Other tempers (Finnish)",
    "Stone art (Finnish)",
]

# Certainty is categorical/string; Integrity is TRUE/FALSE
CONFIDENCE_FIELDS: List[str] = ["Certainty"]
PHYSICAL_FLAG_FIELDS: List[str] = ["Integrity"]

MEASUREMENT_FIELDS: List[str] = [
    "Length (mm)", "Width (mm)", "Thickness (mm)",
    "Fragment length (mm)", "Fragment width (mm)", "Fragment thickness (mm)",
    "Length",
    "Wall thickness 1 (mm)", "Wall thickness 2 (mm)",
    "Rim thickness 1 (mm)", "Rim thickness 2 (mm)",
]

SHERD_COUNT_FIELDS: List[str] = ["Count (1-10)", "Count (10-100)", "Count (>100)"]

DECORATION_TEXT_FIELDS: List[str] = ["Decoration elements (Finnish)"]
DECORATION_FLAG_FIELDS: List[str] = ["Decoration", "Wave motif", "Grid motif", "Cord impression", "Crust"]
DECORATION_FIELDS: List[str] = DECORATION_TEXT_FIELDS + DECORATION_FLAG_FIELDS

DATING_CRITERION_FIELD = "Ajoitusperuste"
DATING_PERIOD_FIELDS: List[str] = [
    "m1", "m2", "m3", "n1", "n2", "n3", "n4", "p1", "p2", "r1", "r2",
    "Mon1", "Mon2", "Mon3", "Mon4", "Mon5", "Mon6",
    "Preroman IA", "Early Roman IA", "Late Roman IA", "Migration period",
    "Merovingian period", "Viking period", "Crusade period",
    "1100-1300", "1400-1500",
]
DATING_FIELDS: List[str] = [DATING_CRITERION_FIELD] + DATING_PERIOD_FIELDS

SITE_CONTEXT_FIELDS: List[str] = [
    "Settlement site", "Cremation cemetery", "Inhumation cemetery",
    "Stray find", "Cairn", "Hoard", "Other context",
]

NOTES_FIELDS: List[str] = ["Other notes (Finnish)", "photo_id"]

FIELD_GROUPS: Dict[str, List[str]] = {
    "identification": IDENTIFICATION_FIELDS,
    "location": LOCATION_FIELDS,
    "typology": TYPOLOGY_FIELDS,
    "confidence": CONFIDENCE_FIELDS,
    "physical_flags": PHYSICAL_FLAG_FIELDS,
    "measurements": MEASUREMENT_FIELDS,
    "sherd_counts": SHERD_COUNT_FIELDS,
    "decoration": DECORATION_FIELDS,
    "dating": DATING_FIELDS,
    "site_context": SITE_CONTEXT_FIELDS,
    "notes": NOTES_FIELDS,
}


# ---------------------------------------------------------------------------
# 3. Required columns + dtype buckets
# ---------------------------------------------------------------------------

REQUIRED_COLUMNS: List[str] = [
    "Phase", "Site id", "Main number", "Category", "p", "i", "X", "Y",
]
OPTIONAL_COLUMNS: List[str] = [c for c in ALL_COLUMNS if c not in REQUIRED_COLUMNS]

NUMERIC_COLUMNS: List[str] = LOCATION_FIELDS + MEASUREMENT_FIELDS + SHERD_COUNT_FIELDS
BOOLEAN_COLUMNS: List[str] = DATING_PERIOD_FIELDS + SITE_CONTEXT_FIELDS + DECORATION_FLAG_FIELDS + PHYSICAL_FLAG_FIELDS
STRING_COLUMNS: List[str] = [
    c for c in ALL_COLUMNS if c not in NUMERIC_COLUMNS and c not in BOOLEAN_COLUMNS
]

# Sanity checks at import time
_grouped = set(c for group in FIELD_GROUPS.values() for c in group)
assert _grouped == set(ALL_COLUMNS), (
    "FIELD_GROUPS must partition ALL_COLUMNS exactly: "
    f"missing from groups={set(ALL_COLUMNS) - _grouped}, "
    f"extra in groups={_grouped - set(ALL_COLUMNS)}"
)
_assigned = set(NUMERIC_COLUMNS) | set(BOOLEAN_COLUMNS) | set(STRING_COLUMNS)
assert _assigned == set(ALL_COLUMNS), "Every ALL_COLUMNS entry must map to exactly one dtype bucket"
assert len(ALL_COLUMNS) == len(set(ALL_COLUMNS)), "Duplicate column name in ALL_COLUMNS"
assert set(REQUIRED_COLUMNS) <= set(ALL_COLUMNS), "REQUIRED_COLUMNS must be a subset of ALL_COLUMNS"


# ---------------------------------------------------------------------------
# 4. Boolean flag encoding
# ---------------------------------------------------------------------------

TRUE_VALUES = {"1", "1.0", "x", "X", "true", "True", "TRUE", "yes", "Yes", "kylla", "kyllä", "Kyllä"}
FALSE_VALUES = {"0", "0.0", "false", "False", "FALSE", "no", "No", "ei", "Ei", ""}


class SchemaValidationError(ValueError):
    """Raised by validate_schema (or load_master_data) with every detected
    issue bundled into one message."""
    def __init__(self, issues: List[str]):
        self.issues = issues
        message = "master_data.csv failed schema validation:\n" + "\n".join(
            f"  - {issue}" for issue in issues
        )
        super().__init__(message)


# ---------------------------------------------------------------------------
# 5. validate_schema
# ---------------------------------------------------------------------------

def validate_schema(
    df: pd.DataFrame,
    *,
    require_all_columns: bool = False,
    raise_on_error: bool = True,
) -> List[str]:
    """Validate a DataFrame against the AADA canonical schema."""
    issues: List[str] = []

    missing_required = [c for c in REQUIRED_COLUMNS if c not in df.columns]
    if missing_required:
        issues.append(f"Missing required column(s): {missing_required}")

    if require_all_columns:
        missing_all = [c for c in ALL_COLUMNS if c not in df.columns]
        if missing_all:
            issues.append(f"Missing column(s) from full canonical schema: {missing_all}")

    unexpected = [c for c in df.columns if c not in ALL_COLUMNS]
    if unexpected:
        warnings.warn(
            f"Column(s) not in canonical schema (ignored, not validated): {unexpected}",
            stacklevel=2,
        )

    for col in REQUIRED_COLUMNS:
        if col in df.columns and df[col].isna().any():
            n_missing = int(df[col].isna().sum())
            issues.append(f"Required column '{col}' has {n_missing} missing value(s)")

    for col in NUMERIC_COLUMNS:
        if col not in df.columns:
            continue
        # Standardize strings to allow checking numeric validness
        cleaned = df[col].astype(str).str.replace(",", ".", regex=False).replace(["nan", "<NA>", "None"], pd.NA)
        coerced = pd.to_numeric(cleaned, errors="coerce")
        bad_mask = coerced.isna() & cleaned.notna()
        if bad_mask.any():
            bad_rows = df.index[bad_mask].tolist()
            issues.append(
                f"Column '{col}' expected numeric, found non-numeric value(s) "
                f"at row(s) {bad_rows[:10]}{'...' if len(bad_rows) > 10 else ''}"
            )

    for col in BOOLEAN_COLUMNS:
        if col not in df.columns:
            continue
        series = df[col]
        if pd.api.types.is_bool_dtype(series):
            continue
        as_str = series.astype(str).str.strip()
        recognised = as_str.isin(TRUE_VALUES | FALSE_VALUES) | series.isna()
        if not recognised.all():
            bad_rows = df.index[~recognised].tolist()
            bad_values = series[~recognised].unique().tolist()[:5]
            issues.append(
                f"Column '{col}' expected a boolean flag, found unrecognised "
                f"value(s) {bad_values} at row(s) {bad_rows[:10]}"
                f"{'...' if len(bad_rows) > 10 else ''}"
            )

    if raise_on_error and issues:
        raise SchemaValidationError(issues)

    return issues


# ---------------------------------------------------------------------------
# 6. load_master_data
# ---------------------------------------------------------------------------

def _coerce_to_double(series: pd.Series) -> pd.Series:
    """Safely convert strings to float64/double, respecting European comma separators."""
    if pd.api.types.is_numeric_dtype(series):
        return series.astype("float64")
    
    # Cast to string, strip whitespace, swap comma for dot, and neutralize string 'nan'
    cleaned = series.astype(str).str.strip().str.replace(",", ".", regex=False)
    cleaned = cleaned.replace(["nan", "<NA>", "None", ""], pd.NA)
    
    return pd.to_numeric(cleaned, errors="coerce").astype("float64")


def _coerce_boolean_series(series: pd.Series) -> pd.Series:
    """Map a raw flag column to pandas' nullable boolean dtype."""
    if pd.api.types.is_bool_dtype(series):
        return series.astype("boolean")

    def _map(value):
        if pd.isna(value):
            return False
        text = str(value).strip()
        if text in TRUE_VALUES:
            return True
        if text in FALSE_VALUES:
            return False
        return pd.NA

    return series.map(_map).astype("boolean")


def load_master_data(
    csv_path: Union[str, Path],
    *,
    require_all_columns: bool = False,
    strict: bool = True,
    encoding: str = "utf-8",
) -> pd.DataFrame:
    """Load master_data.csv into a validated, typed DataFrame."""
    csv_path = Path(csv_path)
    if not csv_path.exists():
        raise FileNotFoundError(f"master data file not found: {csv_path}")

    raw = pd.read_csv(csv_path, dtype=str, keep_default_na=True, encoding=encoding)

    issues = validate_schema(raw, require_all_columns=require_all_columns, raise_on_error=False)
    if issues:
        if strict:
            raise SchemaValidationError(issues)
        warnings.warn(
            "load_master_data: schema issues found (strict=False), "
            "returning best-effort coerced data anyway:\n"
            + "\n".join(f"  - {i}" for i in issues)
        )

    df = raw.copy()

    for col in NUMERIC_COLUMNS:
        if col in df.columns:
            df[col] = _coerce_to_double(df[col])

    for col in BOOLEAN_COLUMNS:
        if col in df.columns:
            df[col] = _coerce_boolean_series(df[col])

    for col in STRING_COLUMNS:
        if col in df.columns:
            df[col] = df[col].str.strip().astype("string")

    return df


# ---------------------------------------------------------------------------
# 7. Reconciliation helper
# ---------------------------------------------------------------------------

def diff_columns_against_csv(csv_path: Union[str, Path], encoding: str = "utf-8") -> Dict[str, List[str]]:
    """Compare a real CSV header row against ALL_COLUMNS."""
    header = pd.read_csv(csv_path, nrows=0, encoding=encoding).columns.tolist()
    return {
        "missing_from_csv": [c for c in ALL_COLUMNS if c not in header],
        "extra_in_csv": [c for c in header if c not in ALL_COLUMNS],
    }