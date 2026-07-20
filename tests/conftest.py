"""
tests/conftest.py
====================
Root-level fixtures applying to every test in this suite.

autouse working-CRS reset: aada_explorer.crs_config now holds genuine
mutable global state (see that module). Without resetting it before/
after every test, a test that calls set_working_epsg() could leak that
change into an unrelated test that happens to run afterward in the same
session -- the same category of bug as the sys.modules pollution issue
that broke test_export_layer_raises_runtime_error_without_qgis_installed
earlier in this project. This fixture prevents that class of bug
entirely, for every test file, regardless of execution order.
"""

import pytest

from aada_explorer.crs_config import reset_working_epsg


@pytest.fixture(autouse=True)
def _reset_working_crs():
    reset_working_epsg()
    yield
    reset_working_epsg()