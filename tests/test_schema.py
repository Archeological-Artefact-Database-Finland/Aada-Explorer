"""
Unit tests for aada_explorer.schema.

Run this file two ways, no CLI arguments needed either way:
    - As a script:        run it (e.g. via your editor's "Run" button, or
                           `python test_schema.py` if you do use a terminal)
    - In a Jupyter cell:  paste the whole file into a cell and run it, or
                           %run test_schema.py
"""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

import pandas as pd

# Make sure the project root (containing the aada_explorer package) is
# importable regardless of where this file is run from.
try:
    _here = Path(__file__).resolve()
except NameError:  # no __file__ when pasted directly into a notebook cell
    _here = Path.cwd()
sys.path.insert(0, str(_here.parents[1]))

from aada_explorer import schema  # noqa: E402

# Locate the real sample data file path relative to the test location
REAL_SAMPLE_PATH = _here.parents[1] / "data" / "sample" / "sample_master_data.csv"


def _base_row(**overrides) -> dict:
    """One syntactically valid row covering every canonical column, with
    sensible defaults and every unset field as a genuine missing value
    (pd.NA) rather than an empty string, so behaviour matches what a real
    CSV round-trip produces. Pass overrides to tweak fields for a test."""
    row = {col: pd.NA for col in schema.ALL_COLUMNS}
    row.update(
        {
            "Phase": "Iron Age",
            "Site id": "123",
            "Municipality": "Turku",
            "Site name": "Example site",
            "Collection": "KM",
            "Main number": "1000",
            "Subnumber": "1",
            "p": "6700000",
            "i": "23000",
            "z": "10",
            "X": "22.30",
            "Y": "60.45",
            "Category": "Pottery",
            "Type": "Rim sherd",
            "Certainty": "1",  # Data dictionary says 1=certain, 2=probable, 3=possible
            "Integrity": "0",  # Boolean flag (FALSE / not intact)
            "Length (mm)": "45.2",
            "Width (mm)": "30.1",
            "Thickness (mm)": "8.0",
            "Count (1-10)": "3",
            "Decoration": "1",  # Boolean flag (TRUE / presence)
            "Decoration elements (Finnish)": "cord impressed",  # Text description belongs here
            "Wave motif": "1",
            "Grid motif": "0",
            "Cord impression": "x",
            "Ajoitusperuste": "typology",
            "Viking period": "1",
            "Settlement site": "1",
            "Other notes (Finnish)": "esimerkki",
            "photo_id": "IMG_0001",
        }
    )
    row.update(overrides)
    return row


def _write_csv(rows: list, tmpdir: Path, name: str = "master_data.csv") -> Path:
    path = tmpdir / name
    pd.DataFrame(rows).to_csv(path, index=False)
    return path


class TestLoadMasterDataValid(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmpdir = Path(self._tmp.name)
        rows = [
            _base_row(Phase="Stone Age", Category="Stone tools", **{"Site id": "1"}),
            _base_row(Phase="Bronze Age", Category="Bronze objects", **{"Site id": "2"}),
            _base_row(Phase="Iron Age", Category="Pottery", **{"Site id": "3"}),
        ]
        self.csv_path = _write_csv(rows, self.tmpdir)

    def tearDown(self):
        self._tmp.cleanup()

    def test_returns_dataframe_with_expected_row_count(self):
        df = schema.load_master_data(self.csv_path)
        self.assertEqual(len(df), 3)

    def test_numeric_columns_are_numeric(self):
        df = schema.load_master_data(self.csv_path)
        for col in ["p", "i", "X", "Y", "Length (mm)", "Count (1-10)"]:
            self.assertTrue(pd.api.types.is_numeric_dtype(df[col]), col)

    def test_boolean_columns_are_boolean(self):
        df = schema.load_master_data(self.csv_path)
        for col in ["Viking period", "Settlement site", "Wave motif", "Integrity", "Decoration"]:
            self.assertEqual(df[col].dtype.name, "boolean", col)
        self.assertTrue(bool(df["Viking period"].iloc[0]))
        # "Crust" was never set -> missing -> False, per ASSUMPTION 2.
        self.assertFalse(bool(df["Crust"].iloc[0]))

    def test_string_columns_are_string_dtype(self):
        df = schema.load_master_data(self.csv_path)
        for col in ["Phase", "Site name", "Category", "Decoration elements (Finnish)"]:
            self.assertEqual(df[col].dtype.name, "string", col)

    def test_all_three_phases_load(self):
        df = schema.load_master_data(self.csv_path)
        self.assertSetEqual(set(df["Phase"]), {"Stone Age", "Bronze Age", "Iron Age"})


class TestLoadMasterDataInvalid(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmpdir = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def test_missing_required_column_raises(self):
        df = pd.DataFrame([_base_row()]).drop(columns=["Category"])
        path = self.tmpdir / "missing_col.csv"
        df.to_csv(path, index=False)
        with self.assertRaises(schema.SchemaValidationError) as ctx:
            schema.load_master_data(path)
        self.assertIn("Category", str(ctx.exception))

    def test_missing_required_value_raises(self):
        path = _write_csv([_base_row(**{"Site id": ""})], self.tmpdir)
        with self.assertRaises(schema.SchemaValidationError) as ctx:
            schema.load_master_data(path)
        self.assertIn("Site id", str(ctx.exception))

    def test_bad_numeric_value_raises_in_strict_mode(self):
        path = _write_csv([_base_row(**{"Length (mm)": "not-a-number"})], self.tmpdir)
        with self.assertRaises(schema.SchemaValidationError) as ctx:
            schema.load_master_data(path)
        self.assertIn("Length (mm)", str(ctx.exception))

    def test_bad_numeric_value_only_warns_when_not_strict(self):
        path = _write_csv([_base_row(**{"Length (mm)": "not-a-number"})], self.tmpdir)
        with self.assertWarns(UserWarning):
            df = schema.load_master_data(path, strict=False)
        self.assertTrue(pd.isna(df["Length (mm)"].iloc[0]))

    def test_unrecognised_boolean_value_raises(self):
        path = _write_csv([_base_row(**{"Viking period": "maybe"})], self.tmpdir)
        with self.assertRaises(schema.SchemaValidationError) as ctx:
            schema.load_master_data(path)
        self.assertIn("Viking period", str(ctx.exception))

    def test_missing_file_raises_file_not_found(self):
        with self.assertRaises(FileNotFoundError):
            schema.load_master_data(self.tmpdir / "does_not_exist.csv")

    def test_unexpected_extra_column_only_warns(self):
        df = pd.DataFrame([_base_row()])
        df["Not In Schema"] = "surprise"
        path = self.tmpdir / "extra_col.csv"
        df.to_csv(path, index=False)
        with self.assertWarns(UserWarning):
            loaded = schema.load_master_data(path)
        self.assertEqual(len(loaded), 1)


class TestValidateSchemaDirectly(unittest.TestCase):
    def test_valid_dataframe_passes(self):
        df = pd.DataFrame([_base_row()])
        issues = schema.validate_schema(df, raise_on_error=False)
        self.assertEqual(issues, [])

    def test_require_all_columns_flags_missing_optional_columns(self):
        df = pd.DataFrame([_base_row()]).drop(columns=["Mon1"])
        issues = schema.validate_schema(df, require_all_columns=True, raise_on_error=False)
        self.assertTrue(any("Mon1" in i for i in issues))

    def test_schema_definition_has_no_gaps_or_duplicates(self):
        # Guards the module-level assertions in schema.py itself.
        self.assertEqual(len(schema.ALL_COLUMNS), len(set(schema.ALL_COLUMNS)))
        classified = set(schema.NUMERIC_COLUMNS) | set(schema.BOOLEAN_COLUMNS) | set(schema.STRING_COLUMNS)
        self.assertSetEqual(classified, set(schema.ALL_COLUMNS))


class TestAllColumnsMatchesRealHeader(unittest.TestCase):
    def test_all_columns_matches_known_master_data_header(self):
        # Pinned to the exact master_data.csv header supplied for this
        # schema update. If this test fails, either ALL_COLUMNS drifted
        # from the real file, or the real file's header changed again —
        # in the latter case, update this string too.
        known_header = (
            "Phase,Site id,Municipality,Site name,Collection,Main number,Subnumber,"
            "p,i,z,m1,m2,m3,n1,n2,n3,n4,p1,p2,r1,r2,Category,Type,Subtype,"
            "Subtype (Finnish),Certainty,Integrity,Length (mm),Width (mm),"
            "Thickness (mm),Fragment length (mm),Fragment width (mm),"
            "Fragment thickness (mm),Other notes (Finnish),X,Y,"
            "Main temper (Finnish),Other tempers (Finnish),Count (1-10),"
            "Count (10-100),Count (>100),Subtype 2,Subtype 2 (Finnish),"
            "Rock type (Finnish),Length,Mon1,Mon2,Mon3,Mon4,Mon5,Mon6,"
            "Ajoitusperuste,Type (Finnish),Preroman IA,Early Roman IA,"
            "Late Roman IA,Migration period,Merovingian period,Viking period,"
            "Crusade period,1100-1300,1400-1500,Settlement site,"
            "Cremation cemetery,Inhumation cemetery,Stray find,Cairn,Hoard,"
            "Other context,Decoration,Wave motif,Grid motif,Cord impression,"
            "Decoration elements (Finnish),Wall thickness 1 (mm),"
            "Wall thickness 2 (mm),Rim thickness 1 (mm),Rim thickness 2 (mm),"
            "Crust,Stone art (Finnish),photo_id"
        )
        self.assertEqual(schema.ALL_COLUMNS, known_header.split(","))


class TestDiffColumnsAgainstCsv(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmpdir = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def test_reports_missing_and_extra_columns(self):
        df = pd.DataFrame([_base_row()]).drop(columns=["Mon1"])
        df["Some Future Field"] = "x"
        path = self.tmpdir / "real_shaped.csv"
        df.to_csv(path, index=False)
        diff = schema.diff_columns_against_csv(path)
        self.assertIn("Mon1", diff["missing_from_csv"])
        self.assertIn("Some Future Field", diff["extra_in_csv"])


@unittest.skipUnless(REAL_SAMPLE_PATH.exists(), f"Sample data file not found at {REAL_SAMPLE_PATH}")
class TestSampleSubsetFile(unittest.TestCase):
    def test_sample_subset_loads_cleanly(self):
        df = schema.load_master_data(REAL_SAMPLE_PATH, strict=False)
        self.assertGreater(len(df), 0)


if __name__ == "__main__":
    unittest.main(argv=["ignored"], exit=False, verbosity=2)