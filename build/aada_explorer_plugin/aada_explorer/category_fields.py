"""
aada_explorer.category_fields
================================

Category -> extra-field mapping (Phase 1.3 deliverable), wired in here so
Phase 2.3's filter_by_category() and the future dock widget UI both have
a single source of truth for "which extra columns should be shown once a
user selects this category".

WHERE THIS MAPPING COMES FROM
-------------------------------
Derived from two places already in the project:
1. schema.py's FIELD_GROUPS (measurements, decoration, dating, etc.)
2. The AADA README's category descriptions (Pottery-Specific Attributes,
   Physical Attributes / Rock type, sherd counts, site context for the
   Iron Age, etc.)

This is a first-pass mapping based on documented column semantics, NOT
yet cross-checked row-by-row against real populated values per category
(that verification step is still open -- see Phase 1.3's task: "Cross-
check the mapping against real rows per category in
notebooks/explore_master_data.ipynb"). Treat CATEGORY_FIELD_MAP as a
draft to confirm against actual data, not a final answer.

DESIGN
-------
- BASE_FIELDS: shown for every category regardless of type (identity +
  location + generic typology + confidence). The UI layer prepends these
  to whatever get_extra_fields_for_category() returns.
- CATEGORY_FIELD_MAP: category name (matching the literal values in the
  Category column) -> list of *additional* fields beyond BASE_FIELDS that
  are meaningful for that category.
- Unrecognised / unmapped categories fall back to DEFAULT_EXTRA_FIELDS
  (just the generic measurement fields) rather than raising -- a new or
  misspelled category value shouldn't break the UI, it should just show
  a conservative default field set.
"""

from __future__ import annotations

from typing import Dict, List

from .schema import (
    IDENTIFICATION_FIELDS,
    LOCATION_FIELDS,
    CONFIDENCE_FIELDS,
    MEASUREMENT_FIELDS,
    SHERD_COUNT_FIELDS,
    DECORATION_FIELDS,
    DATING_FIELDS,
    SITE_CONTEXT_FIELDS,
)

# Always shown, independent of category.
BASE_FIELDS: List[str] = (
    IDENTIFICATION_FIELDS + LOCATION_FIELDS + ["Category", "Type", "Subtype"] + CONFIDENCE_FIELDS
)

# Conservative fallback for categories not explicitly mapped below.
DEFAULT_EXTRA_FIELDS: List[str] = [
    "Length (mm)", "Width (mm)", "Thickness (mm)",
    "Fragment length (mm)", "Fragment width (mm)", "Fragment thickness (mm)",
]

CATEGORY_FIELD_MAP: Dict[str, List[str]] = {

    "Pottery": (
        ["Wall thickness 1 (mm)", "Wall thickness 2 (mm)",
         "Rim thickness 1 (mm)", "Rim thickness 2 (mm)",
         "Main temper (Finnish)", "Other tempers (Finnish)"]
        + SHERD_COUNT_FIELDS
        + DECORATION_FIELDS
        + SITE_CONTEXT_FIELDS  # Iron Age pottery only; harmless no-op (nulls) for SA/BA rows
        + ["Ajoitusperuste"]
    ),

    "Stone tools": (
        MEASUREMENT_FIELDS
        + ["Rock type (Finnish)", "Subtype 2", "Subtype 2 (Finnish)"]
    ),

    "Clay artefacts": MEASUREMENT_FIELDS,

    "Bone artefacts": MEASUREMENT_FIELDS + ["Ajoitusperuste"],

    "Wooden artefacts": MEASUREMENT_FIELDS + ["Ajoitusperuste"],

    "Amber": MEASUREMENT_FIELDS + ["Ajoitusperuste"],

    "Birch bark tar": ["Ajoitusperuste"],

    "Bronze objects": MEASUREMENT_FIELDS + DATING_FIELDS,
    "Bronze artefacts": MEASUREMENT_FIELDS + DATING_FIELDS,

    "Iron artefacts": MEASUREMENT_FIELDS + DATING_FIELDS + SITE_CONTEXT_FIELDS,

    "Silver and golden artefacts": MEASUREMENT_FIELDS + DATING_FIELDS + SITE_CONTEXT_FIELDS,

    "Beads": MEASUREMENT_FIELDS + DATING_FIELDS + SITE_CONTEXT_FIELDS,

    "Organic materials": ["Ajoitusperuste"] + SITE_CONTEXT_FIELDS,
}


def get_extra_fields_for_category(category: str) -> List[str]:
    """
    Return the list of extra (beyond BASE_FIELDS) columns the UI should
    expose once `category` is selected.

    Unrecognised category values fall back to DEFAULT_EXTRA_FIELDS rather
    than raising, so an unexpected or new Category value in the data
    doesn't break the dock widget -- it just shows a conservative default.
    """
    return CATEGORY_FIELD_MAP.get(category, DEFAULT_EXTRA_FIELDS)


def get_display_fields_for_category(category: str) -> List[str]:
    """
    Full field list (BASE_FIELDS + category-specific extras) for a given
    category, de-duplicated while preserving order. This is the function
    the dock widget should actually call to decide attribute table columns.
    """
    extra = get_extra_fields_for_category(category)
    seen = set()
    ordered: List[str] = []
    for field in BASE_FIELDS + extra:
        if field not in seen:
            seen.add(field)
            ordered.append(field)
    return ordered