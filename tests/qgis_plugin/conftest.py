"""
tests/qgis_plugin/conftest.py
================================

Shared test setup for qgis_plugin/ unit tests.

IMPORTANT: the qgis.* module shims are installed at MODULE IMPORT TIME
(top-level code below), NOT only inside a fixture. pytest always imports
conftest.py before collecting/importing test files in the same
directory, but test files' own top-level `from qgis_plugin.dock_widget
import ...` statements run at COLLECTION time, which is BEFORE any
fixture (even session-scoped autouse ones) executes. If the shims were
only installed inside a fixture, collection itself would fail with a
real ModuleNotFoundError for `qgis`, before any test or fixture ever ran.

STRATEGY
---------
qgis_plugin/*.py imports from qgis.PyQt.QtWidgets, qgis.PyQt.QtGui,
qgis.PyQt.QtCore -- these are just thin re-exports of PyQt5 inside a
real QGIS install. Outside QGIS, we install real PyQt5 and alias it into
sys.modules under the qgis.PyQt.* names, so the plugin code gets REAL Qt
widgets/signals/painting -- not mocked-out stand-ins that would test
nothing meaningful.

qgis.core and qgis.utils, by contrast, ARE QGIS-application-specific
(QgsProject, QgsVectorLayer, QgsApplication, QgsFeature, etc.) and have
no meaning outside a running QGIS process -- these are mocked with
MagicMock, same pattern as tests/test_export.py's fake_qgis_core
fixture from Phase 3.
"""

import sys
import types
from unittest.mock import MagicMock

import pytest

try:
    from qgis.PyQt import QtWidgets, QtGui, QtCore
except ImportError as exc:
    raise ImportError(
        "tests/qgis_plugin/ requires PyQt5 to be installed in this test "
        "environment. Install with:\n\n"
        "    pip install PyQt5 pytest-qt --break-system-packages\n"
    ) from exc


def _install_fake_qgis_modules():
    """Idempotent: safe to call more than once."""
    if "qgis" in sys.modules and "qgis.PyQt" in sys.modules:
        return sys.modules["qgis.core"]

    fake_qgis = types.ModuleType("qgis")
    fake_qgis_pyqt = types.ModuleType("qgis.PyQt")

    fake_qgis_pyqt.QtWidgets = QtWidgets
    fake_qgis_pyqt.QtGui = QtGui
    fake_qgis_pyqt.QtCore = QtCore

    fake_qgis_core = MagicMock(name="qgis.core")
    fake_qgis_utils = MagicMock(name="qgis.utils")

    sys.modules["qgis"] = fake_qgis
    sys.modules["qgis.PyQt"] = fake_qgis_pyqt
    sys.modules["qgis.PyQt.QtWidgets"] = QtWidgets
    sys.modules["qgis.PyQt.QtGui"] = QtGui
    sys.modules["qgis.PyQt.QtCore"] = QtCore
    sys.modules["qgis.core"] = fake_qgis_core
    sys.modules["qgis.utils"] = fake_qgis_utils

    return fake_qgis_core


# --- MODULE-LEVEL: runs as soon as pytest imports this conftest.py,
# which always happens before it collects/imports test_*.py files in
# this same directory. This is what actually fixes the collection-time
# ImportError -- the fixture below only handles per-test mock resets.
_install_fake_qgis_modules()


@pytest.fixture
def fake_qgis_core():
    """
    Returns the shared MagicMock standing in for qgis.core, fully reset
    at the start of each test -- including return_value and side_effect,
    not just call history. Plain reset_mock() (no arguments) does NOT
    clear return_value/side_effect, so a test that does
    `fake_qgis_core.Something.return_value = X` would otherwise leak
    that value into every later test in the same session that shares
    this singleton mock. return_value=True, side_effect=True closes
    that gap.
    """
    mock = sys.modules["qgis.core"]
    mock.reset_mock(return_value=True, side_effect=True)
    return mock


@pytest.fixture
def fake_qgis_utils():
    """
    Returns the shared MagicMock standing in for qgis.utils (exposing
    the global `iface`), fully reset at the start of each test -- see
    fake_qgis_core's docstring for why return_value=True, side_effect=True
    matters here specifically (this is what was leaking
    iface.activeLayer.return_value = None between tests).
    """
    mock = sys.modules["qgis.utils"]
    mock.reset_mock(return_value=True, side_effect=True)
    return mock