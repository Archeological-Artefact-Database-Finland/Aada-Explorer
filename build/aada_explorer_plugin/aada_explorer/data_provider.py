"""
aada_explorer.data_provider
=============================

Abstract DataProvider interface + LocalCsvProvider, the first concrete
backend (despite the name, it's backed by the Phase 1.4 GeoPackage, not
the raw CSV -- "LocalCsvProvider" names the data's origin/source-of-truth,
not the runtime storage format).

No PyQGIS imports anywhere in this module. This is deliberate: the same
interface must be reusable by a future GeoNode-backed provider and by a
possible standalone web front end, so it has to stay a plain Python/
GeoPandas package.

DESIGN NOTES
------------
- search() does a case-insensitive substring match across a default set
  of text fields (Type, Subtype, Site name, Municipality), or a caller
  supplied field list.
- filter_by_category() matches the Category column, case-insensitive,
  exact match against one or more requested category values.
- filter_by_temporal_range() takes one or more period-flag column names
  (see schema.DATING_PERIOD_FIELDS) and returns rows where ANY of the
  requested period flags is True. This is deliberately simple for 2.1;
  Phase 2.4's temporal.py will add period-bucket density helpers and
  handle Stone/Bronze Age rows that predate the Iron Age flag columns.
- All three methods return a GeoDataFrame (a filtered view/copy of the
  provider's data), never a new provider instance, keeping composition
  straightforward for Phase 2.5's combined query() function.
- Every row in the backing GeoPackage is expected to already have valid
  coordinates (enforced upstream by geometry.build_point_geometry /
  MissingCoordinateError at GeoPackage-build time). LocalCsvProvider does
  NOT re-catch or suppress that check; if you construct a GeoPackage some
  other way and it slips missing coordinates through, that's a data bug
  that should surface, not be silently handled here.
"""

from __future__ import annotations

import warnings

from abc import ABC, abstractmethod
from pathlib import Path
from typing import List, Optional, Sequence, Union

import geopandas as gpd
import pandas as pd

from .schema import DATING_PERIOD_FIELDS
from .geometry import load_runtime_geopackage

DEFAULT_SEARCH_FIELDS: List[str] = ["Type", "Subtype", "Site name", "Municipality"]


class DataProvider(ABC):
    """
    Abstract interface every backend (local GeoPackage, GeoNode, future
    web API) must implement. Keeping this ABC-based and dependency-free
    (no PyQGIS, no filesystem assumptions beyond a constructor) is what
    lets the QGIS dock widget, a GeoNode client, and a possible web
    front end all share the same search/filter logic.
    """

    @abstractmethod
    def search(
        self,
        query: str,
        fields: Optional[Sequence[str]] = None,
    ) -> gpd.GeoDataFrame:
        """Case-insensitive substring search across one or more text fields."""
        raise NotImplementedError

    @abstractmethod
    def filter_by_category(
        self,
        categories: Union[str, Sequence[str]],
    ) -> gpd.GeoDataFrame:
        """Return rows whose Category matches one of the given value(s)."""
        raise NotImplementedError

    @abstractmethod
    def filter_by_temporal_range(
        self,
        periods: Union[str, Sequence[str]],
    ) -> gpd.GeoDataFrame:
        """Return rows where any of the given period-flag columns is True."""
        raise NotImplementedError


class LocalCsvProvider(DataProvider):
    """
    Local, offline-first DataProvider backed by the Phase 1.4 runtime
    GeoPackage (itself derived from master_data.csv). This is the
    provider the QGIS plugin will use directly; a future GeoNode-backed
    provider implements the same DataProvider interface against a remote
    service instead of a local file.
    """

    def __init__(
        self,
        gpkg_path: Union[str, Path],
        layer_name: str = "aada_master",
    ):
        self.gpkg_path = Path(gpkg_path)
        self.layer_name = layer_name
        self._data: gpd.GeoDataFrame = load_runtime_geopackage(
            self.gpkg_path, layer_name=self.layer_name
        )

    @property
    def data(self) -> gpd.GeoDataFrame:
        """Full backing dataset, read-only by convention (returns the live frame)."""
        return self._data

    def search(
        self,
        query: str,
        fields: Optional[Sequence[str]] = None,
    ) -> gpd.GeoDataFrame:
        if not query:
            # Empty query -> empty result, not "match everything".
            return self._data.iloc[0:0].copy()

        search_fields = list(fields) if fields else DEFAULT_SEARCH_FIELDS
        missing = [f for f in search_fields if f not in self._data.columns]
        if missing:
            raise KeyError(f"search() field(s) not present in data: {missing}")

        query_lower = query.strip().lower()
        mask = pd.Series(False, index=self._data.index)
        for field in search_fields:
            col = self._data[field].astype("string").str.lower()
            mask = mask | col.str.contains(query_lower, na=False, regex=False)

        return self._data.loc[mask].copy()

    def filter_by_category(
        self,
        categories: Union[str, Sequence[str]],
    ) -> gpd.GeoDataFrame:
        if "Category" not in self._data.columns:
            raise KeyError("filter_by_category() requires a 'Category' column")

        if isinstance(categories, str):
            categories = [categories]
        if not categories:
            return self._data.iloc[0:0].copy()

        wanted = {c.strip().lower() for c in categories}
        col_lower = self._data["Category"].astype("string").str.lower()
        mask = col_lower.isin(wanted)

        return self._data.loc[mask].copy()

    def filter_by_temporal_range(
        self,
        periods: Union[str, Sequence[str]],
    ) -> gpd.GeoDataFrame:
        if isinstance(periods, str):
            periods = [periods]
        if not periods:
            return self._data.iloc[0:0].copy()

        # Genuinely unrecognised period names (typos, non-AADA columns) are
        # still a hard error -- these can never be valid regardless of which
        # dataset instance is loaded.
        unknown = [p for p in periods if p not in DATING_PERIOD_FIELDS]
        if unknown:
            raise KeyError(
                f"filter_by_temporal_range() got unrecognised period column(s) "
                f"{unknown}; expected values from schema.DATING_PERIOD_FIELDS"
            )

        # A period name can be valid per the canonical schema but simply not
        # present as a column in *this* dataset instance (e.g. an extract that
        # dropped always-empty columns). That's not an error -- it just means
        # zero rows can match that period, so it contributes an all-False mask.
        mask = pd.Series(False, index=self._data.index)
        for period in periods:
            if period not in self._data.columns:
                warnings.warn(
                    f"filter_by_temporal_range(): period column '{period}' is "
                    "valid but not present in this dataset; contributing zero "
                    "matches for it.",
                    stacklevel=2,
                )
                continue
            flag = self._data[period]
            mask = mask | flag.fillna(False).astype(bool)

        return self._data.loc[mask].copy()