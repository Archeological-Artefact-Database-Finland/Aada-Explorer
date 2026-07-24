"""
qgis_plugin.photo_carousel
=============================

A lightweight custom carousel dialog for browsing an artefact's
photographs (fetched from GeoNode), one at a time, with previous/next
navigation.

LAZY LOADING / NETWORK COST
-------------------------------
Each image is fetched over the network ONLY when it becomes the
currently-displayed photo -- never preloaded in bulk for the whole
artefact, and never fetched at all unless the user actually opens this
dialog for a specific feature. Once fetched within a single dialog
session, a photo's pixel data is cached in memory (self._pixmap_cache)
so navigating back to an already-viewed photo doesn't re-fetch it -- but
nothing persists to disk, and nothing is fetched proactively.

_fetch_image_bytes() is a module-level function (not a method) so tests
can monkeypatch it directly without needing a real network call or a
running QGIS environment.
"""

from __future__ import annotations

import urllib.request
from typing import Dict, List

from qgis.PyQt.QtWidgets import QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton
from qgis.PyQt.QtGui import QPixmap
from qgis.PyQt.QtCore import Qt

from aada_explorer.photos import PhotoReference, build_download_url

REQUEST_TIMEOUT_SECONDS = 10.0
MAX_DISPLAY_WIDTH = 640
MAX_DISPLAY_HEIGHT = 640


def _fetch_image_bytes(url: str, timeout: float = REQUEST_TIMEOUT_SECONDS) -> bytes:
    """
    Fetch raw image bytes from `url`. Separated out as a plain function
    (rather than inlined in the dialog) specifically so tests can
    monkeypatch this exact function without touching the network or
    needing a running QGIS environment.
    """
    with urllib.request.urlopen(url, timeout=timeout) as response:
        return response.read()


class PhotoCarouselDialog(QDialog):
    """
    Modal dialog showing one photo at a time from `photo_refs`, with
    Previous/Next buttons. Constructed with a non-empty list of
    PhotoReference (see aada_explorer.photos) -- callers are expected to
    check for an empty list themselves and not open this dialog in that
    case (dock_widget.py's _on_view_photos_clicked does this).
    """

    def __init__(self, photo_refs: List[PhotoReference], parent=None):
        super().__init__(parent)
        if not photo_refs:
            raise ValueError("PhotoCarouselDialog requires a non-empty list of PhotoReference")

        self.photo_refs = list(photo_refs)
        self.current_index = 0
        self._pixmap_cache: Dict[int, QPixmap] = {}

        self.setWindowTitle("Artefact photos")
        self.resize(MAX_DISPLAY_WIDTH + 40, MAX_DISPLAY_HEIGHT + 120)

        layout = QVBoxLayout()

        self.title_label = QLabel()
        self.title_label.setAlignment(Qt.AlignCenter)
        layout.addWidget(self.title_label)

        self.image_label = QLabel()
        self.image_label.setAlignment(Qt.AlignCenter)
        self.image_label.setMinimumSize(MAX_DISPLAY_WIDTH, MAX_DISPLAY_HEIGHT)
        layout.addWidget(self.image_label)

        nav_row = QHBoxLayout()
        self.prev_button = QPushButton("< Previous")
        self.next_button = QPushButton("Next >")
        nav_row.addWidget(self.prev_button)
        nav_row.addStretch()
        nav_row.addWidget(self.next_button)
        layout.addLayout(nav_row)

        self.setLayout(layout)

        self.prev_button.clicked.connect(self._show_previous)
        self.next_button.clicked.connect(self._show_next)

        self._refresh()

    # ------------------------------------------------------------------

    def _show_previous(self):
        if self.current_index > 0:
            self.current_index -= 1
            self._refresh()

    def _show_next(self):
        if self.current_index < len(self.photo_refs) - 1:
            self.current_index += 1
            self._refresh()

    def _refresh(self):
        """Update the title label, nav button enabled state, and load
        (from cache or network) the currently-selected photo."""
        ref = self.photo_refs[self.current_index]
        self.title_label.setText(
            f"Photo {self.current_index + 1} of {len(self.photo_refs)} -- {ref.full_id}"
        )
        self.prev_button.setEnabled(self.current_index > 0)
        self.next_button.setEnabled(self.current_index < len(self.photo_refs) - 1)

        self._load_current_image(ref)

    def _load_current_image(self, ref: PhotoReference):
        if ref.geonode_id in self._pixmap_cache:
            self.image_label.setPixmap(self._pixmap_cache[ref.geonode_id])
            return

        self.image_label.setText("Loading...")

        url = build_download_url(ref.geonode_id)
        try:
            image_bytes = _fetch_image_bytes(url)
        except Exception as exc:
            self.image_label.setText(f"Failed to load photo:\n{exc}")
            return

        pixmap = QPixmap()
        loaded_ok = pixmap.loadFromData(image_bytes)
        if not loaded_ok or pixmap.isNull():
            self.image_label.setText("Downloaded data was not a valid image.")
            return

        scaled = pixmap.scaled(
            MAX_DISPLAY_WIDTH, MAX_DISPLAY_HEIGHT,
            Qt.KeepAspectRatio, Qt.SmoothTransformation,
        )
        self._pixmap_cache[ref.geonode_id] = scaled
        self.image_label.setPixmap(scaled)