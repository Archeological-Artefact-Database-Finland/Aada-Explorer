"""
qgis_plugin package entry point.

Adds this plugin's own directory to sys.path BEFORE importing anything
from aada_explorer, so that a vendored copy of aada_explorer/ sitting
alongside this file (see build_plugin_zip.py) is found automatically --
no manual sys.path.insert() needed by whoever installs this via
QGIS's "Install from ZIP".

During local development (this repo checked out directly into QGIS's
plugins folder, or run via a dev symlink), this also works fine: it just
finds ~/Documents/gisaada/aada_explorer sitting next to qgis_plugin/,
same as the vendored case, since dirname(__file__) is qgis_plugin/'s
parent either way once vendored.
"""

import os
import sys

_plugin_dir = os.path.dirname(__file__)
if _plugin_dir not in sys.path:
    sys.path.insert(0, _plugin_dir)


def classFactory(iface):
    from .plugin import AadaExplorerPlugin
    return AadaExplorerPlugin(iface)