"""
tests/conftest.py
====================
Root-level fixtures applying to every test in this suite.

autouse resets: both aada_explorer.crs_config (working CRS) and
aada_explorer.photos (GeoNode base URL) hold genuine mutable global
state, for the same reconfigurability reason (see each module's own
docstring). Without resetting both before/after every test, a test that
changes either could leak that change into an unrelated test running
afterward in the same session.
"""

import pytest

from aada_explorer.crs_config import reset_working_epsg
from aada_explorer.photos import reset_geonode_base_url


@pytest.fixture(autouse=True)
def _reset_global_config():
    reset_working_epsg()
    reset_geonode_base_url()
    yield
    reset_working_epsg()
    reset_geonode_base_url()