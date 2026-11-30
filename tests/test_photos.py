"""
tests/test_photos.py
=======================
Unit tests for aada_explorer.photos.

Run with: pytest tests/test_photos.py -v
"""

import json

import pytest

from aada_explorer.photos import (
    DEFAULT_GEONODE_BASE_URL,
    get_geonode_base_url,
    set_geonode_base_url,
    reset_geonode_base_url,
    load_photo_manifest,
    get_photos_for_artefact,
    PhotoReference,
)


# --- base URL get/set -------------------------------------------------------

def test_default_base_url():
    assert get_geonode_base_url() == DEFAULT_GEONODE_BASE_URL


def test_set_and_get_round_trip():
    set_geonode_base_url("https://staging.geonode.example.org")
    assert get_geonode_base_url() == "https://staging.geonode.example.org"


def test_set_strips_trailing_slash():
    set_geonode_base_url("https://geonode.utu.fi/")
    assert get_geonode_base_url() == "https://geonode.utu.fi"


def test_reset_restores_default():
    set_geonode_base_url("https://something-else.example.org")
    reset_geonode_base_url()
    assert get_geonode_base_url() == DEFAULT_GEONODE_BASE_URL


def test_set_rejects_non_str():
    with pytest.raises(TypeError):
        set_geonode_base_url(12345)


def test_set_rejects_empty_string():
    with pytest.raises(ValueError):
        set_geonode_base_url("   ")


# --- build_download_url() ---------------------------------------------------

"""

def test_build_download_url_uses_current_base_url():
    set_geonode_base_url("https://geonode.utu.fi")
    assert build_download_url(934) == "https://geonode.utu.fi/documents/934/download"


def test_build_download_url_respects_changed_base_url():
    set_geonode_base_url("https://other-host.example.org")
    assert build_download_url(934) == "https://other-host.example.org/documents/934/download"
"""

# --- load_photo_manifest() ---------------------------------------------------

def _write_manifest(tmp_path, content):
    path = tmp_path / "manifest.json"
    with open(path, "w") as f:
        json.dump(content, f)
    return path


def test_load_valid_manifest(tmp_path):
    path = _write_manifest(tmp_path, {
        "KM 6746_3": [
            {"suffix": "b", "geonode_id": 935},
            {"suffix": "a", "geonode_id": 934},
        ],
        "KM 6746_5": [
            {"suffix": "a", "geonode_id": 938},
        ],
    })
    manifest = load_photo_manifest(path)

    assert set(manifest.keys()) == {"KM 6746_3", "KM 6746_5"}
    # Sorted by suffix regardless of JSON order
    assert [r.suffix for r in manifest["KM 6746_3"]] == ["a", "b"]
    assert manifest["KM 6746_3"][0].geonode_id == 934
    assert manifest["KM 6746_3"][0].full_id == "KM 6746_3a"


def test_load_manifest_missing_file_raises(tmp_path):
    with pytest.raises(FileNotFoundError):
        load_photo_manifest(tmp_path / "does_not_exist.json")


def test_load_manifest_invalid_json_raises(tmp_path):
    path = tmp_path / "manifest.json"
    with open(path, "w") as f:
        f.write("{not valid json")
    with pytest.raises(ValueError):
        load_photo_manifest(path)


def test_load_manifest_top_level_must_be_object(tmp_path):
    path = tmp_path / "manifest.json"
    with open(path, "w") as f:
        json.dump(["not", "an", "object"], f)
    with pytest.raises(ValueError):
        load_photo_manifest(path)


def test_load_manifest_entry_must_be_list(tmp_path):
    path = _write_manifest(tmp_path, {"KM 6746_3": {"suffix": "a", "geonode_id": 934}})
    with pytest.raises(ValueError):
        load_photo_manifest(path)


def test_load_manifest_missing_keys_raises(tmp_path):
    path = _write_manifest(tmp_path, {"KM 6746_3": [{"suffix": "a"}]})  # no geonode_id
    with pytest.raises(ValueError):
        load_photo_manifest(path)


def test_load_manifest_invalid_suffix_raises(tmp_path):
    path = _write_manifest(tmp_path, {"KM 6746_3": [{"suffix": "ab", "geonode_id": 934}]})
    with pytest.raises(ValueError):
        load_photo_manifest(path)


def test_load_manifest_empty_suffix_is_valid(tmp_path):
    path = _write_manifest(tmp_path, {"KM 12345_5": [{"suffix": "", "geonode_id": 1}]})
    manifest = load_photo_manifest(path)
    assert manifest["KM 12345_5"][0].full_id == "KM 12345_5"


def test_load_manifest_non_int_geonode_id_raises(tmp_path):
    path = _write_manifest(tmp_path, {"KM 6746_3": [{"suffix": "a", "geonode_id": "934"}]})
    with pytest.raises(ValueError):
        load_photo_manifest(path)


def test_load_manifest_bool_geonode_id_raises(tmp_path):
    # isinstance(True, int) is True in Python -- explicitly guard against it
    path = _write_manifest(tmp_path, {"KM 6746_3": [{"suffix": "a", "geonode_id": True}]})
    with pytest.raises(ValueError):
        load_photo_manifest(path)


# --- get_photos_for_artefact() ----------------------------------------------

def test_get_photos_for_artefact_found(tmp_path):
    path = _write_manifest(tmp_path, {"KM 6746_3": [{"suffix": "a", "geonode_id": 934}]})
    manifest = load_photo_manifest(path)
    refs = get_photos_for_artefact("KM 6746_3", manifest)
    assert len(refs) == 1
    assert refs[0].geonode_id == 934


def test_get_photos_for_artefact_not_found_returns_empty_list(tmp_path):
    path = _write_manifest(tmp_path, {"KM 6746_3": [{"suffix": "a", "geonode_id": 934}]})
    manifest = load_photo_manifest(path)
    refs = get_photos_for_artefact("KM 9999_1", manifest)
    assert refs == []

import json
from unittest.mock import MagicMock
import urllib.error

import pytest

from aada_explorer.photos import (
    resolve_document_download_url,
    get_geonode_base_url,
)


def _mock_response(json_body):
    response = MagicMock()
    response.read.return_value = json.dumps(json_body).encode("utf-8")
    response.__enter__.return_value = response
    response.__exit__.return_value = False
    return response


def test_resolve_flat_download_url_field(monkeypatch):
    body = {"download_url": "https://geodata.utu.fi/documents/934/download"}
    monkeypatch.setattr("urllib.request.urlopen", lambda *a, **kw: _mock_response(body))
    assert resolve_document_download_url(934) == "https://geodata.utu.fi/documents/934/download"


def test_resolve_nested_under_document_key(monkeypatch):
    body = {"document": {"download_url": "https://geodata.utu.fi/x.jpg"}}
    monkeypatch.setattr("urllib.request.urlopen", lambda *a, **kw: _mock_response(body))
    assert resolve_document_download_url(934) == "https://geodata.utu.fi/x.jpg"


def test_resolve_relative_path_gets_base_url_prefixed(monkeypatch):
    body = {"download_url": "/documents/934/download"}
    monkeypatch.setattr("urllib.request.urlopen", lambda *a, **kw: _mock_response(body))
    assert resolve_document_download_url(934) == f"{get_geonode_base_url()}/documents/934/download"


def test_resolve_no_usable_field_raises_with_diagnostics(monkeypatch):
    body = {"something_else": 123}
    monkeypatch.setattr("urllib.request.urlopen", lambda *a, **kw: _mock_response(body))
    with pytest.raises(RuntimeError) as excinfo:
        resolve_document_download_url(934)
    assert "something_else" in str(excinfo.value)


def test_resolve_http_error_raises_runtime_error(monkeypatch):
    def _raise(*a, **kw):
        raise urllib.error.HTTPError("url", 404, "Not Found", None, None)
    monkeypatch.setattr("urllib.request.urlopen", _raise)
    with pytest.raises(RuntimeError) as excinfo:
        resolve_document_download_url(934)
    assert "404" in str(excinfo.value)


def test_resolve_invalid_json_raises_runtime_error(monkeypatch):
    response = MagicMock()
    response.read.return_value = b"not json"
    response.__enter__.return_value = response
    response.__exit__.return_value = False
    monkeypatch.setattr("urllib.request.urlopen", lambda *a, **kw: response)
    with pytest.raises(RuntimeError):
        resolve_document_download_url(934)