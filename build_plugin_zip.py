"""
build_plugin_zip.py
=====================

Builds a distributable QGIS plugin .zip for AADA Explorer, suitable for
QGIS's Plugin Manager -> "Install from ZIP" flow.

WHAT THIS DOES
---------------
1. Copies qgis_plugin/ (metadata.txt, __init__.py, plugin.py,
   dock_widget.py, resources/)  into a staging folder named after the
   plugin's TECHNICAL name (PLUGIN_TECHNICAL_NAME below) -- this name is
   what becomes the installed folder name under QGIS's plugins directory,
   and MUST be the sole top-level folder inside the zip.
2. Vendors (copies) the core aada_explorer/ package as a SUBFOLDER inside
   that staging folder, so the zip is self-contained for the pure-Python
   query/search/temporal logic -- no separate pip install needed by
   whoever installs the zip.
3. Zips the staging folder into dist/<PLUGIN_TECHNICAL_NAME>.zip with the
   correct internal layout (top-level folder = PLUGIN_TECHNICAL_NAME).

WHAT THIS DELIBERATELY DOES NOT DO
--------------------------------------
- Does NOT vendor geopandas / shapely / pyproj / fiona. These are
  compiled C-extension packages, not pure Python -- they cannot simply be
  copied into a zip and expected to work on someone else's OS/CPU
  architecture. They must already be importable in the target QGIS
  Python environment (QGIS bundles its own GDAL/PROJ/GEOS, which these
  packages build against). TEST THIS on a second machine / a student's
  machine before wide distribution -- see the checklist printed at the
  end of this script.
- Does NOT touch tests/, notebooks/, .git, data-raw/master_data.csv, or
  any dev-only files -- only what's needed at runtime ships.

HOW TO RUN
-----------
Just run this file directly (python build_plugin_zip.py) or paste its
contents into a notebook cell -- there are no command-line arguments;
edit the CONFIG block below instead.
"""

import os
import shutil
import zipfile

# ---------------------------------------------------------------------------
# CONFIG -- edit these if your layout differs
# ---------------------------------------------------------------------------

REPO_ROOT = os.path.expanduser("~/Documents/docker_tests/Aada-Explorer")
QGIS_PLUGIN_SOURCE_DIR = os.path.join(REPO_ROOT, "qgis_plugin")
CORE_PACKAGE_SOURCE_DIR = os.path.join(REPO_ROOT, "aada_explorer")

# Source master_data.csv to bundle into the plugin (adjust to wherever
# your actual master file lives -- the AADA README's repo layout uses
# data-raw/master_data.csv).
MASTER_CSV_SOURCE_PATH = os.path.join(REPO_ROOT, "data", "master_data.csv")

# This becomes the installed folder name under QGIS's plugins directory,
# and the sole top-level folder name inside the distributed zip. Chosen
# distinct from "aada_explorer" (the vendored subfolder name) to avoid
# any name collision between the plugin folder and the package it vendors.
PLUGIN_TECHNICAL_NAME = "aada_explorer_plugin"

BUILD_DIR = os.path.join(REPO_ROOT, "build")
DIST_DIR = os.path.join(REPO_ROOT, "dist2")

# ---------------------------------------------------------------------------
# Build steps
# ---------------------------------------------------------------------------

staging_dir = os.path.join(BUILD_DIR, PLUGIN_TECHNICAL_NAME)

# 1. Clean any previous build
if os.path.isdir(BUILD_DIR):
    shutil.rmtree(BUILD_DIR)
os.makedirs(staging_dir)

# 2. Copy the plugin UI code (qgis_plugin/*) into the staging folder
print(f"Copying plugin UI code from {QGIS_PLUGIN_SOURCE_DIR} ...")
for item in os.listdir(QGIS_PLUGIN_SOURCE_DIR):
    src = os.path.join(QGIS_PLUGIN_SOURCE_DIR, item)
    dst = os.path.join(staging_dir, item)
    if os.path.isdir(src):
        shutil.copytree(src, dst)
    else:
        shutil.copy2(src, dst)

# 3. Vendor the core aada_explorer/ package as a subfolder, excluding
#    dev-only clutter (tests, __pycache__, .pyc files)
print(f"Vendoring core package from {CORE_PACKAGE_SOURCE_DIR} ...")
vendored_dest = os.path.join(staging_dir, "aada_explorer")


def _ignore_dev_files(directory, contents):
    ignored = set()
    for name in contents:
        if name in ("__pycache__", ".pytest_cache") or name.endswith(".pyc"):
            ignored.add(name)
    return ignored

# 3b. Bundle master_data.csv into the staged plugin's data/ folder, so
#     the installed plugin is self-contained -- see
#     aada_explorer.runtime_cache for how it's turned into a cached
#     runtime GeoPackage on first use.
if not os.path.isfile(MASTER_CSV_SOURCE_PATH):
    raise FileNotFoundError(
        f"MASTER_CSV_SOURCE_PATH does not exist: {MASTER_CSV_SOURCE_PATH}\n"
        "Update this constant at the top of build_plugin_zip.py to point "
        "at your actual master_data.csv."
    )

print(f"Bundling master_data.csv from {MASTER_CSV_SOURCE_PATH} ...")
bundled_data_dir = os.path.join(staging_dir, "data")
os.makedirs(bundled_data_dir, exist_ok=True)
shutil.copy2(MASTER_CSV_SOURCE_PATH, os.path.join(bundled_data_dir, "master_data.csv"))


shutil.copytree(CORE_PACKAGE_SOURCE_DIR, vendored_dest, ignore=_ignore_dev_files)

# 4. Zip the staging folder, preserving PLUGIN_TECHNICAL_NAME as the
#    single top-level folder inside the archive (required by QGIS)
os.makedirs(DIST_DIR, exist_ok=True)
zip_path = os.path.join(DIST_DIR, f"{PLUGIN_TECHNICAL_NAME}.zip")
if os.path.exists(zip_path):
    os.remove(zip_path)

print(f"Zipping to {zip_path} ...")
with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
    for root, dirs, files in os.walk(staging_dir):
        for file in files:
            file_path = os.path.join(root, file)
            # arcname must start with PLUGIN_TECHNICAL_NAME/... , not the
            # full local filesystem path
            arcname = os.path.relpath(file_path, BUILD_DIR)
            zf.write(file_path, arcname)

print()
print("Build complete:", zip_path)
print()
print("NEXT STEPS / CHECKLIST before distributing:")
print("  1. In QGIS: Plugins > Manage and Install Plugins > Install from ZIP,")
print(f"     select {zip_path}")
print("  2. Confirm the plugin loads and the (still-empty, Phase 4.1) dock")
print("     widget opens -- same manual check as installing qgis_plugin/ directly.")
print("  3. IMPORTANT: this zip does NOT include geopandas/shapely/pyproj/fiona.")
print("     Before giving this to anyone else, confirm THEIR QGIS install can")
print("     already `import geopandas` (run the same check we used earlier:")
print("     paste `import geopandas; print(geopandas.__version__)` into their")
print("     QGIS Python Console). If it's missing there, this zip will import")
print("     successfully but fail as soon as aada_explorer.geometry is used.")