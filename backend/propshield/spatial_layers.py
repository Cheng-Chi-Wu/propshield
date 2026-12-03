"""PropShield AI — spatial layer registry & preparation pipeline (owner: Muse).

Blueprint section 2 (Data Sourcing) as code. Every layer comes from a free,
authoritative US federal/state source. This module knows where each layer
lives, how to download it, and how to normalize it into the exact attribute
schema that `propshield.spatial` consumes.

Outputs (under ``<data_dir>/processed/``):
    fema_flood.parquet        polygons: zone (normalized label), zone_raw, subtype
    fema_bfe.parquet          lines:    bfe_ft
    wildfire_fhsz.parquet     polygons: hazard_class ("Very High" | "High" | ...)
    buildings.parquet         polygons: (geometry only; optional height)
    census_tracts.parquet     polygons: geoid, nri_eal_percentile
    storm_events.parquet      points:   event_type, magnitude, year
    dem_*.tif                 USGS 3DEP 1 arc-second tiles (raster, kept as TIFF)
    whp.tif                   USFS Wildfire Hazard Potential class raster
    manifest.json             source URL, fetched_at, rows, bbox per layer

Usage:
    python -m propshield.spatial_layers list
    python -m propshield.spatial_layers download all
    python -m propshield.spatial_layers prep all [--clip-bbox minx,miny,maxx,maxy]
    python -m propshield.spatial_layers dem-tiles --bbox minx,miny,maxx,maxy

Layers whose publishers do not expose a stable direct URL (CAL FIRE FHSZ,
USFS WHP) support a manual drop: put the downloaded file in
``<data_dir>/raw/<layer>/`` and `prep` will pick it up. An ArcGIS service URL
can also be supplied per run with ``--service-url``.
"""

from __future__ import annotations

import argparse
import io
import json
import math
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Optional

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------

DEFAULT_DATA_DIR = Path(
    os.environ.get(
        "PROPSHIELD_DATA_DIR",
        Path(__file__).resolve().parent.parent / "data",
    )
)

STATES = {"CA": "06", "TX": "48", "FL": "12"}  # state abbr -> Census FIPS


def raw_dir(data_dir: Path, layer: str) -> Path:
    p = data_dir / "raw" / layer
    p.mkdir(parents=True, exist_ok=True)
    return p


def processed_dir(data_dir: Path) -> Path:
    p = data_dir / "processed"
    p.mkdir(parents=True, exist_ok=True)
    return p


# ---------------------------------------------------------------------------
# Download helpers
# ---------------------------------------------------------------------------


def _fetch(url: str, dest: Path, timeout: int = 600) -> Path:
    if dest.exists() and dest.stat().st_size > 0:
        return dest
    req = urllib.request.Request(url, headers={"User-Agent": "PropShieldAI/0.1"})
    with urllib.request.urlopen(req, timeout=timeout) as r, open(dest, "wb") as f:
        while chunk := r.read(1 << 20):
            f.write(chunk)
    return dest


def _fetch_json(url: str, timeout: int = 120) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": "PropShieldAI/0.1"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def _unzip(path: Path, into: Path) -> list[Path]:
    with zipfile.ZipFile(path) as z:
        z.extractall(into)
    return [into / n for n in zipfile.ZipFile(path).namelist()]


def arcgis_layer_by_name(service_url: str, name_match: str) -> tuple[int, dict]:
    """Resolve an ArcGIS layer id by (case-insensitive) name substring.

    Publisher layer ids change between service revisions, so never hardcode
    them; resolve by name every run.
    """
    meta = _fetch_json(service_url.rstrip("/") + "?f=json")
    for layer in meta.get("layers", []):
        if name_match.lower() in layer["name"].lower():
            return layer["id"], layer
    raise RuntimeError(f"No layer matching {name_match!r} at {service_url}")


def arcgis_query_geojson(
    service_url: str, layer_id: int, where: str = "1=1", bbox=None
) -> list[dict]:
    """Page through an ArcGIS query endpoint and return GeoJSON features."""
    return arcgis_query_layer(f"{service_url.rstrip('/')}/{layer_id}", where=where, bbox=bbox)


def arcgis_query_layer(
    layer_url: str,
    where: str = "1=1",
    bbox=None,
    page_size: int | None = None,
    max_offset_deg: float | None = None,
) -> list[dict]:
    """Query one ArcGIS layer URL (…/MapServer/<id> or …/FeatureServer/<id>).

    ``bbox`` (minx, miny, maxx, maxy in EPSG:4326) is sent as a server-side
    envelope filter, so only features intersecting the area are transferred
    (NFHL is national: an unfiltered query would page through millions of
    polygons). Paging is ordered by the layer's own object-id field, whose
    name differs between publishers (OBJECTID, OBJECTID_1, FID …).
    """
    layer_url = layer_url.rstrip("/")
    meta = _fetch_json(f"{layer_url}?f=json")
    oid = meta.get("objectIdField") or next(
        (f["name"] for f in meta.get("fields", []) if f.get("type") == "esriFieldTypeOID"), None
    )
    page_size = page_size or min(int(meta.get("maxRecordCount") or 1000), 2000)
    base = f"{layer_url}/query"
    features: list[dict] = []
    offset = 0
    while True:
        q = {
            "where": where,
            "outFields": "*",
            "returnGeometry": "true",
            "outSR": 4326,
            "f": "geojson",
            "resultOffset": offset,
            "resultRecordCount": page_size,
        }
        if oid:
            q["orderByFields"] = oid
        if max_offset_deg:
            # Server-side generalization (Douglas-Peucker tolerance in degrees).
            q["maxAllowableOffset"] = max_offset_deg
        if bbox:
            q.update(
                geometry=",".join(str(v) for v in bbox),
                geometryType="esriGeometryEnvelope",
                inSR=4326,
                spatialRel="esriSpatialRelIntersects",
            )
        params = urllib.parse.urlencode(q)
        try:
            page = _fetch_json(f"{base}?{params}")
        except urllib.error.HTTPError as exc:
            # Heavy polygon pages (e.g. NFHL over a whole county) can make the
            # server fail; retry the same offset with smaller pages.
            if exc.code >= 500 and page_size > 25:
                page_size //= 2
                print(f"[arcgis] HTTP {exc.code}; retrying with page size {page_size}")
                continue
            raise
        if "error" in page:
            raise RuntimeError(f"ArcGIS query failed at {layer_url}: {page['error']}")
        batch = page.get("features", [])
        features.extend(batch)
        more = page.get("exceededTransferLimit") or page.get("properties", {}).get(
            "exceededTransferLimit"
        )
        if not more:
            return features
        if not batch:
            # The server says more records exist but sent none: stopping here
            # would save a partial layer that looks complete for its bbox.
            raise RuntimeError(
                f"ArcGIS query at {layer_url} reported more records after "
                f"{len(features)} but returned an empty page; layer would be incomplete."
            )
        offset += len(batch)


# ---------------------------------------------------------------------------
# Layer registry
# ---------------------------------------------------------------------------


@dataclass
class Layer:
    name: str
    title: str
    landing_url: str  # authoritative publisher page (provenance)
    kind: str  # "vector" | "raster"
    prep: Callable[..., None] = field(repr=False)


LAYERS: dict[str, Layer] = {}


def layer(fn: Callable) -> Callable:
    LAYERS[fn.__name__.removeprefix("prep_")] = Layer(
        name=fn.__name__.removeprefix("prep_"),
        title=fn.__doc__.strip().splitlines()[0] if fn.__doc__ else fn.__name__,
        landing_url=getattr(fn, "landing_url", ""),
        kind=getattr(fn, "kind", "vector"),
        prep=fn,
    )
    return fn


def _save_vector(gdf, data_dir: Path, name: str, source_url: str, query_bbox=None) -> None:
    import geopandas as gpd  # local import: registry listing works without GIS deps

    out = processed_dir(data_dir) / f"{name}.parquet"
    gdf = gdf.to_crs(4326)
    gdf.to_parquet(out)
    _update_manifest(
        data_dir,
        name,
        source_url=source_url,
        rows=len(gdf),
        bbox=[float(x) for x in gdf.total_bounds] if len(gdf) else None,
        # The area actually queried. Polygons may extend past it, but absence of
        # a feature is only meaningful inside it (spatial.py enforces this).
        query_bbox=[float(x) for x in query_bbox] if query_bbox else None,
        file=out.name,
    )
    print(f"[prep] {name}: {len(gdf)} rows -> {out}")


def _annotate_manifest(data_dir: Path, layer_name: str, **extra) -> None:
    """Add fields to an existing manifest entry without resetting it."""
    mpath = processed_dir(data_dir) / "manifest.json"
    manifest = json.loads(mpath.read_text())
    manifest[layer_name].update(extra)
    mpath.write_text(json.dumps(manifest, indent=2))


def _update_manifest(data_dir: Path, layer_name: str, **entry) -> None:
    mpath = processed_dir(data_dir) / "manifest.json"
    manifest = json.loads(mpath.read_text()) if mpath.exists() else {}
    manifest[layer_name] = {
        **entry,
        "fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    mpath.write_text(json.dumps(manifest, indent=2))


# ---------------------------------------------------------------------------
# FEMA NFHL — flood zones + base flood elevations (ArcGIS REST, name-resolved)
# ---------------------------------------------------------------------------

NFHL_SERVICE = "https://hazards.fema.gov/arcgis/rest/services/public/NFHL/MapServer"
NFHL_GENERALIZE_DEG = 0.00003  # ~3 m


def normalize_fema_zone(fld_zone: str, zone_subty: Optional[str]) -> str:
    """Map NFHL (FLD_ZONE, ZONE_SUBTY) to the label risk_engine.parse_flood_zone eats.

    Output vocabulary: "AE" | "VE" | "AO" | "AH" | "A" | "D" |
    "X (Shaded)" | "X (Unshaded)" (raw values are kept in zone_raw).
    """
    z = (fld_zone or "").strip().upper()
    sub = (zone_subty or "").strip().upper()
    if "0.2 PCT" in sub or "0.2 PERCENT" in sub:
        return "X (Shaded)"
    if z == "X" or "MINIMAL FLOOD HAZARD" in sub or "REDUCED FLOOD RISK" in sub:
        return "X (Unshaded)"
    return z or "D"


@layer
def prep_fema_flood(data_dir: Path, clip_bbox=None, **_) -> None:
    """FEMA NFHL flood hazard zones (S_FLD_HAZ_AR)."""
    import geopandas as gpd
    from shapely.geometry import shape

    lid, _ = arcgis_layer_by_name(NFHL_SERVICE, "Flood Hazard Zones")
    # NFHL polygons are large and detailed: small pages keep the server happy.
    # Some county-scale NFHL polygons are too detailed for the server to return
    # at full resolution (HTTP 500 even one page of 25). Ask for geometry
    # generalized to ~3 m (0.00003 deg); recorded in the manifest.
    feats = arcgis_query_layer(
        f"{NFHL_SERVICE}/{lid}", bbox=clip_bbox, page_size=200, max_offset_deg=NFHL_GENERALIZE_DEG
    )
    rows = [
        {
            "zone": normalize_fema_zone(
                f["properties"].get("FLD_ZONE", ""), f["properties"].get("ZONE_SUBTY")
            ),
            "zone_raw": f["properties"].get("FLD_ZONE", ""),
            "subtype": f["properties"].get("ZONE_SUBTY"),
            "geometry": shape(f["geometry"]),
        }
        for f in feats
        if f.get("geometry")
    ]
    gdf = gpd.GeoDataFrame(rows, crs=4326)
    if clip_bbox:
        gdf = gdf.cx[clip_bbox[0] : clip_bbox[2], clip_bbox[1] : clip_bbox[3]]
    _save_vector(gdf, data_dir, "fema_flood", NFHL_SERVICE, query_bbox=clip_bbox)
    _annotate_manifest(data_dir, "fema_flood", geometry_generalized_m=3)


prep_fema_flood.landing_url = "https://www.fema.gov/flood-maps/national-flood-hazard-layer"


@layer
def prep_fema_bfe(data_dir: Path, clip_bbox=None, **_) -> None:
    """FEMA NFHL base flood elevation lines (S_BFE)."""
    import geopandas as gpd
    from shapely.geometry import shape

    lid, _ = arcgis_layer_by_name(NFHL_SERVICE, "Base Flood Elevations")
    feats = arcgis_query_geojson(NFHL_SERVICE, lid, bbox=clip_bbox)
    rows = []
    for f in feats:
        props = f["properties"]
        if not f.get("geometry") or props.get("ELEV") is None:
            continue
        unit = str(props.get("LEN_UNIT") or "").strip().lower()
        if unit in ("", "feet", "foot", "ft"):
            bfe_ft = float(props["ELEV"])
        elif unit in ("meters", "meter", "m"):
            bfe_ft = float(props["ELEV"]) * 3.28084
        else:
            continue  # unknown unit: never guess an elevation
        rows.append(
            {
                "bfe_ft": bfe_ft,
                # USGS 3DEP (the site elevation) is NAVD88; spatial.py only
                # compares lines on the same datum.
                "v_datum": str(props.get("V_DATUM") or "").strip(),
                "geometry": shape(f["geometry"]),
            }
        )
    if not rows:
        # Many areas (zone X, or AE without detailed study) have no BFE lines.
        # Leave the layer absent: bfe_elevation_margin_ft is Optional (None).
        print("[prep] fema_bfe: no BFE lines in this area; layer skipped (margin will be None)")
        return
    gdf = gpd.GeoDataFrame(rows, crs=4326)
    if clip_bbox:
        gdf = gdf.cx[clip_bbox[0] : clip_bbox[2], clip_bbox[1] : clip_bbox[3]]
    _save_vector(gdf, data_dir, "fema_bfe", NFHL_SERVICE, query_bbox=clip_bbox)


prep_fema_bfe.landing_url = prep_fema_flood.landing_url


# ---------------------------------------------------------------------------
# CAL FIRE FHSZ (CA) — manual drop or user-supplied ArcGIS service
# ---------------------------------------------------------------------------


@layer
def prep_wildfire_fhsz(data_dir: Path, clip_bbox=None, service_url: str = "", **_) -> None:
    """CAL FIRE Fire Hazard Severity Zones (SRA + LRA)."""
    import geopandas as gpd
    from shapely.geometry import shape

    feats: list[dict] = []
    if service_url:
        # Comma-separated full layer URLs (…/MapServer/19,…/MapServer/18) or a
        # service root whose first "Hazard" layer is used.
        for url in (u.strip() for u in service_url.split(",") if u.strip()):
            if re.search(r"/\d+$", url):
                feats += arcgis_query_layer(url, bbox=clip_bbox)
            else:
                lid, _ = arcgis_layer_by_name(url, "Hazard")
                feats += arcgis_query_geojson(url, lid, bbox=clip_bbox)
        rows = [
            {
                "hazard_class": _normalize_fire_class(
                    f["properties"].get("HAZ_CLASS") or f["properties"].get("FHSZ") or ""
                ),
                "geometry": shape(f["geometry"]),
            }
            for f in feats
            if f.get("geometry")
        ]
        gdf = gpd.GeoDataFrame(rows, crs=4326)
    else:
        raw = _first_file(raw_dir(data_dir, "wildfire_fhsz"), (".geojson", ".json", ".shp", ".gpkg", ".zip"))
        if raw is None:
            raise RuntimeError(
                "CAL FIRE FHSZ: no stable direct URL. Download the statewide FHSZ "
                "geodatabase from the landing page into "
                f"{raw_dir(data_dir, 'wildfire_fhsz')}/ or pass --service-url."
            )
        gdf = _read_any_vector(raw)
        col = _first_col(gdf, ["HAZ_CLASS", "FHSZ", "HAZARD", "CLASS"])
        gdf = gdf.rename(columns={col: "hazard_class"})[["hazard_class", "geometry"]]
        gdf["hazard_class"] = gdf["hazard_class"].map(_normalize_fire_class)
    if clip_bbox:
        gdf = gdf.cx[clip_bbox[0] : clip_bbox[2], clip_bbox[1] : clip_bbox[3]]
    _save_vector(gdf, data_dir, "wildfire_fhsz", service_url or prep_wildfire_fhsz.landing_url,
                 query_bbox=clip_bbox)


prep_wildfire_fhsz.landing_url = (
    "https://www.fire.ca.gov/what-we-do/fire-resource-assessment-program/fire-hazard-severity-zones"
)


def _normalize_fire_class(v: str) -> str:
    raw = str(v).strip()
    c = raw.replace("-", " ").title()
    # CAL FIRE LRA maps code urban areas as "NonWildland" (HAZ_CODE -3): mapped,
    # but in no Moderate+ zone. risk_engine scores that like Low, not zero.
    if c.replace(" ", "").lower() in ("nonwildland", "nonvhfhsz", "urbanunzoned"):
        return "Outside FHSZ"
    for ok in ("Very High", "High", "Moderate", "Low", "Very Low", "Non Burnable", "Water"):
        if c.startswith(ok):
            return "Non-burnable" if ok == "Non Burnable" else ok
    # Unknown label: keep it verbatim so risk_engine rejects it visibly instead
    # of silently scoring it as zero hazard.
    return raw or "Unknown"


# ---------------------------------------------------------------------------
# USFS Wildfire Hazard Potential (raster) — manual drop
# ---------------------------------------------------------------------------


@layer
def prep_whp(data_dir: Path, **_) -> None:
    """USFS Wildfire Hazard Potential classified raster (values 1-5)."""
    raw = _first_file(raw_dir(data_dir, "whp"), (".tif", ".tiff", ".zip"))
    if raw is None:
        raise RuntimeError(
            "USFS WHP: download the WHP GeoTIFF (RDS-2015-0047) into "
            f"{raw_dir(data_dir, 'whp')}/ — see landing page."
        )
    if raw.suffix == ".zip":
        tifs = [p for p in _unzip(raw, raw.parent) if p.suffix in (".tif", ".tiff")]
        raw = tifs[0]
    dest = processed_dir(data_dir) / "whp.tif"
    dest.write_bytes(raw.read_bytes())
    _update_manifest(data_dir, "whp", source_url=prep_whp.landing_url, file=dest.name)
    print(f"[prep] whp: -> {dest}")


prep_whp.landing_url = "https://www.fs.usda.gov/rds/archive/catalog/RDS-2015-0047-3"
prep_whp.kind = "raster"


# ---------------------------------------------------------------------------
# Microsoft US Building Footprints (per-state GeoJSON zips, stable URLs)
# ---------------------------------------------------------------------------

MS_BUILDINGS_URL = "https://minedbuildings.z5.web.core.windows.net/legacy/usbuildings-v2/{state}.geojson.zip"
_STATE_NAMES = {"CA": "California", "TX": "Texas", "FL": "Florida"}


@layer
def prep_buildings(data_dir: Path, states=("CA",), clip_bbox=None, **_) -> None:
    """Microsoft US Building Footprints v2, one or more states."""
    import geopandas as gpd

    frames = []
    for st in states:
        url = MS_BUILDINGS_URL.format(state=_STATE_NAMES[st])
        zpath = _fetch(url, raw_dir(data_dir, "buildings") / f"{_STATE_NAMES[st]}.geojson.zip")
        # Read only the clip area: the statewide file holds ~11M footprints.
        gdf = gpd.read_file(zpath, bbox=clip_bbox) if clip_bbox else gpd.read_file(zpath)
        keep = ["geometry"] + (["height"] if "height" in gdf.columns else [])
        frames.append(gdf[keep])
        print(f"[prep] buildings {st}: {len(gdf)} footprints")
    gdf = gpd.GeoDataFrame(
        __import__("pandas").concat(frames, ignore_index=True), crs=frames[0].crs
    )
    if clip_bbox:
        gdf = gdf.cx[clip_bbox[0] : clip_bbox[2], clip_bbox[1] : clip_bbox[3]]
    _save_vector(gdf, data_dir, "buildings", MS_BUILDINGS_URL, query_bbox=clip_bbox)


prep_buildings.landing_url = "https://github.com/microsoft/USBuildingFootprints"


# ---------------------------------------------------------------------------
# Census tracts + FEMA National Risk Index (EAL percentile)
# ---------------------------------------------------------------------------

NRI_TRACTS_LAYER = (
    "https://services.arcgis.com/XG15cJAlne2vxtgt/arcgis/rest/services/"
    "National_Risk_Index_Census_Tracts/FeatureServer/0"
)


@layer
def prep_census_tracts(data_dir: Path, states=("CA",), clip_bbox=None, **_) -> None:
    """Census tract polygons with FEMA NRI expected-annual-loss score (0-100).

    The former static NRI table download now redirects away, so this queries
    FEMA's NRI census-tract feature service, which carries the tract geometry
    and EAL_SCORE (national percentile) together. Needs --clip-bbox.
    """
    import geopandas as gpd
    from shapely.geometry import shape

    if not clip_bbox:
        raise RuntimeError("prep census_tracts needs --clip-bbox minx,miny,maxx,maxy")
    abbrs = set(states)
    feats = arcgis_query_layer(NRI_TRACTS_LAYER, bbox=clip_bbox)
    rows = [
        {
            "geoid": f["properties"].get("TRACTFIPS"),
            "nri_eal_percentile": f["properties"].get("EAL_SCORE"),
            "nri_version": f["properties"].get("NRI_VER"),
            "geometry": shape(f["geometry"]),
        }
        for f in feats
        if f.get("geometry") and f["properties"].get("STATEABBRV") in abbrs
    ]
    gdf = gpd.GeoDataFrame(rows, crs=4326)
    _save_vector(gdf, data_dir, "census_tracts", NRI_TRACTS_LAYER, query_bbox=clip_bbox)


prep_census_tracts.landing_url = "https://hazards.fema.gov/nri/"


# ---------------------------------------------------------------------------
# NOAA Storm Events (hail >= 1.5 in, thunderstorm wind >= 58 mph, last 20 yrs)
# ---------------------------------------------------------------------------

SEVERE_WIND_KT = 50  # = 58 mph
STORM_DIR_URL = "https://www.ncei.noaa.gov/pub/data/swdi/stormevents/csvfiles/"
_STORM_RE = re.compile(r"StormEvents_details-ftp_v1\.0_d(\d{4})_c(\d{8})\.csv\.gz")


@layer
def prep_storm_events(data_dir: Path, years: int = 20, **_) -> None:
    """NOAA Storm Events detail files, qualifying hail/wind events only."""
    import gzip

    import geopandas as gpd
    import pandas as pd
    from shapely.geometry import Point

    listing = _fetch(STORM_DIR_URL, raw_dir(data_dir, "storm_events") / "index.html").read_text(
        errors="ignore"
    )
    latest: dict[int, tuple[str, str]] = {}
    for fname, yr, cdate in (
        (m.group(0), int(m.group(1)), m.group(2)) for m in _STORM_RE.finditer(listing)
    ):
        if yr not in latest or cdate > latest[yr][1]:
            latest[yr] = (fname, cdate)
    cutoff = datetime.now(timezone.utc).year - years
    frames = []
    for yr in sorted(y for y in latest if y >= cutoff):
        fname, _ = latest[yr]
        path = _fetch(STORM_DIR_URL + fname, raw_dir(data_dir, "storm_events") / fname)
        with gzip.open(path, "rt", errors="ignore") as f:
            df = pd.read_csv(f, low_memory=False)
        df = df.dropna(subset=["BEGIN_LAT", "BEGIN_LON"])
        hail = (df["EVENT_TYPE"] == "Hail") & (df["MAGNITUDE"] >= 1.5)
        # NOAA Storm Events stores wind MAGNITUDE in knots; 50 kt = 58 mph,
        # the NWS severe-thunderstorm threshold.
        wind = (df["EVENT_TYPE"] == "Thunderstorm Wind") & (df["MAGNITUDE"] >= SEVERE_WIND_KT)
        df = df[hail | wind]
        frames.append(
            pd.DataFrame(
                {
                    "event_type": df["EVENT_TYPE"],
                    "magnitude": df["MAGNITUDE"].astype(float),
                    "year": yr,
                    "geometry": [Point(xy) for xy in zip(df["BEGIN_LON"], df["BEGIN_LAT"])],
                }
            )
        )
        print(f"[prep] storm_events {yr}: {len(df)} qualifying events")
    gdf = gpd.GeoDataFrame(pd.concat(frames, ignore_index=True), crs=4326)
    _save_vector(gdf, data_dir, "storm_events", STORM_DIR_URL)
    _annotate_manifest(
        data_dir, "storm_events",
        observation_years=sorted(y for y in latest if y >= cutoff),
        wind_threshold_kt=SEVERE_WIND_KT,
    )


prep_storm_events.landing_url = "https://www.ncdc.noaa.gov/stormevents/"


# ---------------------------------------------------------------------------
# USGS 3DEP DEM — 1 arc-second tiles, fetched per tile on demand
# ---------------------------------------------------------------------------

DEM_URL = (
    "https://prd-tnm.s3.amazonaws.com/StagedProducts/Elevation/1/TIFF/current/"
    "{tile}/USGS_1_{tile}.tif"
)


def dem_tile_name(lat: float, lng: float) -> str:
    """USGS tile id for the 1x1 degree cell containing (lat, lng), e.g. n35w119."""
    n = math.ceil(lat)
    w = math.ceil(abs(lng))
    return f"n{n:02d}w{w:03d}"


@layer
def prep_dem(data_dir: Path, bbox=None, **_) -> None:
    """USGS 3DEP 1 arc-second DEM tiles covering --bbox."""
    if not bbox:
        raise RuntimeError("prep dem needs --bbox minx,miny,maxx,maxy")
    minx, miny, maxx, maxy = bbox
    tiles = {
        dem_tile_name(lat, lng)
        for lat in (miny, maxy)
        for lng in (minx, maxx)
    }
    for tile in sorted(tiles):
        url = DEM_URL.format(tile=tile)
        dest = processed_dir(data_dir) / f"dem_{tile}.tif"
        _fetch(url, dest)
        _update_manifest(data_dir, f"dem_{tile}", source_url=url, file=dest.name)
        print(f"[prep] dem {tile}: -> {dest}")


prep_dem.landing_url = "https://www.usgs.gov/3d-elevation-program"
prep_dem.kind = "raster"


# ---------------------------------------------------------------------------
# Small shared utilities
# ---------------------------------------------------------------------------


def _first_file(folder: Path, suffixes: tuple[str, ...]) -> Optional[Path]:
    for p in sorted(folder.rglob("*")):
        if p.is_file() and p.suffix.lower() in suffixes:
            return p
    return None


def _read_any_vector(path: Path):
    import geopandas as gpd

    if path.suffix == ".zip":
        inner = _first_file(path.parent, (".shp", ".geojson", ".gpkg"))
        if inner is None:
            _unzip(path, path.parent / path.stem)
            inner = _first_file(path.parent / path.stem, (".shp", ".geojson", ".gpkg"))
        path = inner
    return gpd.read_file(path)


def _first_col(gdf, candidates: list[str]) -> str:
    for c in candidates:
        if c in gdf.columns:
            return c
    raise RuntimeError(f"None of {candidates} found in columns {list(gdf.columns)}")


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def _parse_bbox(s: Optional[str]) -> Optional[tuple[float, float, float, float]]:
    if not s:
        return None
    vals = tuple(float(x) for x in s.split(","))
    if len(vals) != 4:
        raise SystemExit("--bbox must be minx,miny,maxx,maxy")
    return vals  # type: ignore[return-value]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="propshield.spatial_layers")
    ap.add_argument("--data-dir", type=Path, default=DEFAULT_DATA_DIR)
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("list")
    for cmd in ("download", "prep"):
        p = sub.add_parser(cmd)
        p.add_argument("layer", choices=[*LAYERS, "all"])
        p.add_argument("--clip-bbox", type=_parse_bbox, default=None)
        p.add_argument("--bbox", type=_parse_bbox, default=None)
        p.add_argument("--states", default="CA")
        p.add_argument("--service-url", default="")

    args = ap.parse_args(argv)
    data_dir: Path = args.data_dir

    if args.cmd == "list":
        for name, lyr in LAYERS.items():
            kind = getattr(lyr.prep, "kind", lyr.kind)
            url = getattr(lyr.prep, "landing_url", lyr.landing_url)
            print(f"{name:16s} {kind:6s} {lyr.title}\n{'':16s}        {url}")
        return 0

    names = list(LAYERS) if args.layer == "all" else [args.layer]
    states = tuple(s.strip() for s in args.states.split(","))
    for name in names:
        fn = LAYERS[name].prep
        kwargs = {}
        import inspect

        params = inspect.signature(fn).parameters
        if "clip_bbox" in params:
            kwargs["clip_bbox"] = args.clip_bbox
        if "bbox" in params:
            kwargs["bbox"] = args.bbox
        if "states" in params:
            kwargs["states"] = states
        if "service_url" in params and args.service_url:
            kwargs["service_url"] = args.service_url
        fn(data_dir, **kwargs)
    return 0


if __name__ == "__main__":
    sys.exit(main())
