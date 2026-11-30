"""
tests/qgis_plugin/test_photo_carousel.py
============================================
Unit tests for qgis_plugin.photo_carousel.PhotoCarouselDialog.

_fetch_image_bytes is monkeypatched throughout -- no real network calls,
no real image files needed.

Run with: pytest tests/qgis_plugin/test_photo_carousel.py -v
"""

import pytest

from qgis_plugin.photo_carousel import PhotoCarouselDialog
import qgis_plugin.photo_carousel as photo_carousel_module
from aada_explorer.photos import PhotoReference

# A minimal valid 1x1 PNG, so QPixmap.loadFromData() actually succeeds
# in tests without needing a real downloaded image file.
_TINY_VALID_PNG_BYTES = bytes.fromhex(
    "89504e470d0a1a0a0000000d494844520000000100000001080600000"
    "01f15c4890000000a49444154789c6360000002000100e221bc330000"
    "0000049454e44ae426082"
)


def _sample_refs():
    return [
        PhotoReference(photo_id="KM 6746_3", suffix="a", geonode_id=934),
        PhotoReference(photo_id="KM 6746_3", suffix="b", geonode_id=935),
    ]


@pytest.fixture(autouse=True)
def _stub_fetch(monkeypatch):
    """By default, every fetch succeeds and returns a tiny valid PNG.
    Individual tests override this via monkeypatch as needed."""
    monkeypatch.setattr(
        photo_carousel_module, "_fetch_image_bytes",
        lambda url, timeout=10.0: _TINY_VALID_PNG_BYTES,
    )


def test_requires_nonempty_photo_refs(qtbot):
    with pytest.raises(ValueError):
        PhotoCarouselDialog([])


def test_initial_state_shows_first_photo(qtbot):
    dialog = PhotoCarouselDialog(_sample_refs())
    qtbot.addWidget(dialog)

    assert "1 of 2" in dialog.title_label.text()
    assert "KM 6746_3a" in dialog.title_label.text()
    assert dialog.prev_button.isEnabled() is False
    assert dialog.next_button.isEnabled() is True


def test_next_advances_to_second_photo(qtbot):
    dialog = PhotoCarouselDialog(_sample_refs())
    qtbot.addWidget(dialog)

    dialog._show_next()

    assert dialog.current_index == 1
    assert "2 of 2" in dialog.title_label.text()
    assert "KM 6746_3b" in dialog.title_label.text()
    assert dialog.prev_button.isEnabled() is True
    assert dialog.next_button.isEnabled() is False


def test_next_at_last_photo_is_a_no_op(qtbot):
    dialog = PhotoCarouselDialog(_sample_refs())
    qtbot.addWidget(dialog)
    dialog._show_next()
    dialog._show_next()  # already at last -- should not go out of bounds
    assert dialog.current_index == 1


def test_previous_at_first_photo_is_a_no_op(qtbot):
    dialog = PhotoCarouselDialog(_sample_refs())
    qtbot.addWidget(dialog)
    dialog._show_previous()
    assert dialog.current_index == 0


def test_previous_returns_to_first_photo(qtbot):
    dialog = PhotoCarouselDialog(_sample_refs())
    qtbot.addWidget(dialog)
    dialog._show_next()
    dialog._show_previous()
    assert dialog.current_index == 0
    assert dialog.prev_button.isEnabled() is False


def test_single_photo_disables_both_nav_buttons(qtbot):
    single_ref = [PhotoReference(photo_id="KM 6746_5", suffix="a", geonode_id=938)]
    dialog = PhotoCarouselDialog(single_ref)
    qtbot.addWidget(dialog)

    assert dialog.prev_button.isEnabled() is False
    assert dialog.next_button.isEnabled() is False


def test_fetch_failure_shows_error_message_not_crash(qtbot, monkeypatch):
    def _raise(url, timeout=10.0):
        raise RuntimeError("connection refused")

    monkeypatch.setattr(photo_carousel_module, "_fetch_image_bytes", _raise)

    dialog = PhotoCarouselDialog(_sample_refs())
    qtbot.addWidget(dialog)

    assert "Failed to load photo" in dialog.image_label.text()
    assert "connection refused" in dialog.image_label.text()


def test_invalid_image_bytes_shows_error_message(qtbot, monkeypatch):
    monkeypatch.setattr(
        photo_carousel_module, "_fetch_image_bytes",
        lambda url, timeout=10.0: b"not actually an image",
    )

    dialog = PhotoCarouselDialog(_sample_refs())
    qtbot.addWidget(dialog)

    assert "not a valid image" in dialog.image_label.text().lower()


def test_already_viewed_photo_is_served_from_cache(qtbot, monkeypatch):
    call_count = {"n": 0}

    def _counting_fetch(url, timeout=10.0):
        call_count["n"] += 1
        return _TINY_VALID_PNG_BYTES

    monkeypatch.setattr(photo_carousel_module, "_fetch_image_bytes", _counting_fetch)

    dialog = PhotoCarouselDialog(_sample_refs())
    qtbot.addWidget(dialog)
    assert call_count["n"] == 1  # initial load of photo 1

    dialog._show_next()
    assert call_count["n"] == 2  # photo 2, not cached yet

    dialog._show_previous()
    assert call_count["n"] == 2  # photo 1 again -- served from cache, no new fetch


def test_navigating_never_fetches_photos_not_currently_shown(qtbot, monkeypatch):
    """Confirms the 'no bulk preloading' design constraint: constructing
    the dialog with 2 photos should only ever fetch photo 1 up front,
    never both."""
    fetched_urls = []

    def _tracking_fetch(url, timeout=10.0):
        fetched_urls.append(url)
        return _TINY_VALID_PNG_BYTES

    monkeypatch.setattr(photo_carousel_module, "_fetch_image_bytes", _tracking_fetch)

    dialog = PhotoCarouselDialog(_sample_refs())
    qtbot.addWidget(dialog)

    assert len(fetched_urls) == 1
    assert "934" in fetched_urls[0]  # first photo's geonode_id

def test_artefact_info_label_hidden_when_not_provided(qtbot):
    dialog = PhotoCarouselDialog(_sample_refs())
    qtbot.addWidget(dialog)
    assert dialog.artefact_info_label.isVisible() is False


def test_artefact_info_label_shown_and_formatted_when_provided(qtbot):
    artefact_info = {"Phase": "IA", "Category": "Pottery", "Type": "Comb ware", "Subtype": "Pyheensilta"}
    dialog = PhotoCarouselDialog(_sample_refs(), artefact_info=artefact_info)
    qtbot.addWidget(dialog)

    assert dialog.artefact_info_label.isVisible() is True
    text = dialog.artefact_info_label.text()
    assert "Iron Age" in text
    assert "Pottery" in text
    assert "Comb ware" in text
    assert "Pyheensilta" in text
    assert "KM 6746_3" in text


def test_artefact_info_label_handles_missing_fields_gracefully(qtbot):
    dialog = PhotoCarouselDialog(_sample_refs(), artefact_info={})
    qtbot.addWidget(dialog)
    assert dialog.artefact_info_label.isVisible() is True
    assert "—" in dialog.artefact_info_label.text()

import qgis_plugin.photo_carousel as photo_carousel_module

@pytest.fixture(autouse=True)
def _stub_resolve_url(monkeypatch):
    monkeypatch.setattr(
        photo_carousel_module, "resolve_document_download_url",
        lambda geonode_id, timeout=10.0: f"https://geodata.utu.fi/fake/{geonode_id}",
    )