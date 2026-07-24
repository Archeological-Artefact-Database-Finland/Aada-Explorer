"""
aada_explorer.photos
=======================

Lookup layer between AADA's canonical `photo_id` schema field and
individually-addressable photo URLs hosted on GeoNode.

WHY THIS MODULE EXISTS / ARCHITECTURE RECAP
-----------------------------------------------
The AADA photograph repository (Zenodo) is only downloadable as ~60GB of
bulk zip archives -- there is no way to fetch a single photo directly
from Zenodo. The feasible architecture (discussed and agreed
separately) is:
  1. A one-time, external, server-side step re-hosts individual photos
     somewhere with per-file HTTP access -- in this project's case,
     GeoNode Documents (https://geonode.utu.fi), addressable via
     GeoNode's documented download URL pattern:
         {geonode_host}/documents/{document_id}/download
  2. A small MANIFEST (JSON) records, for each base AADA `photo_id`
     (e.g. "KM 6746_3"), which GeoNode document IDs correspond to which
     lettered photo variants (e.g. suffix "a" -> document 934, suffix
     "b" -> document 935). This manifest is the ONLY "photo data" that
     ever needs to be bundled with the plugin or loaded into memory --
     it is tiny (a JSON dict of short strings and ints), not the photos
     themselves.
  3. Actual image bytes are fetched lazily, on demand, only for the ONE
     photo currently being viewed -- see qgis_plugin.photo_carousel.
     This module has NO involvement in fetching image bytes; it only
     resolves photo_id -> URL.

This module has NO PyQGIS dependency, consistent with the rest of
aada_explorer/.

GEONODE BASE URL IS A LIVE, CHANGEABLE GLOBAL
-------------------------------------------------
Same rationale as aada_explorer.crs_config's working CRS: a frozen
module-level constant would not actually be reconfigurable by callers
that already imported it. get_geonode_base_url() / set_geonode_base_url()
follow the identical get/set-function pattern for the same reason.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, List, NamedTuple, Union

DEFAULT_GEONODE_BASE_URL = "https://geonode.utu.fi"

_geonode_base_url = DEFAULT_GEONODE_BASE_URL

VALID_SUFFIX_CHARS = set("abcdefghijklmnopqrstuvwxyz")


def get_geonode_base_url() -> str:
    """Return the CURRENT GeoNode base URL used to build photo download
    links. Always reads the live value -- see module docstring."""
    return _geonode_base_url


def set_geonode_base_url(url: str) -> None:
    """
    Change the GeoNode base URL used by build_download_url() going
    forward (e.g. if photos are migrated to a different GeoNode
    instance, or a staging server is used for testing).

    Raises
    ------
    TypeError
        If url isn't a str.
    ValueError
        If url is empty/whitespace-only.
    """
    if not isinstance(url, str):
        raise TypeError(f"set_geonode_base_url() expects a str, got {type(url).__name__}")
    cleaned = url.strip().rstrip("/")
    if not cleaned:
        raise ValueError("set_geonode_base_url() got an empty URL")
    global _geonode_base_url
    _geonode_base_url = cleaned


def reset_geonode_base_url() -> None:
    """Reset the GeoNode base URL back to DEFAULT_GEONODE_BASE_URL.
    Mainly useful for test teardown."""
    global _geonode_base_url
    _geonode_base_url = DEFAULT_GEONODE_BASE_URL


def build_download_url(geonode_document_id: int) -> str:
    """
    Build the direct-download URL for a GeoNode document, per GeoNode's
    documented pattern: {base_url}/documents/{id}/download

    This returns the file itself (not an HTML preview page) for a
    public GeoNode document. If the target GeoNode instance requires
    authentication even for public documents, this URL alone will not
    be sufficient -- that's an instance-configuration question, not
    something this function can detect or work around.
    """
    return f"{get_geonode_base_url()}/documents/{int(geonode_document_id)}/download"


# ---------------------------------------------------------------------------
# Manifest: photo_id -> [PhotoReference, ...]
# ---------------------------------------------------------------------------

class PhotoReference(NamedTuple):
    """
    One specific photo belonging to one artefact.

    photo_id : the BASE AADA photo_id (e.g. "KM 6746_3", no letter)
    suffix   : "" (no lettered variant) or a single lowercase letter
               (e.g. "a", "b") distinguishing multiple photos of the
               same artefact, per the AADA photo naming convention.
    geonode_id : the GeoNode document ID hosting this specific photo.
    """
    photo_id: str
    suffix: str
    geonode_id: int

    @property
    def full_id(self) -> str:
        """The full, lettered photo identifier, e.g. 'KM 6746_3a'."""
        return f"{self.photo_id}{self.suffix}"

    @property
    def download_url(self) -> str:
        return build_download_url(self.geonode_id)


def load_photo_manifest(path: Union[str, Path]) -> Dict[str, List[PhotoReference]]:
    """
    Load a photo manifest JSON file into {base_photo_id: [PhotoReference, ...]}.

    Expected JSON shape:
        {
          "KM 6746_3": [
            {"suffix": "a", "geonode_id": 934},
            {"suffix": "b", "geonode_id": 935}
          ],
          "KM 6746_5": [
            {"suffix": "a", "geonode_id": 938}
          ]
        }

    Each artefact's photo list is returned sorted by suffix ("" first,
    then alphabetically), regardless of the order in the JSON file, so
    display order (e.g. in a carousel) is always predictable.

    Raises
    ------
    FileNotFoundError
        If path does not exist.
    ValueError
        If the file isn't valid JSON, isn't a JSON object at the top
        level, or any entry is missing "suffix"/"geonode_id", has a
        non-int geonode_id, or an invalid suffix (must be "" or a
        single lowercase a-z letter).
    """
    path = Path(path)
    if not path.is_file():
        raise FileNotFoundError(f"Photo manifest not found at: {path}")

    try:
        with open(path, "r", encoding="utf-8") as f:
            raw = json.load(f)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Photo manifest at {path} is not valid JSON: {exc}") from exc

    if not isinstance(raw, dict):
        raise ValueError(f"Photo manifest at {path} must be a JSON object at the top level")

    manifest: Dict[str, List[PhotoReference]] = {}

    for photo_id, entries in raw.items():
        if not isinstance(entries, list):
            raise ValueError(
                f"Photo manifest entry for '{photo_id}' must be a list, "
                f"got {type(entries).__name__}"
            )

        refs: List[PhotoReference] = []
        for entry in entries:
            if not isinstance(entry, dict) or "suffix" not in entry or "geonode_id" not in entry:
                raise ValueError(
                    f"Photo manifest entry for '{photo_id}' is missing "
                    f"'suffix' and/or 'geonode_id': {entry}"
                )

            suffix = entry["suffix"]
            if not isinstance(suffix, str) or not (suffix == "" or (len(suffix) == 1 and suffix in VALID_SUFFIX_CHARS)):
                raise ValueError(
                    f"Photo manifest entry for '{photo_id}' has an invalid "
                    f"suffix {suffix!r}: must be '' or a single lowercase "
                    "letter a-z"
                )

            geonode_id = entry["geonode_id"]
            if not isinstance(geonode_id, int) or isinstance(geonode_id, bool):
                raise ValueError(
                    f"Photo manifest entry for '{photo_id}' has a non-int "
                    f"geonode_id: {geonode_id!r}"
                )

            refs.append(PhotoReference(photo_id=photo_id, suffix=suffix, geonode_id=geonode_id))

        refs.sort(key=lambda r: r.suffix)
        manifest[photo_id] = refs

    return manifest


def get_photos_for_artefact(
    photo_id: str,
    manifest: Dict[str, List[PhotoReference]],
) -> List[PhotoReference]:
    """
    Look up the photos available for a given base AADA photo_id.

    Returns
    -------
    list of PhotoReference
        Empty list if photo_id has no entry in the manifest (the common
        case -- most AADA rows have no photo at all).
    """
    return manifest.get(photo_id, [])