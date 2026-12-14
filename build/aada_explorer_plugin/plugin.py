"""
qgis_plugin.plugin
=====================

Top-level plugin class: registers a toolbar/menu entry with QGIS, and
shows/hides the AADA Explorer dock widget. Per Phase 4.1, the dock
widget itself is still empty here -- search box, category selector, and
timeline are wired in during Phases 4.2-4.3.
"""

import os

from qgis.PyQt.QtGui import QIcon

try:
    from qgis.PyQt.QtGui import QAction        # Qt6 / QGIS 4
except ImportError:
    from qgis.PyQt.QtWidgets import QAction    # Qt5 / QGIS 3

from qgis.core import Qgis


class AadaExplorerPlugin:
    """QGIS plugin entry point for AADA Explorer."""

    def __init__(self, iface):
        self.iface = iface
        self.plugin_dir = os.path.dirname(__file__)
        self.action = None
        self.dock_widget = None

    def initGui(self):
        """Called by QGIS once when the plugin is loaded/enabled."""
        icon_path = os.path.join(self.plugin_dir, "resources", "icons", "utu_logo.png")
        icon = QIcon(icon_path) if os.path.exists(icon_path) else QIcon()

        self.action = QAction(icon, "AADA Explorer", self.iface.mainWindow())
        self.action.setCheckable(True)
        self.action.triggered.connect(self.toggle_dock_widget)

        # Adds a toolbar button AND a Plugins-menu entry pointing at the same action
        self.iface.addToolBarIcon(self.action)
        self.iface.addPluginToMenu("AADA Explorer", self.action)

    def unload(self):
        """Called by QGIS when the plugin is disabled/uninstalled."""
        self.iface.removeToolBarIcon(self.action)
        self.iface.removePluginMenu("AADA Explorer", self.action)
        if self.dock_widget is not None:
            self.iface.removeDockWidget(self.dock_widget)
            self.dock_widget = None

    def toggle_dock_widget(self, checked):
        """Show or hide the dock widget, creating it lazily on first use."""
        if self.dock_widget is None:
            from .dock_widget import AadaExplorerDockWidget
            self.dock_widget = AadaExplorerDockWidget()
            self.iface.addDockWidget(
                self._default_dock_area(), self.dock_widget
            )
            # Keep the toolbar/menu checkbox in sync if the user closes
            # the dock widget via its own [x] button rather than the action.
            self.dock_widget.visibilityChanged.connect(self.action.setChecked)

        self.dock_widget.setVisible(checked)

    def _default_dock_area(self):
        from qgis.PyQt.QtCore import Qt
        return Qt.DockWidgetArea.RightDockWidgetArea