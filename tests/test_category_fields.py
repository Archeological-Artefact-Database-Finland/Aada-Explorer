"""
tests/test_category_fields.py
================================
Unit tests for aada_explorer.category_fields.

Run with: pytest tests/test_category_fields.py -v
"""

import pytest

from aada_explorer.category_fields import (
    BASE_FIELDS,
    DEFAULT_EXTRA_FIELDS,
    CATEGORY_FIELD_MAP,
    get_extra_fields_for_category,
    get_display_fields_for_category,
)


def test_all_mapped_categories_return_nonempty_lists():
    for category, fields in CATEGORY_FIELD_MAP.items():
        assert isinstance(fields, list)
        assert len(fields) > 0, f"{category} maps to an empty field list"


def test_known_category_returns_specific_mapping():
    fields = get_extra_fields_for_category("Pottery")
    assert "Wall thickness 1 (mm)" in fields
    assert "Main temper (Finnish)" in fields


def test_unknown_category_falls_back_to_default():
    fields = get_extra_fields_for_category("Not A Real Category")
    assert fields == DEFAULT_EXTRA_FIELDS


def test_display_fields_include_base_and_extra_without_duplicates():
    display_fields = get_display_fields_for_category("Stone tools")
    # Base fields present
    assert "Category" in display_fields
    assert "Site id" in display_fields
    # Category-specific extras present
    assert "Rock type (Finnish)" in display_fields
    # No duplicates
    assert len(display_fields) == len(set(display_fields))


def test_display_fields_for_unknown_category_still_includes_base_fields():
    display_fields = get_display_fields_for_category("Not A Real Category")
    assert "Category" in display_fields
    assert "Site id" in display_fields
    for field in DEFAULT_EXTRA_FIELDS:
        assert field in display_fields


def test_base_fields_do_not_duplicate_within_themselves():
    assert len(BASE_FIELDS) == len(set(BASE_FIELDS))