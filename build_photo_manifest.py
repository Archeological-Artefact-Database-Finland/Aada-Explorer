#!/usr/bin/env python3
"""
build_photo_manifest.py -- photo_manifest.json from the uploaded display/
folder, matched against master_data.csv, plus QA reports.

Run AFTER the rebuild + upload (it describes exactly what is on the server):
  python3 build_photo_manifest.py
"""
from __future__ import annotations

import csv
import datetime as dt
import hashlib
import importlib.util
import json
import re
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

import pandas as pd

# ---------------------------------------------------------------------------
# CONFIG
# ---------------------------------------------------------------------------
REPO_ROOT = Path.home() / "Documents" / "docker_tests" / "Aada-Explorer"
MASTER_CSV = REPO_ROOT / "data" / "master_data.csv"
PHOTOS_PY = REPO_ROOT / "aada_explorer" / "photos.py"
OUTPUT = REPO_ROOT / "qgis_plugin" / "data" / "photo_manifest.json"

PREP = Path.home() / "Documents" / "Aada preprocessing"
DISPLAY_DIR = PREP / "photos_resized" / "display"
REPORT_DIR = PREP / "reports" / "manifest"

BASE_URL = "https://aadakuvat.utu.fi/aada/display"
SOURCE = "https://doi.org/10.5281/zenodo.11256533"
ATTRIBUTION = ("Photos: Moilanen et al. 2024; Pesonen et al. 2024. Archaeological Artefact "
               "Database of Finland (AADA), doi:10.5281/zenodo.11256533. CC BY 4.0.")

FIND_CARDS = "attach"            # "attach" (as labelled extra photo) or "exclude"
ALIASES = {                      # casefolded cleaned stem -> corrected stem
    "nybger 73 a": "Nyberg 73 a",
}
EXCLUDE_PATHS: set[str] = set()  # paths relative to display/, e.g. confirmed mislabels
# ---------------------------------------------------------------------------

spec = importlib.util.spec_from_file_location("aada_photos", PHOTOS_PY)
_photos = importlib.util.module_from_spec(spec)
spec.loader.exec_module(_photos)
key = _photos.normalize_photo_key          # the plugin's own normaliser

EXT_IN_STEM = re.compile(r"\.(?:jpe?gs?|jog|jp|pg)(?=$|[\s_(])", re.I)
DUP_MARK = re.compile(r"\s*\((\d+)\)\s*$")
FIND_CARD = re.compile(r"^löytötiedot\s+", re.I)
ID_PREFIX = re.compile(r"^([^\W\d_]+\s*\d+(?:\s*[_;,.]\s*\d+)?)(?=\D|$)")
RANGE = re.compile(r"^(?P<pre>.+_)(?P<lo>\d+)-(?P<hi>\d+)$")
SINGLE = re.compile(r"^(?P<pre>.+_)(?P<n>\d+)$")


def loose(s: str) -> str:
    s = re.sub(r"[;,.\-]+", "_", key(s))
    return re.sub(r"_+", "_", s).strip("_")


def strip_letter(s: str):
    m = re.match(r"^(.*\d)\s*[A-Za-z]$", s) or re.match(r"^(.*\S)\s+[A-Za-z]$", s)
    return m.group(1).strip() if m else None


def candidates(s: str) -> list[str]:
    out, cur = [], s
    for _ in range(3):
        if cur and cur not in out:
            out.append(cur)
        cur = strip_letter(cur) if cur else None
        if not cur:
            break
    m = ID_PREFIX.match(s)
    if m and m.group(1) not in out:
        out.append(m.group(1))
    return out


def natural(text: str):
    return [int(t) if t.isdigit() else t.casefold() for t in re.split(r"(\d+)", text)]


def sha1(path: Path) -> str:
    return hashlib.sha1(path.read_bytes()).hexdigest()


def main():
    df = pd.read_csv(MASTER_CSV, dtype=str, keep_default_na=False, index_col=0)
    pid_col = df["photo_id"].str.strip()
    pids = sorted({p for p in pid_col if p})

    strict_idx, loose_idx, ranges = {}, {}, defaultdict(list)
    for p in pids:
        strict_idx.setdefault(key(p), p)
        loose_idx.setdefault(loose(p), p)
        m = RANGE.match(key(p))
        if m and int(m["lo"]) <= int(m["hi"]):
            ranges[m["pre"]].append((int(m["lo"]), int(m["hi"]), p))

    def resolve(cands):
        for i, c in enumerate(cands):
            k = key(c)
            if k in strict_idx:
                return strict_idx[k], "exact" if i == 0 else "trimmed"
            if loose(c) in loose_idx:
                return loose_idx[loose(c)], "punctuation"
            m = SINGLE.match(k)
            if m:
                hits = [(hi - lo, p) for lo, hi, p in ranges.get(m["pre"], [])
                        if lo <= int(m["n"]) <= hi]
                if hits:
                    return min(hits)[1], "range"
        return None, "unmatched"

    out: dict[str, list[dict]] = defaultdict(list)
    seen_hash: dict[str, dict[str, str]] = defaultdict(dict)
    stats = Counter()
    matches, duplicates = [], []

    for path in sorted(DISPLAY_DIR.rglob("*.jpg")):
        rel = unicodedata.normalize("NFC", path.relative_to(DISPLAY_DIR).as_posix())
        if rel in EXCLUDE_PATHS:
            stats["excluded (config)"] += 1
            continue

        s = EXT_IN_STEM.sub("", unicodedata.normalize("NFC", path.stem).strip())
        dup = DUP_MARK.search(s)
        s = DUP_MARK.sub("", s).strip(" _-.")
        kind = "photo"
        if FIND_CARD.match(s):
            if FIND_CARDS == "exclude":
                stats["find card (excluded)"] += 1
                continue
            kind, s = "find_card", FIND_CARD.sub("", s)
        s = ALIASES.get(s.casefold(), s)

        pid, level = resolve(candidates(s))
        if pid is None:
            pid = strip_letter(s) or s          # keep it, keyed by its own base name
        label = f"{s} ({dup.group(1)})" if dup else s

        h = sha1(path)
        if h in seen_hash[key(pid)]:
            stats["duplicate image (dropped)"] += 1
            duplicates.append((rel, seen_hash[key(pid)][h], pid))
            continue
        seen_hash[key(pid)][h] = rel

        entry = {"path": rel, "label": label}
        if kind != "photo":
            entry["kind"] = kind
            label = f"Find card: {label}"
            entry["label"] = label
        out[pid].append(entry)
        stats[level] += 1
        matches.append((rel, label, pid, level))

    photos = {
        pid: sorted(entries, key=lambda e: (e.get("kind") == "find_card", natural(e["label"])))
        for pid, entries in sorted(out.items(), key=lambda kv: natural(kv[0]))
    }
    manifest = {
        "manifest_version": 2,
        "generated": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "source": SOURCE,
        "attribution": ATTRIBUTION,
        "base_url": BASE_URL,
        "photos": photos,
    }
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps(manifest, ensure_ascii=False, separators=(",", ":")),
                      encoding="utf-8")

    # --- Reports ------------------------------------------------------------
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    with open(REPORT_DIR / "matches.csv", "w", newline="", encoding="utf-8") as f:
        csv.writer(f).writerows([("path", "label", "photo_id", "level"), *matches])
    with open(REPORT_DIR / "duplicates_dropped.csv", "w", newline="", encoding="utf-8") as f:
        csv.writer(f).writerows([("dropped", "kept", "photo_id"), *duplicates])

    covered = {key(p) for p in photos if key(p) in strict_idx}
    rows_with_pid = pid_col != ""
    rows_covered = pid_col.map(key).isin(covered) & rows_with_pid
    (REPORT_DIR / "unmatched_files.txt").write_text(
        "\n".join(r for r, _, _, lvl in matches if lvl == "unmatched"), encoding="utf-8")
    (REPORT_DIR / "photo_ids_without_photo.txt").write_text(
        "\n".join(p for p in pids if key(p) not in covered), encoding="utf-8")

    n_files = sum(len(v) for v in photos.values())
    print(f"Manifest: {len(photos)} keys, {n_files} photos, "
          f"{OUTPUT.stat().st_size / 1e6:.1f} MB -> {OUTPUT}")
    print("Match levels:", dict(stats.most_common()))
    print(f"photo_ids with >=1 photo:  {len(covered)} / {len(pids)}")
    print(f"Rows with >=1 photo:       {int(rows_covered.sum())} / {int(rows_with_pid.sum())}")
    print(f"Reports in {REPORT_DIR}")


if __name__ == "__main__":
    main()