"""
tests/qgis_plugin/test_site_artefact_browser.py
====================================================
Run with: pytest tests/qgis_plugin/test_site_artefact_browser.py -v
"""

from unittest.mock import MagicMock

from qgis_plugin.site_artefact_browser import SiteArtefactListDialog, _artefact_list_line
from aada_explorer.photos import PhotoReference


def _sample_artefacts():
    return [
        {"Phase": "IA", "Category": "Pottery", "Type": "Comb ware", "Subtype": "Pyheensilta", "photo_id": "KM 6746_3"},
        {"Phase": "BA", "Category": "Bronze objects", "Type": "Palstave", "Subtype": None, "photo_id": "KM 6746_4"},
    ]


def _sample_manifest():
    return {
        "KM 6746_3": [PhotoReference(photo_id="KM 6746_3", suffix="a", geonode_id=934)],
        "KM 6746_4": [PhotoReference(photo_id="KM 6746_4", suffix="a", geonode_id=936)],
    }


def test_list_line_formatting():
    line = _artefact_list_line(_sample_artefacts()[0])
    assert "Iron Age" in line
    assert "Pottery" in line
    assert "Comb ware" in line
    assert "Pyheensilta" in line
    assert "KM 6746_3" in line


def test_list_line_handles_missing_subtype():
    line = _artefact_list_line(_sample_artefacts()[1])
    assert "—" in line


def test_dialog_populates_one_row_per_artefact(qtbot):
    dialog = SiteArtefactListDialog("SITE123", _sample_artefacts(), _sample_manifest())
    qtbot.addWidget(dialog)
    assert dialog.list_widget.count() == 2


def test_activating_item_opens_carousel_for_correct_artefact(qtbot, monkeypatch):
    dialog = SiteArtefactListDialog("SITE123", _sample_artefacts(), _sample_manifest())
    qtbot.addWidget(dialog)

    opened_with = []

    class _FakeCarousel:
        def __init__(self, photo_refs, artefact_info=None, parent=None):
            opened_with.append((photo_refs, artefact_info))
        def exec(self):
            pass

    monkeypatch.setattr("qgis_plugin.site_artefact_browser.PhotoCarouselDialog", _FakeCarousel)

    second_item = dialog.list_widget.item(1)
    dialog._on_item_activated(second_item)

    assert len(opened_with) == 1
    photo_refs, artefact_info = opened_with[0]
    assert photo_refs[0].photo_id == "KM 6746_4"
    assert artefact_info["photo_id"] == "KM 6746_4"


def test_activating_item_with_no_manifest_entry_does_not_crash(qtbot, monkeypatch):
    dialog = SiteArtefactListDialog("SITE123", _sample_artefacts(), {})
    qtbot.addWidget(dialog)

    monkeypatch.setattr(
        "qgis_plugin.site_artefact_browser.PhotoCarouselDialog",
        MagicMock(side_effect=AssertionError("should not be constructed")),
    )

    first_item = dialog.list_widget.item(0)
    dialog._on_item_activated(first_item)  # should not raise