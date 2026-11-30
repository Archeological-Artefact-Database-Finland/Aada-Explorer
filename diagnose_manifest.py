#!/usr/bin/env python3
"""diagnose_manifest.py -- explain unmatched files, risky 'trimmed' matches,
and which photo_ids have no photo. Reads build_photo_manifest.py's reports."""
import importlib.util
import re
from pathlib import Path

import pandas as pd

REPO_ROOT = Path.home() / "Documents" / "docker_tests" / "Aada-Explorer"
MASTER_CSV = REPO_ROOT / "data" / "master_data.csv"
PHOTOS_PY = REPO_ROOT / "aada_explorer" / "photos.py"
REPORT_DIR = Path.home() / "Documents" / "Aada preprocessing" / "reports" / "manifest"

spec = importlib.util.spec_from_file_location("aada_photos", PHOTOS_PY)
ph = importlib.util.module_from_spec(spec); spec.loader.exec_module(ph)
key = ph.normalize_photo_key

pd.set_option("display.width", 220); pd.set_option("display.max_colwidth", 60)
DUP = re.compile(r"\s*\(\d+\)$")
COLL_MAIN = re.compile(r"^\s*([^\W\d_]+(?:/[^\W\d_]+)?)\s*(\d+)")

m = pd.read_csv(REPORT_DIR / "matches.csv", keep_default_na=False)
df = pd.read_csv(MASTER_CSV, dtype=str, keep_default_na=False, index_col=0)
for c in ["photo_id", "Collection", "Main number", "Subnumber", "Category"]:
    df[c] = df[c].str.strip()
df["Main number"] = df["Main number"].str.replace(r"\.0$", "", regex=True)
m["folder"] = m.path.str.split("/").str[-2]

# --- 1. Unmatched files -------------------------------------------------------
cm_rows = df.groupby([df.Collection.str.casefold(), df["Main number"]])
cm_index = {k: g for k, g in cm_rows}

def why(pid):
    mm = COLL_MAIN.match(pid)
    if not mm:
        return "no collection+number in name"
    k = (mm[1].casefold(), mm[2])
    if k not in cm_index:
        return "collection+main NOT in data"
    g = cm_index[k]
    if (g.photo_id != "").sum() == 0:
        return "collection+main in data, rows have no photo_id"
    return "collection+main in data, subnumber not"

un = m[m.level == "unmatched"].copy()
un["why"] = un.photo_id.map(why)
print(f"=== UNMATCHED: {len(un)} files ===")
print(un.why.value_counts().to_string())
print("\nBy folder:\n" + un.folder.value_counts().to_string())

def existing_ids(pid):
    mm = COLL_MAIN.match(pid)
    g = cm_index.get((mm[1].casefold(), mm[2])) if mm else None
    return " | ".join(g.photo_id.replace("", "(empty)").head(4)) if g is not None else ""

sub = un[un.why == "collection+main in data, subnumber not"].sample(
    n=min(25, (un.why == "collection+main in data, subnumber not").sum()), random_state=1)
print("\nSample 'subnumber not in data' (file key  ->  photo_ids that DO exist for that number):")
for pid in sub.photo_id:
    print(f"   {pid:35}  ->  {existing_ids(pid)}")
print("\nSample 'no collection+number' / 'NOT in data':")
print(un[un.why.isin(["no collection+number in name", "collection+main NOT in data"])]
      [["folder", "label", "why"]].head(25).to_string(index=False))
un.to_csv(REPORT_DIR / "unmatched_explained.csv", index=False)

# --- 2. Split 'trimmed' into safe (photo letter) and risky (name cut) ----------
tr = m[m.level == "trimmed"].copy()
def trim_kind(r):
    label = DUP.sub("", r.label).removeprefix("Find card: ")
    rest = key(label)[len(key(r.photo_id)):] if key(label).startswith(key(r.photo_id)) else "?"
    return "photo letter" if re.fullmatch(r"[a-z]{1,2}", rest) else "name cut"
tr["kind"] = tr.apply(trim_kind, axis=1)
print(f"\n=== TRIMMED: {len(tr)} ===\n" + tr.kind.value_counts().to_string())
cut = tr[tr.kind == "name cut"]
print("\n'name cut' matches -- CHECK THESE (label  ->  attached to photo_id):")
for _, r in cut.head(40).iterrows():
    print(f"   {r.label:55} -> {r.photo_id}")
cut.to_csv(REPORT_DIR / "trimmed_name_cut.csv", index=False)

# --- 3. Range photo_ids the range matcher can't read -------------------------
pids = pd.Series(sorted({p for p in df.photo_id if p}))
odd = pids[pids.str.contains(r"[-,]") & ~pids.map(key).str.match(r"^.+_\d+-\d+$")]
print(f"\n=== photo_ids with '-' or ',' NOT in simple 'X_lo-hi' form: {len(odd)} ===")
print(odd.head(20).tolist())

# --- 4. photo_ids without any photo, by category ----------------------------
no_photo = set((REPORT_DIR / "photo_ids_without_photo.txt").read_text(encoding="utf-8").splitlines())
rows = df[df.photo_id.isin(no_photo)]
print(f"\n=== photo_ids without photo: {len(no_photo)} ({len(rows)} rows), by Category ===")
print(rows.Category.value_counts().to_string())