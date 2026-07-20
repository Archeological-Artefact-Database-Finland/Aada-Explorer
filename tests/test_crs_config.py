"""
tests/test_crs_config.py
===========================
Unit tests for aada_explorer.crs_config.

Run with: pytest tests/test_crs_config.py -v
"""

import pytest

from aada_explorer.crs_config import (
    DEFAULT_WORKING_EPSG,
    get_working_epsg,
    set_working_epsg,
    reset_working_epsg,
    temporary_working_epsg,
)


def test_default_is_wgs84():
    assert get_working_epsg() == 4326
    assert DEFAULT_WORKING_EPSG == 4326


def test_set_and_get_round_trip():
    set_working_epsg(3067)
    assert get_working_epsg() == 3067


def test_reset_restores_default():
    set_working_epsg(3067)
    reset_working_epsg()
    assert get_working_epsg() == DEFAULT_WORKING_EPSG


def test_set_rejects_non_int():
    with pytest.raises(TypeError):
        set_working_epsg("4326")
    with pytest.raises(TypeError):
        set_working_epsg(4326.0)


def test_set_rejects_bool_even_though_bool_is_technically_an_int():
    # isinstance(True, int) is True in Python -- explicitly guard against
    # someone accidentally passing a bool.
    with pytest.raises(TypeError):
        set_working_epsg(True)


def test_set_rejects_non_positive():
    with pytest.raises(ValueError):
        set_working_epsg(0)
    with pytest.raises(ValueError):
        set_working_epsg(-4326)


def test_temporary_working_epsg_restores_previous_value_after_block():
    set_working_epsg(3067)
    with temporary_working_epsg(3857):
        assert get_working_epsg() == 3857
    assert get_working_epsg() == 3067  # restored to what it was BEFORE the block, not the default


def test_temporary_working_epsg_restores_even_on_exception():
    set_working_epsg(3067)
    with pytest.raises(RuntimeError):
        with temporary_working_epsg(3857):
            raise RuntimeError("boom")
    assert get_working_epsg() == 3067


def test_temporary_working_epsg_nests_correctly():
    with temporary_working_epsg(3067):
        with temporary_working_epsg(3857):
            assert get_working_epsg() == 3857
        assert get_working_epsg() == 3067
    assert get_working_epsg() == DEFAULT_WORKING_EPSG