"""PropShield AI — synthetic sample layers for offline development & tests.

Builds a miniature, fully deterministic world around the blueprint's example
property (1420 N Altadena Dr, Pasadena, CA — 34.1706, -118.1318) so the whole
pipeline runs end-to-end with no downloads:

  * flood:      "X (Unshaded)" at the example point, an "AE" strip to the south
  * wildfire:   CAL FIRE-style "Very High" north / "Moderate" south
  * tracts:     one tract, NRI EAL percentile 84.2 (matches blueprint example)
  * buildings:  target footprint with an 18.5 ft east neighbor (blueprint
                example value), a 25 ft north neighbor, a 90 ft south neighbor
                (all three inside the 100 ft density buffer) and a 150 ft west
                neighbor (outside it)
  * storms:     10 qualifying events within 10 km over a 20-year span
                -> historical_hail_wind_density == 20.0 by construction
  * DEM:        synthetic 10 m raster, gentle southward slope + one depression
  * WHP:        constant class 4 ("High") raster, for the no-FHSZ fallback path

Nothing here is real data; never ship it as production layers.
"""

from __future__ import annotations

from pathlib import Path

import geopandas as gpd
import numpy as np
from shapely.geometry import Point, Polygon, box

CENTER_LAT, CENTER_LNG = 34.1706, -118.1318
EXTENT = 0.02  # degrees, half-size of the sample world
FT = 0.3048


def _rect(cx: float, cy: float, w: float, h: float) -> Polygon:
    return box(cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2)


def build_sample_frames() -> dict[str, gpd.GeoDataFrame]:
    """All vector layers as GeoDataFrames (EPSG:4326), keyed by layer name."""
    lat, lng = CENTER_LAT, CENTER_LNG
    e = EXTENT
    world = _rect(lng, lat, 2 * e, 2 * e)

    # --- FEMA flood: X (Unshaded) base, AE strip in the south ---------------
    ae_strip = _rect(lng, lat - 0.012, 2 * e, 0.006)
    flood = gpd.GeoDataFrame(
        {
            "zone": ["X (Unshaded)", "AE"],
            "zone_raw": ["X", "AE"],
            "subtype": ["AREA OF MINIMAL FLOOD HAZARD", None],
            "geometry": [world, ae_strip],
        },
        crs=4326,
    )
    # BFE line running east-west through the AE strip.
    bfe = gpd.GeoDataFrame(
        {"bfe_ft": [1050.0], "geometry": [box(lng - e, lat - 0.012, lng + e, lat - 0.0119)]},
        crs=4326,
    )

    # --- Wildfire FHSZ: Very High north, Moderate south ---------------------
    # Split at lat-0.004 so the example point sits strictly inside Very High
    # (a point exactly on a polygon boundary is "contained" by neither).
    fhsz = gpd.GeoDataFrame(
        {
            "hazard_class": ["Very High", "Moderate"],
            "geometry": [
                _rect(lng, lat + (e / 2 - 0.002), 2 * e, e + 0.004),
                _rect(lng, lat - (e / 2 + 0.002), 2 * e, e - 0.004),
            ],
        },
        crs=4326,
    )

    # --- Census tract + NRI ---------------------------------------------------
    tracts = gpd.GeoDataFrame(
        {"geoid": ["06037123400"], "nri_eal_percentile": [84.2], "geometry": [world]},
        crs=4326,
    )

    # --- Buildings, laid out in UTM so foot distances are exact -------------
    pt_utm = gpd.GeoSeries([Point(lng, lat)], crs=4326).to_crs(32611).iloc[0]
    w, d = 40 * FT, 30 * FT  # target footprint 40 x 30 ft
    local = {
        "target": _rect(pt_utm.x, pt_utm.y, w, d),
        "east_18.5ft": _rect(pt_utm.x + w / 2 + 18.5 * FT + w / 2, pt_utm.y, w, d),
        "north_25ft": _rect(pt_utm.x, pt_utm.y + d / 2 + 25 * FT + d / 2, w, d),
        "south_90ft": _rect(pt_utm.x, pt_utm.y - (d / 2 + 90 * FT + d / 2), w, d),
        "west_150ft": _rect(pt_utm.x - (w / 2 + 150 * FT + w / 2), pt_utm.y, w, d),
        "far_300m": _rect(pt_utm.x + 300, pt_utm.y + 300, w, d),
    }
    buildings = gpd.GeoDataFrame(
        {"geometry": list(local.values())}, crs=32611
    ).to_crs(4326)

    # --- NOAA storm events: 10 within 10 km, span pinned to 20 years --------
    ev_pts = [Point(lng + 0.03 * np.cos(a), lat + 0.03 * np.sin(a)) for a in np.linspace(0, 5.5, 10)]
    ev_years = list(range(2006, 2016))
    far_pts = [Point(lng + 0.3, lat + 0.3), Point(lng - 0.3, lat - 0.3)]  # >10 km away
    storms = gpd.GeoDataFrame(
        {
            "event_type": ["Hail"] * 5 + ["Thunderstorm Wind"] * 5 + ["Hail", "Hail"],
            "magnitude": [2.0] * 5 + [65.0] * 5 + [2.0, 2.0],
            "year": ev_years + [2006, 2025],
            "geometry": ev_pts + far_pts,
        },
        crs=4326,
    )

    return {
        "fema_flood": flood,
        "fema_bfe": bfe,
        "wildfire_fhsz": fhsz,
        "buildings": buildings,
        "census_tracts": tracts,
        "storm_events": storms,
    }


def write_sample_dem(path: Path) -> Path:
    """Synthetic DEM (EPSG:4326, ~10 m cells): southward slope + depression."""
    import rasterio
    from rasterio.transform import from_origin

    lat, lng = CENTER_LAT, CENTER_LNG
    res = 0.00009  # ~10 m
    size = int(2 * EXTENT / res)
    xs = lng - EXTENT + res * (np.arange(size) + 0.5)
    ys = lat + EXTENT - res * (np.arange(size) + 0.5)
    xx, yy = np.meshgrid(xs, ys)
    elev = 300.0 + (yy - lat) * 800.0  # rises to the north (foothills)
    # Depression centered just south of the example point.
    dep = -6.0 * np.exp(-(((xx - lng) / 0.004) ** 2 + ((yy - (lat - 0.006)) / 0.004) ** 2))
    elev = (elev + dep).astype("float32")
    path.parent.mkdir(parents=True, exist_ok=True)
    with rasterio.open(
        path,
        "w",
        driver="GTiff",
        height=size,
        width=size,
        count=1,
        dtype="float32",
        crs="EPSG:4326",
        transform=from_origin(lng - EXTENT, lat + EXTENT, res, res),
    ) as dst:
        dst.write(elev, 1)
    return path


def write_sample_whp(path: Path) -> Path:
    """Constant WHP class raster (4 = High) over the sample world."""
    import rasterio
    from rasterio.transform import from_origin

    res = 0.001
    size = int(2 * EXTENT / res)
    arr = np.full((size, size), 4, dtype="uint8")
    path.parent.mkdir(parents=True, exist_ok=True)
    with rasterio.open(
        path,
        "w",
        driver="GTiff",
        height=size,
        width=size,
        count=1,
        dtype="uint8",
        crs="EPSG:4326",
        transform=from_origin(CENTER_LNG - EXTENT, CENTER_LAT + EXTENT, res, res),
    ) as dst:
        dst.write(arr, 1)
    return path


def build_sample_data(out_dir: Path) -> Path:
    """Write a complete sample data dir (processed/ layout) and return it."""
    pdir = Path(out_dir) / "processed"
    pdir.mkdir(parents=True, exist_ok=True)
    for name, gdf in build_sample_frames().items():
        gdf.to_parquet(pdir / f"{name}.parquet")
    write_sample_dem(pdir / "dem_n35w119.tif")
    write_sample_whp(pdir / "whp.tif")
    return Path(out_dir)
