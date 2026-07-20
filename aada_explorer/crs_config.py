"""
aada_explorer.crs_config
===========================

Single source of truth for the WORKING CRS -- the coordinate reference
system all aada_explorer output (point geometry, GeoDataFrames, cached
runtime GeoPackages, spatial filters) is expressed in internally.

WHY THIS EXISTS AS ITS OWN MODULE
------------------------------------
Previously, the working CRS was a plain module-level constant in
geometry.py, computed once at import time. That was fragile two ways:

1. `from aada_explorer.geometry import WORKING_EPSG` binds a COPY of the
   value into the importing module's namespace at that moment. Later
   reassigning the original would NOT update any module that already
   imported it -- get_working_epsg() below is a FUNCTION precisely so
   every caller reads the CURRENT value, no matter when it's called.
2. It was accidentally used as both the fixed source CRS of AADA's raw
   X/Y columns (always WGS84/4326 -- a fact about the data, see
   aada_explorer.geometry.SOURCE_WGS84_EPSG) AND the configurable target
   CRS everything reprojects to. Because both were 4326 by coincidence,
   this was invisible -- but it meant "wgs84" mode never actually
   reprojected, even conceptually it should have if the working CRS
   ever differed from 4326. That conflation is fixed as part of this
   change; see geometry.py's SOURCE_WGS84_EPSG / SOURCE_KKJ_EPSG.

HOW TO CHANGE THE WORKING CRS
--------------------------------
Call set_working_epsg(new_epsg) once, early (top of a notebook/script,
or before the QGIS dock widget loads any data). Every aada_explorer
function that needs the working CRS calls get_working_epsg() internally,
so the change takes effect immediately for anything computed afterward.

IMPORTANT: this does NOT retroactively reproject anything already built
under the previous value -- an already-loaded GeoDataFrame, an
already-cached runtime GeoPackage, or an already-open QGIS layer stay in
whatever CRS they were built in. Rebuild/reload after changing this.
(aada_explorer.runtime_cache.get_or_build_runtime_geopackage DOES detect
a working-CRS change and rebuilds its cache automatically -- see that
module -- but layers already added to a QGIS project do not.)
"""

from __future__ import annotations

from contextlib import contextmanager

# Not derived from schema.COORDINATE_EPSG["wgs84"] on purpose: that dict
# describes SOURCE column pairs (a fact about the data), this describes
# the DEFAULT TARGET CRS (a configurable preference). They happen to be
# the same value today, but keeping them as separately-stated literals
# makes that independence explicit rather than accidental.
DEFAULT_WORKING_EPSG = 4326

_working_epsg = DEFAULT_WORKING_EPSG


def get_working_epsg() -> int:
    """Return the CRS (as an EPSG code) all aada_explorer output is
    expressed in. Always reads the current value -- safe to call at any
    time, including after set_working_epsg() has changed it."""
    return _working_epsg


def set_working_epsg(epsg: int) -> None:
    """
    Change the working CRS used by all aada_explorer output going
    forward.

    Parameters
    ----------
    epsg : int
        A valid EPSG code, e.g. 4326 (WGS84), 3067 (ETRS-TM35FIN,
        Finland's national grid), 3857 (Web Mercator).

    Raises
    ------
    TypeError
        If epsg isn't an int.
    ValueError
        If epsg isn't a plausible positive EPSG code.

    Notes
    -----
    See the module docstring's "IMPORTANT" note -- this does not
    retroactively reproject anything already built.
    """
    if isinstance(epsg, bool) or not isinstance(epsg, int):
        raise TypeError(f"set_working_epsg() expects an int EPSG code, got {type(epsg).__name__}")
    if epsg <= 0:
        raise ValueError(f"set_working_epsg() got an implausible EPSG code: {epsg}")

    global _working_epsg
    _working_epsg = epsg


def reset_working_epsg() -> None:
    """Reset the working CRS back to DEFAULT_WORKING_EPSG (EPSG:4326).
    Mainly useful for test teardown / notebook cleanup."""
    global _working_epsg
    _working_epsg = DEFAULT_WORKING_EPSG


@contextmanager
def temporary_working_epsg(epsg: int):
    """
    Context manager: temporarily override the working CRS for the
    duration of the `with` block, restoring the PREVIOUS value
    afterward (even if an exception occurs) -- not necessarily the
    default, so these can be nested.

    Handy in tests/notebooks that need to exercise non-default-CRS
    behaviour without permanently mutating global state.

    Example
    -------
    with temporary_working_epsg(3067):
        gdf = build_point_geometry(df, coordinate_pair="wgs84")
        # gdf.crs is now EPSG:3067
    # working CRS is back to whatever it was before the `with` block
    """
    previous = get_working_epsg()
    set_working_epsg(epsg)
    try:
        yield
    finally:
        set_working_epsg(previous)