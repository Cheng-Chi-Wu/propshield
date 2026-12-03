"""PropShield AI — spatial lookup engine (owner: Muse).

Implements the blueprint's `spatial_lookup(lat, lng)`: one property point in,
the eight `SpatialMetrics` fields that Claude's `risk_engine.py` consumes out.

Design rules (blueprint section 2/3):
  * White-box only — every number below is a documented, deterministic
    function of the federal/state layers prepared by `spatial_layers.py`.
  * Never fabricate coverage: if a required layer does not cover the point,
    raise `LayerCoverageError` instead of returning a made-up value. The two
    contract-optional fields (`nearest_neighbor_ft`, `structure_density_100ft`,
    `bfe_elevation_margin_ft`) return None when their layer is absent.
  * Speed: all vector layers are held in memory behind Shapely STRtrees, so a
    warm lookup is a handful of tree queries (target < 50 ms; the DEM window
    read is the only raster I/O and is bounded to a 200 m window).

Metric definitions:
  fema_flood_zone            NFHL polygon containing the point (normalized label).
  bfe_elevation_margin_ft    nearest BFE line within 500 ft minus DEM site
                             elevation; positive = site above base flood level.
  pluvial_ponding_index      0-100 DEM proxy over a 200 m buffer: how low the
                             site sits inside its buffer (percentile of site
                             elevation, inverted) tempered by buffer flatness
                             (flat + low = ponds). TWI-lite; see _ponding_index.
  wildfire_hazard_class      CAL FIRE FHSZ polygon (CA) else USFS WHP raster
                             class; "Outside FHSZ" when the point lies inside
                             the queried FHSZ area but in no Moderate+ zone.
                             Outside the queried area -> LayerCoverageError.
  nearest_neighbor_ft        edge-to-edge distance to the closest *other*
                             building footprint; None only if the search
                             completed and found no neighbor within 1 km.
                             No buildings layer, or a point outside its
                             queried area -> LayerCoverageError.
  structure_density_100ft    count of other footprints intersecting a 100 ft
                             buffer around the target footprint (or point).
  historical_hail_wind_density  0-100 saturating index of qualifying NOAA storm
                             events (hail >= 1.5 in, thunderstorm wind >= 58 mph)
                             within 10 km: events-per-decade * 4, capped at 100
                             (25 events/decade saturates; MVP calibration).
  fema_nri_percentile        FEMA NRI expected-annual-loss percentile of the
                             Census tract containing the point.
"""

from __future__ import annotations

import json
import math
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import geopandas as gpd
import numpy as np
from pyproj import CRS as ProjCRS
from shapely.geometry import Point, box
from shapely.strtree import STRtree

from .spatial_layers import DEFAULT_DATA_DIR

FT_PER_M = 3.28084
PONDING_BUFFER_M = 200.0
NEIGHBOR_SEARCH_M = 1000.0
DENSITY_BUFFER_FT = 100.0
BFE_SEARCH_FT = 500.0
STORM_RADIUS_M = 10_000.0
STORM_SATURATION_PER_DECADE = 25.0  # events/decade within 10 km -> index 100

def _search_box(pt: Point, radius_m: float):
    """Lat/lng envelope containing every point within `radius_m` of `pt`.

    A degree of longitude shrinks with cos(latitude) (about 92 km at Los
    Angeles), so a square buffer sized in latitude degrees misses candidates
    to the east and west. Uses the shortest meridian degree (110,574 m) and a
    1 % margin so the pre-filter never drops a point the exact metric
    distance would keep.
    """
    r = radius_m * 1.01
    dlat = r / 110_574.0
    dlng = r / (111_320.0 * max(math.cos(math.radians(pt.y)), 0.01))
    return box(pt.x - dlng, pt.y - dlat, pt.x + dlng, pt.y + dlat)


WHP_CLASS_LABELS = {1: "Very Low", 2: "Low", 3: "Moderate", 4: "High", 5: "Very High"}


class LayerCoverageError(LookupError):
    """A required layer is missing or does not cover the requested point."""


@dataclass
class SpatialLookupResult:
    """Exactly the fields of risk_engine.SpatialMetrics, plus provenance."""

    fema_flood_zone: str
    pluvial_ponding_index: float
    wildfire_hazard_class: str
    nearest_neighbor_ft: Optional[float]
    historical_hail_wind_density: float
    fema_nri_percentile: float
    bfe_elevation_margin_ft: Optional[float] = None
    structure_density_100ft: Optional[float] = None
    provenance: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        """Only the contract fields — safe to splat into risk_engine.SpatialMetrics."""
        return {
            "fema_flood_zone": self.fema_flood_zone,
            "pluvial_ponding_index": self.pluvial_ponding_index,
            "wildfire_hazard_class": self.wildfire_hazard_class,
            "nearest_neighbor_ft": self.nearest_neighbor_ft,
            "historical_hail_wind_density": self.historical_hail_wind_density,
            "fema_nri_percentile": self.fema_nri_percentile,
            "bfe_elevation_margin_ft": self.bfe_elevation_margin_ft,
            "structure_density_100ft": self.structure_density_100ft,
        }


def _digest_files(paths) -> str:
    """sha256 over file names and contents (prepared layers are a few hundred MB: ~1 s once)."""
    import hashlib
    h = hashlib.sha256()
    for path in paths:
        h.update(path.name.encode() + b"\0")
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
    return h.hexdigest()[:16]


def _utm_crs(lng: float) -> ProjCRS:
    zone = int((lng + 180) // 6) + 1
    return ProjCRS.from_epsg(32600 + zone)


class SpatialIndex:
    """In-memory STRtree index over the prepared layers of one data dir.

    Build once per process (GPT's FastAPI app should hold one instance);
    lookups are then pure tree queries.
    """

    def __init__(
        self,
        frames: dict[str, Optional[gpd.GeoDataFrame]],
        dem_paths: list[Path] | None = None,
        whp_path: Optional[Path] = None,
        extents: Optional[dict] = None,
        storm_years: Optional[int] = None,
        fetched_at: Optional[dict] = None,
    ):
        self._frames = frames
        # layer -> (minx, miny, maxx, maxy) actually queried at prep time.
        self._extents = {k: tuple(v) for k, v in (extents or {}).items() if v}
        self._trees: dict[str, STRtree] = {}
        for name, gdf in frames.items():
            if gdf is not None and len(gdf):
                self._trees[name] = STRtree(list(gdf.geometry))
        self._dem_paths = dem_paths or []
        self._whp_path = whp_path
        # Number of NOAA years downloaded (incl. years with no qualifying event).
        self._storm_years = storm_years
        # layer -> ISO timestamp the layer was downloaded (manifest), for map captions.
        self.fetched_at = dict(fetched_at or {})
        # True for the generated sample world (PROPSHIELD_USE_SAMPLE_DATA=1).
        self.synthetic = False
        # Content hash of the prepared files (set by from_data_dir); None for in-memory frames.
        self._files_digest: Optional[str] = None
        # Fixed at construction (not lazily) so concurrent first reads agree.
        self._memory_revision = "in-memory-" + uuid.uuid4().hex
        # Reference road centrelines for report maps (reference_roads.RoadLayer); never used for scoring
        # and not part of `revision`. Set by from_data_dir when a published road revision is present.
        self.roads = None

    # -- constructors -------------------------------------------------------

    @classmethod
    def from_data_dir(cls, data_dir: Path | str = DEFAULT_DATA_DIR) -> "SpatialIndex":
        pdir = Path(data_dir) / "processed"
        frames: dict[str, Optional[gpd.GeoDataFrame]] = {}
        for name in (
            "fema_flood",
            "fema_bfe",
            "wildfire_fhsz",
            "buildings",
            "census_tracts",
            "storm_events",
        ):
            f = pdir / f"{name}.parquet"
            frames[name] = gpd.read_parquet(f) if f.exists() else None
        dem_paths = sorted(pdir.glob("dem_*.tif"))
        whp = pdir / "whp.tif"
        mpath = pdir / "manifest.json"
        manifest = json.loads(mpath.read_text()) if mpath.exists() else {}
        extents = {k: v.get("query_bbox") for k, v in manifest.items() if isinstance(v, dict)}
        storm_years = (manifest.get("storm_events") or {}).get("observation_years")
        fetched = {k: v.get("fetched_at") for k, v in manifest.items()
                   if isinstance(v, dict) and v.get("fetched_at")}
        index = cls(frames, dem_paths=dem_paths, whp_path=whp if whp.exists() else None,
                    extents=extents,
                    storm_years=len(storm_years) if storm_years else None,
                    fetched_at=fetched)
        index._files_digest = _digest_files(sorted(p for p in pdir.iterdir() if p.is_file()))
        from .reference_roads import RoadLayer
        index.roads = RoadLayer.from_data_dir(data_dir)  # None if absent or not intact; never raises
        return index

    @classmethod
    def from_frames(
        cls,
        frames: dict[str, Optional[gpd.GeoDataFrame]],
        dem_paths: list[Path] | None = None,
        whp_path: Optional[Path] = None,
    ) -> "SpatialIndex":
        return cls(frames, dem_paths=dem_paths, whp_path=whp_path)

    # -- generic point-in-polygon -------------------------------------------

    def _containing(self, layer: str, pt: Point):
        gdf = self._frames.get(layer)
        tree = self._trees.get(layer)
        if gdf is None or tree is None:
            return None
        for idx in tree.query(pt, predicate="contains"):
            return gdf.iloc[int(idx)]
        # Point on a boundary counts as inside for hazard purposes.
        for idx in tree.query(pt, predicate="intersects"):
            return gdf.iloc[int(idx)]
        return None

    def _require_in_extent(self, layer: str, pt: Point) -> None:
        """Absence of a feature means nothing outside the area that was queried."""
        ext = self._extents.get(layer)
        if ext and not (ext[0] <= pt.x <= ext[2] and ext[1] <= pt.y <= ext[3]):
            raise LayerCoverageError(
                f"{layer} layer was only prepared for bbox {list(ext)}; this point is "
                f"outside it — rerun `spatial_layers prep {layer}` with a wider --clip-bbox."
            )

    def _project(self, gdf: gpd.GeoDataFrame, crs) -> gpd.GeoDataFrame:
        return gdf.to_crs(crs) if str(gdf.crs) != str(crs) else gdf

    # -- individual metrics ---------------------------------------------------

    def flood_zone(self, pt: Point) -> str:
        row = self._containing("fema_flood", pt)
        if row is None:
            raise LayerCoverageError(
                "fema_flood layer does not cover this point — run "
                "`spatial_layers prep fema_flood` for its state first."
            )
        return str(row["zone"])

    def wildfire_class(self, pt: Point) -> str:
        row = self._containing("wildfire_fhsz", pt)
        if row is not None:
            return str(row["hazard_class"])
        label = self._whp_class_at(pt)
        if label is not None:
            return label
        if self._frames.get("wildfire_fhsz") is None and self._whp_path is None:
            raise LayerCoverageError(
                "No wildfire layer loaded (need CAL FIRE FHSZ and/or USFS WHP)."
            )
        self._require_in_extent("wildfire_fhsz", pt)
        return "Outside FHSZ"

    def _whp_class_at(self, pt: Point) -> Optional[str]:
        if self._whp_path is None:
            return None
        import rasterio

        with rasterio.open(self._whp_path) as src:
            vals = list(src.sample([(pt.x, pt.y)]))
        v = float(vals[0][0])
        if v in WHP_CLASS_LABELS:
            return WHP_CLASS_LABELS[int(v)]
        return "Non-burnable"

    def nri_percentile(self, pt: Point) -> float:
        row = self._containing("census_tracts", pt)
        if row is None or row.get("nri_eal_percentile") is None:
            raise LayerCoverageError(
                "census_tracts/NRI layer does not cover this point — run "
                "`spatial_layers prep census_tracts` for its state first."
            )
        return float(row["nri_eal_percentile"])

    def storm_density(self, pt: Point) -> float:
        gdf = self._frames.get("storm_events")
        tree = self._trees.get("storm_events")
        if gdf is None or tree is None:
            raise LayerCoverageError("storm_events layer not loaded.")
        crs = _utm_crs(pt.x)
        pt_m = gpd.GeoSeries([pt], crs=4326).to_crs(crs).iloc[0]
        # Cheap pre-filter in degrees, then exact metric distance.
        cand = tree.query(_search_box(pt, STORM_RADIUS_M))
        if len(cand) == 0:
            return 0.0
        sub = self._project(gdf.iloc[[int(i) for i in cand]], crs)
        count = int((sub.geometry.distance(pt_m) <= STORM_RADIUS_M).sum())
        if self._storm_years:
            years = self._storm_years
        else:  # older manifests: infer the span from the events themselves
            years = max(1, int(gdf["year"].max()) - int(gdf["year"].min()) + 1)
        per_decade = count / years * 10.0
        return min(100.0, per_decade / STORM_SATURATION_PER_DECADE * 100.0)

    def building_metrics(self, pt: Point) -> tuple[Optional[float], Optional[float]]:
        """(nearest_neighbor_ft, structure_density_100ft); (None, None) w/o layer."""
        gdf = self._frames.get("buildings")
        tree = self._trees.get("buildings")
        if gdf is None:
            # None would mean "searched, no neighbor" and understate spread risk.
            raise LayerCoverageError(
                "buildings layer not loaded — run `spatial_layers prep buildings` first."
            )
        self._require_in_extent("buildings", pt)
        if tree is None:  # layer loaded but empty inside its queried area
            return None, 0.0
        sel = self.footprint_selection(pt)
        if sel is None:
            return None, None
        if sel["neighbor"] is None:
            return None, 0.0
        buf = sel["target"].buffer(DENSITY_BUFFER_FT / FT_PER_M)
        density = float(sel["others"].geometry.intersects(buf).sum())
        return sel["neighbor_m"] * FT_PER_M, density

    def footprint_selection(self, pt: Point) -> Optional[dict]:
        """Target footprint and its nearest neighbour, as scored (also drawn on the map).

        Candidates are footprints within NEIGHBOR_SEARCH_M of the point, in local
        UTM metres. Target = footprint containing (or nearest to) the point.
        Returns None when no footprint is within the search box; "neighbor" is
        None when the target is the only candidate.
        """
        gdf, tree = self._frames.get("buildings"), self._trees.get("buildings")
        if gdf is None or tree is None:
            return None
        crs = _utm_crs(pt.x)
        pt_m = gpd.GeoSeries([pt], crs=4326).to_crs(crs).iloc[0]
        cand_idx = [int(i) for i in tree.query(_search_box(pt, NEIGHBOR_SEARCH_M))]
        if not cand_idx:
            return None
        sub = self._project(gdf.iloc[cand_idx], crs)
        target_pos = int(sub.geometry.distance(pt_m).argmin())
        target = sub.geometry.iloc[target_pos]
        others = sub.drop(sub.index[target_pos])
        out = {"crs": crs, "point": pt_m, "target": target, "others": others,
               "neighbor": None, "neighbor_m": None}
        if not others.empty:
            od = others.geometry.distance(target)
            out["neighbor"] = others.geometry.iloc[int(od.argmin())]
            out["neighbor_m"] = float(od.min())
        return out

    # -- map exhibit ------------------------------------------------------------

    @property
    def revision(self) -> str:
        """Identity of the prepared layers: changes whenever any layer is re-downloaded.

        Content hash of every prepared file (layers, DEM tiles, manifest), so any
        replaced or edited file changes it. Stored (signed) in each assessment's
        provenance, so an export can tell whether the layers it would draw are
        the ones that were scored.
        """
        if self.synthetic:
            return "synthetic-sample"
        if self._files_digest is None:
            # In-memory frames have no file identity: unique to this index instance,
            # so no other dataset can ever match it.
            return self._memory_revision
        return self._files_digest

    def prepared_extent(self, layer: str) -> Optional[tuple]:
        """(minx, miny, maxx, maxy) in lng/lat the layer was prepared for, if recorded."""
        return self._extents.get(layer)

    def covers(self, lat: float, lng: float, layer: str) -> bool:
        """Layer loaded and the point inside the area it was prepared for."""
        if self._frames.get(layer) is None:
            return False
        ext = self._extents.get(layer)
        return not ext or (ext[0] <= lng <= ext[2] and ext[1] <= lat <= ext[3])

    def map_layers(self, lat: float, lng: float, radius_m: float,
                   layers: tuple[str, ...] = ("fema_flood", "wildfire_fhsz", "buildings", "fema_bfe")) -> dict:
        """Features within `radius_m` of the point, projected to local UTM metres.

        Returns {"crs", "point" (UTM Point), "covered" {layer: bool}, layer: GeoDataFrame | None}.
        `covered` is False when the layer is not loaded or the point lies outside
        the area the layer was prepared for, so a map can say so instead of
        showing a blank area as "no hazard".
        """
        pt = Point(lng, lat)
        crs = _utm_crs(lng)
        out: dict = {"crs": crs, "point": gpd.GeoSeries([pt], crs=4326).to_crs(crs).iloc[0], "covered": {}}
        for name in layers:
            gdf, tree = self._frames.get(name), self._trees.get(name)
            out["covered"][name] = self.covers(lat, lng, name)
            if gdf is None or tree is None:
                out[name] = None
                continue
            idx = [int(i) for i in tree.query(_search_box(pt, radius_m))]
            out[name] = self._project(gdf.iloc[idx], crs) if idx else gdf.iloc[0:0].to_crs(crs)
        return out

    # -- DEM-based metrics ----------------------------------------------------

    def _dem_sample(self, pt: Point):
        """Return (site_elev_m, buffer_elev_array_m) from the covering DEM tile."""
        import rasterio
        from rasterio.windows import from_bounds

        for path in self._dem_paths:
            with rasterio.open(path) as src:
                b = src.bounds
                if not (b.left <= pt.x <= b.right and b.bottom <= pt.y <= b.top):
                    continue
                site = float(list(src.sample([(pt.x, pt.y)]))[0][0])
                if src.nodata is not None and site == src.nodata:
                    site = float("nan")
                # 200 m buffer in the raster's own CRS (DEM tiles are 4326).
                dlat = PONDING_BUFFER_M / 111_320.0
                dlng = PONDING_BUFFER_M / (111_320.0 * math.cos(math.radians(pt.y)))
                win = from_bounds(
                    pt.x - dlng, pt.y - dlat, pt.x + dlng, pt.y + dlat, src.transform
                )
                arr = src.read(1, window=win).astype(float)
                if src.nodata is not None:
                    arr[arr == src.nodata] = np.nan
                return site, arr
        return None, None

    def ponding_index(self, pt: Point) -> float:
        site, arr = self._dem_sample(pt)
        if arr is None:
            raise LayerCoverageError(
                "No DEM tile covers this point — run `spatial_layers prep dem "
                "--bbox ...` for the area first."
            )
        return _ponding_index(site, arr)

    def bfe_margin(self, pt: Point) -> Optional[float]:
        gdf = self._frames.get("fema_bfe")
        tree = self._trees.get("fema_bfe")
        if gdf is None or tree is None:
            return None
        site, _ = self._dem_sample(pt)
        if site is None or math.isnan(site):
            return None
        crs = _utm_crs(pt.x)
        pt_m = gpd.GeoSeries([pt], crs=4326).to_crs(crs).iloc[0]
        cand = [int(i) for i in tree.query(_search_box(pt, BFE_SEARCH_FT / FT_PER_M))]
        if not cand:
            return None
        sub = self._project(gdf.iloc[cand], crs)
        dists = sub.geometry.distance(pt_m)
        near = sub.iloc[int(dists.argmin())]
        if float(dists.min()) > BFE_SEARCH_FT / FT_PER_M:
            return None
        datum = str(near.get("v_datum", "NAVD88") or "").upper().replace(" ", "")
        if datum not in ("NAVD88", ""):
            # DEM elevations are NAVD88; a NGVD29/local-datum BFE would give a
            # margin off by up to several feet, so report no margin instead.
            return None
        # Positive = site above base flood level (see module docstring).
        return site * FT_PER_M - float(near["bfe_ft"])

    # -- the lookup -----------------------------------------------------------

    def lookup(self, lat: float, lng: float) -> SpatialLookupResult:
        pt = Point(lng, lat)
        nn_ft, density = self.building_metrics(pt)
        return SpatialLookupResult(
            fema_flood_zone=self.flood_zone(pt),
            pluvial_ponding_index=self.ponding_index(pt),
            wildfire_hazard_class=self.wildfire_class(pt),
            nearest_neighbor_ft=nn_ft,
            historical_hail_wind_density=self.storm_density(pt),
            fema_nri_percentile=self.nri_percentile(pt),
            bfe_elevation_margin_ft=self.bfe_margin(pt),
            structure_density_100ft=density,
            provenance={
                "layers": sorted(k for k, v in self._frames.items() if v is not None),
                "dem_tiles": [p.name for p in self._dem_paths],
                "whp": self._whp_path.name if self._whp_path else None,
            },
        )


def _ponding_index(site_elev_m: float, buffer_elev_m: np.ndarray) -> float:
    """TWI-lite ponding proxy, 0-100. See module docstring.

    low_score: 100 when the site is the lowest cell of its buffer, 0 when the
    highest. flatness: 1 on a dead-flat buffer, -> 0 as relief grows past 10 m
    (steep terrain sheds water instead of ponding). NaN site (nodata) falls
    back to the buffer minimum's perspective via nanpercentile rank of the
    buffer median — callers should treat coastal nodata with care.
    """
    cells = buffer_elev_m[~np.isnan(buffer_elev_m)]
    if cells.size == 0:
        raise LayerCoverageError("DEM window is entirely nodata at this point.")
    site = float(np.nanmedian(cells)) if math.isnan(site_elev_m) else site_elev_m
    rank = float((cells < site).mean())  # fraction of buffer below the site
    low_score = (1.0 - rank) * 100.0
    relief = float(cells.max() - cells.min())
    flatness = max(0.0, 1.0 - relief / 10.0)
    return round(max(0.0, min(100.0, low_score * (0.5 + 0.5 * flatness))), 1)


# -- module-level convenience (blueprint signature) ---------------------------

_default_index: Optional[SpatialIndex] = None


def get_default_index() -> SpatialIndex:
    global _default_index
    if _default_index is None:
        _default_index = SpatialIndex.from_data_dir()
    return _default_index


def spatial_lookup(
    lat: float, lng: float, index: Optional[SpatialIndex] = None
) -> SpatialLookupResult:
    """Blueprint entry point: spatial_lookup(lat, lng) -> SpatialLookupResult.

    Feed the result into Claude's engine with
    ``risk_engine.SpatialMetrics(**result.as_dict())``.
    """
    return (index or get_default_index()).lookup(lat, lng)
