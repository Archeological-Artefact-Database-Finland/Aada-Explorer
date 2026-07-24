# AADA Explorer

> A lightweight, offline-first QGIS plugin for searching, filtering, and browsing the Archaeological Artefact Database of Finland (AADA) — by search text, category, time period, and geographic area — with optional artefact photo browsing.

[![QGIS](https://img.shields.io/badge/QGIS-%E2%89%A53.22-589632)](https://qgis.org/)
[![Python](https://img.shields.io/badge/Python-3.9%2B-blue)](https://www.python.org/)
[![Data: AADA](https://img.shields.io/badge/Data-AADA%20(Zenodo)-blue)](https://zenodo.org/records/10437704)
[![License](https://img.shields.io/badge/License-TBD-lightgrey)](#license)

---

## Overview

AADA Explorer is a dockable QGIS panel that lets archaeology students and researchers search, filter, and map the ~46,000-artefact [Archaeological Artefact Database of Finland (AADA)](https://zenodo.org/records/10437704) without needing to know SQL, write any code, or even be online. It bundles its own copy of the dataset, builds a local spatial index on first use, and exposes four independent, freely-combinable filters — free-text search, artefact category, time period, and geographic area — behind a single, dockable UI.

The plugin is deliberately split into two layers with a hard boundary between them:

- **`aada_explorer`** — a pure-Python query engine (search, filtering, geometry, export) with **no PyQGIS dependency**, directly testable and reusable outside QGIS.
- **`qgis_plugin`** — the dockable UI itself, which calls into `aada_explorer` the same way any external caller would.

This separation is what makes the engine reusable by a future GeoNode-backed deployment or a standalone web platform without rewriting any query logic — see [Roadmap](#roadmap).

UI interaction patterns are loosely inspired by Kartoza's [SpeciesExplorer](https://github.com/kartoza/SpeciesExplorer). University of Turku visual branding is planned but not yet implemented (see [Roadmap](#roadmap)).

---

## Repository Structure

```
aada-explorer/
├── aada_explorer/                  # Core query engine (pure Python, no PyQGIS)
│   ├── __init__.py                 # Public API re-exports
│   ├── schema.py                   # Canonical column schema, validation, CSV loading
│   ├── geometry.py                 # Point geometry construction, runtime GeoPackage I/O
│   ├── crs_config.py               # Live, changeable working-CRS configuration
│   ├── query.py                    # search_text, filter_by_category, combined query()
│   ├── temporal.py                 # filter_by_period, timeline density, era groupings
│   ├── spatial.py                  # filter_by_area (polygon mask filtering)
│   ├── category_fields.py          # Category -> extra display-field mapping
│   ├── data_provider.py            # DataProvider interface + LocalCsvProvider
│   ├── export.py                   # Results -> GeoDataFrame / QGIS layer, layer naming
│   ├── runtime_cache.py            # Hash-based caching of the runtime GeoPackage
│   └── photos.py                   # AADA photo_id -> GeoNode-hosted photo URL lookup
├── qgis_plugin/                    # PyQGIS dock widget UI
│   ├── __init__.py                 # Plugin entry point (classFactory)
│   ├── metadata.txt                # QGIS plugin metadata
│   ├── plugin.py                   # Toolbar/menu registration, dock widget lifecycle
│   ├── dock_widget.py              # Main dockable panel: search, filters, fetch, photos
│   ├── timeline_widget.py          # Custom temporal timeline (density markers, era select)
│   ├── photo_carousel.py           # Lazy-loading photo carousel dialog
│   ├── resources/                  # Icons, future University of Turku theming
│   └── data/                       # Bundled master_data.csv + photo_manifest.json
├── tests/                          # pytest suite (mirrors aada_explorer/ + qgis_plugin/)
│   ├── conftest.py                 # Resets mutable global config between tests
│   └── qgis_plugin/                # PyQt5 + pytest-qt widget tests (qgis.core mocked)
├── notebooks/
│   └── explore_master_data.ipynb   # Sanity-checking notebook for the query pipeline
├── data-raw/
│   └── master_data.csv             # Source of truth (regenerate qgis_plugin/data/ from this)
├── build_plugin_zip.py             # Vendors aada_explorer/ + bundles data into a plugin zip
├── pyproject.toml
├── requirements.txt
├── CHANGELOG.md
└── README.md
```

`aada_explorer/` and `qgis_plugin/data/master_data.csv` are what actually gets bundled into the distributable plugin zip; `data-raw/`, `tests/`, and `notebooks/` are development-only and never ship.

---

## Features

- **Free-text search** across Type, Subtype, Site name, and Municipality by default (English fields; Finnish-named typology fields can also be searched explicitly), case-insensitive and partial-match.
- **Category filter** — an exact-match selector over every distinct `Category` value present in the data. Selecting a category also updates a live "fields shown for this category" list, which doubles as the attribute columns used when fetching results to a layer.
- **Temporal timeline** — a custom, density-scaled interactive widget covering every fine-grained AADA sub-period, plus one-click **Stone Age / Bronze Age / Iron Age** shortcut buttons for users who don't need (or know) the finer periodisation. Marker size reflects the current search/category/area filters — not the full dataset and not the current period selection itself — so clicking one period doesn't collapse every other marker to near-zero.
- **Area filter** — restrict results to a hand-drawn/selected polygon on any active polygon layer (requires an exact CRS match, refused rather than silently reprojected), or to whatever is currently visible in the map canvas (which *is* automatically reprojected, since the canvas CRS isn't something the user explicitly chose for this purpose).
- **Combined, AND-logic querying** across all four filter types at once.
- **On-demand map layer fetching** — a dedicated "Fetch results to map layer" button; nothing expensive (building a `QgsVectorLayer`, downloading a photo) ever runs as a side effect of typing or clicking a filter. Every fetch creates its own new, uniquely-named layer (named from the active filters, e.g. `AADA: kirves · Pottery · Viking period`) — layers are never overwritten, and cleanup is left to the user.
- **"Clear all filters"** one-click reset of every filter at once.
- **Photo browsing** *(prototype stage — see [Known Limitations](#known-limitations))* — an opt-in "Include photos when fetching" checkbox and a "View photos for selected feature" carousel, backed by AADA's photograph repository re-hosted on GeoNode. Photos are fetched lazily, one at a time, only when actually viewed, and cached in memory for the current carousel session only.
- **Fully offline-first** — the plugin bundles its own copy of `master_data.csv` and builds/caches a local runtime GeoPackage the first time it's used. No network access is required for search, filtering, or fetching; only photo viewing needs a connection.

---

## Installation

### For plugin users

1. Download (or build, see below) the plugin zip.
2. In QGIS: **Plugins → Manage and Install Plugins → Install from ZIP**.
3. Select the zip and click **Install**.
4. Enable **AADA Explorer** in the Installed tab if it isn't already, then open it via its toolbar icon or the **Plugins** menu.

**Requirement:** QGIS's own bundled Python environment must already be able to `import geopandas` (and, transitively, `shapely`, `pyproj`, `fiona`) — these are compiled dependencies that cannot be vendored into the plugin zip the way the pure-Python `aada_explorer` package is. Confirm this via the QGIS Python Console before distributing to a new machine.

### For development

```bash
git clone https://github.com/Archeological-Artefact-Database-Finland/Aada-Explorer
cd gisaada
pip install -e .
pip install -r requirements.txt
```

To rebuild the distributable plugin zip after making changes, run `build_plugin_zip.py` (a plain Python script, no CLI arguments — edit the config constants at its top if your paths differ):

```python
import os
exec(open(os.path.expanduser("~/path/to/gisaada/build_plugin_zip.py")).read())
```

This vendors `aada_explorer/` and bundles `qgis_plugin/data/` (the runtime CSV and photo manifest) into `dist/aada_explorer_plugin.zip`, ready for **Install from ZIP**.

---

## Data Access

### Bundled dataset

The plugin ships its own copy of `master_data.csv` under `qgis_plugin/data/`. On first use, this is converted into a cached, geometry-bearing runtime GeoPackage stored under QGIS's own profile settings directory (not the plugin's install folder), keyed by a content hash of the CSV plus the current working CRS — the cache rebuilds automatically whenever either changes and never needs manual clearing otherwise.

`data-raw/master_data.csv` in this repository remains the actual source of truth; regenerate `qgis_plugin/data/master_data.csv` from it (and rebuild the plugin zip) whenever the underlying dataset is updated.

### Coordinate reference system

All geometry is expressed in a configurable **working CRS**, defaulting to EPSG:4326 (WGS84). It can be changed for a session via `aada_explorer.crs_config.set_working_epsg(...)`; every function that produces geometry reads this value live, so a change takes effect immediately. AADA's own coordinate columns — `X`/`Y` (WGS84) and `p`/`i` (KKJ / EPSG:2393) — are fixed facts about the source data, independent of this setting; they are simply the two possible inputs that get reprojected to whatever the working CRS currently is.

### Photographs

AADA's photograph repository is only downloadable from Zenodo as several large bulk zip archives (tens of GB total), with no way to fetch a single photo directly. This plugin instead resolves each artefact's `photo_id` against a small manifest (`qgis_plugin/data/photo_manifest.json`) mapping AADA photo identifiers to individually-addressable photos re-hosted as GeoNode Documents. Only this manifest — a few KB of plain text — is ever bundled with the plugin; actual image bytes are fetched over the network lazily, one photo at a time, only when a user opens the photo carousel for a specific artefact. See [Known Limitations](#known-limitations) for the current state of photo coverage.

### Data model

AADA Explorer consumes the canonical AADA schema unchanged — see the dataset's own documentation (linked under [Citation](#citation)) for full column definitions. The only additions made by this tool are a constructed `geometry` column (see above) and, for photo browsing, a lookup from the existing `photo_id` column against the manifest described above — no new artefact-level fields are invented.

---

## Usage

Opening the **AADA Explorer** panel (toolbar icon or Plugins menu) gives you:

1. **Search** — free-text box, matched against Type, Subtype, Site name, and Municipality by default.
2. **Category** — a dropdown of every distinct `Category` value; selecting one narrows results and updates the "fields shown for this category" list, which also becomes the fetched layer's attribute columns.
3. **Time period** — a horizontal timeline of every AADA sub-period; marker size reflects how many currently-matching rows fall into it. Click a marker to filter by it (multiple markers combine with OR logic); click a **Stone Age / Bronze Age / Iron Age** button to select a whole era at once.
4. **Area filter** — select polygon feature(s) on any active polygon layer and click **Use selected area** (requires the layer's CRS to exactly match the working CRS), or click **Use current map view** to filter to whatever's currently visible on the canvas (automatically reprojected if needed).
5. **Clear all filters** — resets everything above in one click.
6. **Results** — a live count and a capped preview list, updated on every filter change.
7. **Include photos when fetching** — optional checkbox; when checked, the fetched layer's attribute table includes each row's `photo_id`.
8. **Fetch results to map layer** — builds a real QGIS point layer from the current results, named after the active filters. Every click creates a new layer.
9. **View photos for selected feature** — with exactly one point selected on a fetched (photo-enabled) layer, opens a carousel of that artefact's available photos.
10. **Set GeoNode credentials...** — if a photo request returns HTTP 401, the target document isn't public; enter your GeoNode login here (kept in memory for the current QGIS session only, never written to disk).

---

## Architecture

The codebase is split along one hard boundary:

- **`aada_explorer/`** has no PyQGIS dependency whatsoever, except for one lazily-imported function (`export.export_layer`, so the rest of the package still imports cleanly with no QGIS installed at all). This means the entire query engine is directly testable with plain `pytest`, usable from a Jupyter notebook, and reusable by a future GeoNode-backed `DataProvider` or a web front end without rewriting any query logic.
- **`qgis_plugin/`** is PyQGIS-dependent by necessity, and calls into `aada_explorer` the same way any external caller would — through its public functions, never by reaching into internals.

Other recurring design choices worth knowing about when extending this codebase:

- **Mutable global configuration** (working CRS, GeoNode base URL, GeoNode credentials) is always exposed via `get_*()`/`set_*()` function pairs, never as a plain importable constant — `from module import CONSTANT` binds a frozen copy at import time, so a later change wouldn't be visible to anything that already imported it.
- **Filters fail loudly, not silently.** An unrecognised column name, a CRS mismatch, or a malformed polygon raises a specific, actionable exception rather than returning an empty or silently-wrong result.
- **Nothing expensive runs on every UI change.** Building a `QgsVectorLayer` or fetching a photo only happens on an explicit user action (Fetch / View photos), never as a side effect of typing in the search box or clicking a filter.

---

## Testing

```bash
pip install -r requirements.txt
pip install PyQt5 pytest-qt --break-system-packages   # needed only for tests/qgis_plugin/
pytest tests/ -v
```

`tests/qgis_plugin/` exercises real `PyQt5` widgets (via `pytest-qt`'s `qtbot` fixture) with `qgis.core`/`qgis.utils` mocked, so the dock widget's actual logic is tested without needing a running QGIS process. The root `tests/conftest.py` resets all mutable global configuration (working CRS, GeoNode base URL, GeoNode credentials) before and after every test, so state can never leak between tests regardless of execution order.

---

## Known Limitations

- Roughly 652 rows in the current `master_data.csv` extract have no usable coordinate in either the WGS84 (`X`/`Y`) or KKJ (`p`/`i`) column pair; these are dropped by default (`on_missing="drop"`) rather than crashing the pipeline, but have not yet been individually investigated.
- Stone Age and Bronze Age rows carrying no boolean period flag at all (relying only on free-text `Ajoitusperuste`) fall into a coarse "unspecified" bucket in `get_period_density()`, but are not currently reachable through the interactive timeline widget, since `filter_by_period()` only understands real flag columns.
- `category_fields.CATEGORY_FIELD_MAP` (which extra fields are shown per category) is a first-pass mapping derived from column semantics and the AADA dataset's own documentation, not yet cross-checked row-by-row against which fields are actually populated per category in the real data.
- The bundled photo manifest currently covers only a hand-built, 5-photo prototype, pending GeoNode admin approval to make the full photograph repository's documents publicly downloadable (an alternative is session-based credentialed access to private documents, already supported via **Set GeoNode credentials...**).
- The AADA photograph repository's Zenodo page shows a CC-BY-4.0 license badge alongside description text restricting use to noncommercial purposes — this inconsistency has not yet been resolved with the data stewards, and should be before wide redistribution of re-hosted photos.
- QGIS's bundled Python environment must already have `geopandas`, `shapely`, `pyproj`, and `fiona` available; confirm this on each new install target before distributing (see [Installation](#installation)).
- Approximately 45–50% of Finnish Iron Age material is not yet incorporated into the underlying AADA dataset itself — an inherited limitation, not specific to this tool (see the [AADA Zenodo record](https://zenodo.org/records/10437704)).

---

## Roadmap

- **GeoNode-backed `DataProvider`** — a second implementation of the `DataProvider` interface already defined in `aada_explorer/data_provider.py`, targeting a shared GeoNode deployment instead of a local GeoPackage, so multiple users can query the same dataset without each needing their own local copy.
- **Full-scale photo hosting** — bulk re-upload of the AADA photograph repository to GeoNode Documents (pending admin approval), replacing the current 5-photo prototype manifest with one generated automatically for the full dataset.
- **University of Turku branding** — the dock widget currently uses QGIS's own default styling; a themed version (green base, white text, per [UTU's visual guidelines](https://www.utu.fi/en/university/logo)) is planned.
- **Web front end** — a browser-based platform modeled on the [University of Tartu's archaeology platform](https://arh.ut.ee/en), reusing `aada_explorer`'s query engine behind a web API.

---

## Citation

This tool operates on the Archaeological Artefact Database of Finland (AADA). If you use AADA data — including results produced via this plugin — in a publication, please cite both the dataset and the associated paper:

**Dataset:**
> Pesonen, P., Moilanen, U., Roose, M., Saipio, J., Tiilikkala, J., Sanwal, M. U., Immonen, V., Vesakoski, O. & Onkamo, P. *Archaeological Artefact Database of Finland (AADA).* Zenodo. https://zenodo.org/records/10437704

**Paper:**
> Pesonen, P., Moilanen, U., Roose, M., Saipio, J., Tiilikkala, J., Sanwal, M. U., Immonen, V., Vesakoski, O. & Onkamo, P. Archaeological Artefact Database of Finland (AADA). *Nature Scientific Data* 11, 815 (2024). https://doi.org/10.1038/s41597-024-03602-8

**Photograph repository:**
> Moilanen, U., Pesonen, P., Saipio, J., Tiilikkala, J., Sanwal, M. *Archaeological Artefact Database of Finland (AADA), photograph repository.* Zenodo.

---

## Acknowledgments

- The AADA dataset's authors and the University of Turku, for the underlying data this tool is built on.
- Kartoza's [SpeciesExplorer](https://github.com/kartoza/SpeciesExplorer), for UI interaction-pattern inspiration.
- The QGIS, GeoPandas, and GeoNode projects, whose open infrastructure this plugin builds directly on top of.

---

## License

Two different sets of terms apply here:

- **The AADA dataset itself** is CC BY-NC 4.0 (non-commercial use with attribution) — see the [AADA Zenodo record](https://zenodo.org/records/10437704).
- **This plugin's own source code** — license not yet decided. *(Placeholder: choose and replace this section — e.g. a permissive license such as MIT for the code, while the bundled dataset remains under its own CC BY-NC terms regardless of the code license chosen.)*