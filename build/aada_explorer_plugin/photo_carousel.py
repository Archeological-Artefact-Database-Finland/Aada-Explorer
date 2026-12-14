"""
qgis_plugin.photo_carousel
=============================

Dialog showing an artefact's photos one at a time (Previous/Next), with a
details table alongside.

NETWORK / NO CACHING (deliberate)
------------------------------------
Photos are fetched through QgsNetworkAccessManager (respects the user's QGIS
proxy/SSL settings, asynchronous so the QGIS window never freezes) with the
HTTP cache explicitly bypassed in both directions (AlwaysNetwork + no save).
Nothing is kept between views: every view of a photo fetches it again, and
only the currently shown image exists in memory. Nothing is prefetched.
Switching photo or closing the dialog aborts a download still in progress.

Decoding is scaled inside the JPEG decoder (QImageReader.setScaledSize) to
the display size, which is far cheaper on old machines than decoding the
full image and shrinking it afterwards.

An empty photo_refs list is valid: the dialog then shows "No photo
available" and only the details table.
"""

from __future__ import annotations

from typing import Dict, List, Optional

from qgis.PyQt.QtCore import QBuffer, QByteArray, QIODevice, Qt, QUrl
from qgis.PyQt.QtGui import QImageReader, QPixmap
from qgis.PyQt.QtNetwork import QNetworkReply, QNetworkRequest
from qgis.PyQt.QtWidgets import (
    QDialog, QFormLayout, QHBoxLayout, QLabel, QPushButton, QScrollArea,
    QVBoxLayout, QWidget,
)
from qgis.core import QgsNetworkAccessManager

from aada_explorer.photos import PhotoReference
from aada_explorer.temporal import PHASE_LABELS

USER_AGENT = b"AADA-Explorer-QGIS/0.1"
REQUEST_TIMEOUT_MS = 20000
MAX_DISPLAY_WIDTH = 640
MAX_DISPLAY_HEIGHT = 640

DETAIL_FIELDS = [
    "Phase", "Sub-period", "Municipality", "Site name",
    "Collection", "Main number", "Subnumber",
    "Category", "Type", "Subtype", "photo_id",
]
BOOLEAN_DETAIL_FIELDS = {"Other context", "Cairn", "Hoard"}
DETAILS_PANEL_WIDTH = 300


# ---------------------------------------------------------------------------
# Pure helpers (no network; testable without QGIS running a dialog)
# ---------------------------------------------------------------------------

def _is_missing(value) -> bool:
    if value is None:
        return True
    try:
        return value != value          # NaN
    except Exception:
        return False


def _format_detail_value(field_name: str, value) -> str:
    if _is_missing(value):
        return "—"
    if field_name == "Phase":
        return PHASE_LABELS.get(value, str(value))
    if field_name in BOOLEAN_DETAIL_FIELDS:
        text = str(value).strip().lower()
        if text in ("true", "1", "1.0", "yes", "x"):
            return "Yes"
        if text in ("false", "0", "0.0", "no", ""):
            return "No"
    text = str(value).strip()
    return text if text else "—"


def _looks_like_html(content_type: str, data: QByteArray) -> bool:
    head = bytes(data.left(64)).lstrip().lower()
    return "text/html" in (content_type or "").lower() or head.startswith((b"<!doctype html", b"<html"))


def _decode_scaled(data: QByteArray):
    """Decode JPEG bytes straight to display size. Returns a QImage
    (isNull() on failure)."""
    buffer = QBuffer(data)
    buffer.open(QIODevice.OpenModeFlag.ReadOnly)
    reader = QImageReader(buffer)
    size = reader.size()
    if size.isValid() and (size.width() > MAX_DISPLAY_WIDTH or size.height() > MAX_DISPLAY_HEIGHT):
        reader.setScaledSize(size.scaled(MAX_DISPLAY_WIDTH, MAX_DISPLAY_HEIGHT,
                                         Qt.AspectRatioMode.KeepAspectRatio))
    image = reader.read()
    buffer.close()
    return image


def _build_details_panel(artefact_info: Optional[Dict]) -> QScrollArea:
    container = QWidget()
    form = QFormLayout()
    form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft)
    for field_name in DETAIL_FIELDS:
        value = (artefact_info or {}).get(field_name)
        field_label = QLabel(f"{field_name}:")
        field_label.setWordWrap(True)
        value_label = QLabel(_format_detail_value(field_name, value))
        value_label.setWordWrap(True)
        form.addRow(field_label, value_label)
    container.setLayout(form)

    scroll = QScrollArea()
    scroll.setWidget(container)
    scroll.setWidgetResizable(True)
    scroll.setMinimumWidth(DETAILS_PANEL_WIDTH)
    scroll.setMaximumWidth(DETAILS_PANEL_WIDTH)
    return scroll


# ---------------------------------------------------------------------------
# Dialog
# ---------------------------------------------------------------------------

class PhotoCarouselDialog(QDialog):

    def __init__(self, photo_refs: List[PhotoReference], artefact_info: Optional[Dict] = None,
                 attribution: str = "", parent=None):
        super().__init__(parent)
        self.photo_refs = list(photo_refs) if photo_refs else []
        self.current_index = 0
        self._reply: Optional[QNetworkReply] = None

        self.setWindowTitle("Artefact photos" if self.photo_refs else "Artefact details")
        self.resize(MAX_DISPLAY_WIDTH + DETAILS_PANEL_WIDTH + 60, MAX_DISPLAY_HEIGHT + 180)

        outer = QVBoxLayout()

        self.artefact_info_label = QLabel()
        self.artefact_info_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.artefact_info_label.setWordWrap(True)
        if artefact_info:
            phase_code = artefact_info.get("Phase")
            phase_label = PHASE_LABELS.get(phase_code, phase_code or "Unknown phase")
            photo_id = artefact_info.get("photo_id") or "—"
            self.artefact_info_label.setText(
                f"Phase: {phase_label}  |  Category: {artefact_info.get('Category') or '—'}  |  "
                f"Type: {artefact_info.get('Type') or '—'}  |  "
                f"Subtype: {artefact_info.get('Subtype') or '—'}  |  photo_id: {photo_id}")
        else:
            self.artefact_info_label.setVisible(False)
        outer.addWidget(self.artefact_info_label)

        body = QHBoxLayout()
        photo_column = QVBoxLayout()

        self.title_label = QLabel()
        self.title_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        photo_column.addWidget(self.title_label)

        self.image_label = QLabel()
        self.image_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.image_label.setWordWrap(True)
        self.image_label.setMinimumSize(MAX_DISPLAY_WIDTH, MAX_DISPLAY_HEIGHT)
        photo_column.addWidget(self.image_label)

        nav = QHBoxLayout()
        self.prev_button = QPushButton("< Previous")
        self.next_button = QPushButton("Next >")
        nav.addWidget(self.prev_button)
        nav.addStretch()
        nav.addWidget(self.next_button)
        photo_column.addLayout(nav)

        self.attribution_label = QLabel(attribution)
        self.attribution_label.setWordWrap(True)
        self.attribution_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.attribution_label.setStyleSheet("font-size: 9px;")
        self.attribution_label.setVisible(bool(attribution) and bool(self.photo_refs))
        photo_column.addWidget(self.attribution_label)

        photo_widget = QWidget()
        photo_widget.setLayout(photo_column)
        body.addWidget(photo_widget, 1)
        body.addWidget(_build_details_panel(artefact_info), 0)

        outer.addLayout(body)
        self.setLayout(outer)

        self.prev_button.clicked.connect(self._show_previous)
        self.next_button.clicked.connect(self._show_next)
        self._refresh()

    # --- navigation -------------------------------------------------------
    def _show_previous(self):
        if self.photo_refs and self.current_index > 0:
            self.current_index -= 1
            self._refresh()

    def _show_next(self):
        if self.photo_refs and self.current_index < len(self.photo_refs) - 1:
            self.current_index += 1
            self._refresh()

    def _refresh(self):
        if not self.photo_refs:
            self.title_label.setText("No photos available for this artefact.")
            self.image_label.setText("No photo available.")
            self.prev_button.setEnabled(False)
            self.next_button.setEnabled(False)
            return
        ref = self.photo_refs[self.current_index]
        self.title_label.setText(
            f"Photo {self.current_index + 1} of {len(self.photo_refs)} -- {ref.label}")
        self.prev_button.setEnabled(self.current_index > 0)
        self.next_button.setEnabled(self.current_index < len(self.photo_refs) - 1)
        self._load_current_image(ref)

    # --- network ------------------------------------------------------------
    def _load_current_image(self, ref: PhotoReference):
        self._abort_pending()
        self.image_label.clear()                 # drop the previous image from memory
        self.image_label.setText("Loading...")

        request = QNetworkRequest(QUrl(ref.url))
        request.setAttribute(QNetworkRequest.Attribute.CacheLoadControlAttribute,
                             QNetworkRequest.CacheLoadControl.AlwaysNetwork)
        request.setAttribute(QNetworkRequest.Attribute.CacheSaveControlAttribute, False)
        request.setAttribute(QNetworkRequest.Attribute.RedirectPolicyAttribute,
                             QNetworkRequest.RedirectPolicy.NoLessSafeRedirectPolicy)
        request.setRawHeader(b"User-Agent", USER_AGENT)
        if hasattr(request, "setTransferTimeout"):
            request.setTransferTimeout(REQUEST_TIMEOUT_MS)

        reply = QgsNetworkAccessManager.instance().get(request)
        self._reply = reply
        reply.finished.connect(lambda r=reply: self._on_reply_finished(r))

    def _abort_pending(self):
        reply, self._reply = self._reply, None
        if reply is not None:
            reply.abort()                        # its finished handler calls deleteLater()

    def _on_reply_finished(self, reply: QNetworkReply):
        try:
            if reply is not self._reply:         # aborted or superseded
                return
            self._reply = None
            if reply.error() != QNetworkReply.NetworkError.NoError:
                self.image_label.setText(f"Failed to load photo:\n{reply.errorString()}")
                return
            data = reply.readAll()
            content_type = reply.header(QNetworkRequest.KnownHeaders.ContentTypeHeader) or ""
        finally:
            reply.deleteLater()

        if _looks_like_html(str(content_type), data):
            self.image_label.setText("The server returned a web page instead of a photo.")
            return
        image = _decode_scaled(data)
        if image.isNull():
            self.image_label.setText("Downloaded data was not a valid image.")
            return
        self.image_label.setPixmap(QPixmap.fromImage(image))

    def done(self, result):
        self._abort_pending()                    # closing cancels a download in progress
        super().done(result)

    def keyPressEvent(self, event):
        key, mods = event.key(), event.modifiers()
        if key == Qt.Key.Key_Left:
            self._show_previous()
        elif key == Qt.Key.Key_Right:
            self._show_next()
        elif key == Qt.Key.Key_Escape or (
                key == Qt.Key.Key_W and mods & Qt.KeyboardModifier.ControlModifier):
            self.reject()                      # Ctrl+W on Windows/Linux, Cmd+W on Mac
        else:
            super().keyPressEvent(event)