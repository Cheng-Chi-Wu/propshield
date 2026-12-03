"""Tests for Muse's spatial pipeline (propshield.spatial / sample_data).

Run:  pytest tests/test_spatial.py
The sample world is built around the blueprint's example property so several
expected values are the blueprint's own: wildfire "Very High", NRI 84.2,
nearest neighbor 18.5 ft, and — through Claude's engine — wildfire_score 82.
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from propshield.sample_data import (  # noqa: E402
    CENTER_LAT,
    CENTER_LNG,
    build_sample_frames,
    write_sample_dem,
    write_sample_whp,
)
from propshield.spatial import (  # noqa: E402
    LayerCoverageError,
    SpatialIndex,
    spatial_lookup,
)

EXAMPLE = (CENTER_LAT, CENTER_LNG)  # 1420 N Altadena Dr, Pasadena (blueprint)
AE_POINT = (CENTER_LAT - 0.012, CENTER_LNG)  # inside the AE strip
DEPRESSION = (CENTER_LAT - 0.006, CENTER_LNG)
RIDGE = (CENTER_LAT + 0.014, CENTER_LNG)


@pytest.fixture(scope="module")
def index(tmp_path_factory) -> SpatialIndex:
    tmp = tmp_path_factory.mktemp("sample")
    dem = write_sample_dem(tmp / "dem_n35w119.tif")
    return SpatialIndex.from_frames(build_sample_frames(), dem_paths=[dem])


def test_example_point_core_fields(index):
    r = index.lookup(*EXAMPLE)
    assert r.fema_flood_zone == "X (Unshaded)"
    assert r.wildfire_hazard_class == "Very High"
    assert r.fema_nri_percentile == 84.2
    assert 0.0 <= r.pluvial_ponding_index <= 100.0
    assert 0.0 <= r.historical_hail_wind_density <= 100.0


def test_example_point_buildings(index):
    r = index.lookup(*EXAMPLE)
    assert r.nearest_neighbor_ft == pytest.approx(18.5, abs=0.6)
    # east (18.5 ft), north (25 ft) and south (90 ft) neighbors intersect the
    # 100 ft buffer; the west one at 150 ft does not.
    assert r.structure_density_100ft == 3.0


def test_storm_density_by_construction(index):
    # 10 qualifying events within 10 km, year span pinned to 20 years
    # -> 5 events/decade -> 5/25 * 100 = 20.0
    r = index.lookup(*EXAMPLE)
    assert r.historical_hail_wind_density == pytest.approx(20.0)


def test_bfe_margin_absent_at_example_present_in_ae(index):
    assert index.lookup(*EXAMPLE).bfe_elevation_margin_ft is None
    r = index.lookup(*AE_POINT)
    assert r.fema_flood_zone == "AE"
    assert r.bfe_elevation_margin_ft is not None


def test_ponding_depression_beats_ridge(index):
    assert index.lookup(*DEPRESSION).pluvial_ponding_index > index.lookup(
        *RIDGE
    ).pluvial_ponding_index


def test_whp_fallback_without_fhsz(tmp_path):
    frames = build_sample_frames()
    frames["wildfire_fhsz"] = None
    whp = write_sample_whp(tmp_path / "whp.tif")
    dem = write_sample_dem(tmp_path / "dem.tif")
    idx = SpatialIndex.from_frames(frames, dem_paths=[dem], whp_path=whp)
    assert idx.lookup(*EXAMPLE).wildfire_hazard_class == "High"


def test_missing_flood_layer_raises():
    frames = build_sample_frames()
    frames["fema_flood"] = None
    idx = SpatialIndex.from_frames(frames)
    with pytest.raises(LayerCoverageError):
        idx.lookup(*EXAMPLE)


def test_module_level_spatial_lookup(index):
    r = spatial_lookup(*EXAMPLE, index=index)
    assert r.fema_flood_zone == "X (Unshaded)"


def test_contract_with_risk_engine(index):
    """The result must feed Claude's risk_engine unchanged (schema.json)."""
    from propshield.risk_provider import _load_risk_engine  # same loader as production

    risk_engine = _load_risk_engine()
    r = index.lookup(*EXAMPLE)
    metrics = risk_engine.SpatialMetrics(**r.as_dict())
    prop = risk_engine.PropertyInput(
        property_id="PROP-001",
        property_name="Oakwood 24-Unit Apartments",
        address="1420 N Altadena Dr, Pasadena, CA 91107",
        coordinates={"lat": EXAMPLE[0], "lng": EXAMPLE[1]},
        building_attributes={
            "building_type": "Multifamily",
            "year_built": 1974,
            "stories": 2,
            "total_sqft": 21500,
            "replacement_cost_usd": 5375000,
        },
        spatial_metrics=metrics,
    )
    assessed = risk_engine.evaluate_property(prop)
    # Blueprint example: Very High (100) with 18.5 ft spacing penalty (55)
    # -> 0.6*100 + 0.4*55 = 82, tier HIGH.
    assert assessed.risk_scores.wildfire_score == 82
    assert assessed.risk_scores.insurance_friction_tier == "HIGH"


def test_lookup_latency(index):
    index.lookup(*EXAMPLE)  # warm-up
    runs = 25
    t0 = time.perf_counter()
    for _ in range(runs):
        index.lookup(*EXAMPLE)
    mean_ms = (time.perf_counter() - t0) / runs * 1000
    print(f"\nmean lookup latency: {mean_ms:.1f} ms")
    assert mean_ms < 50.0, f"blueprint target is <50 ms, got {mean_ms:.1f} ms"


# --- Query-extent coverage (added during real-layer integration) -------------

def _clipped_index(tmp_path, fhsz_keep):
    frames = build_sample_frames()
    frames["wildfire_fhsz"] = frames["wildfire_fhsz"][frames["wildfire_fhsz"].hazard_class == fhsz_keep]
    e = 0.02
    ext = [CENTER_LNG - e, CENTER_LAT - e, CENTER_LNG + e, CENTER_LAT + e]
    return SpatialIndex(frames, dem_paths=[write_sample_dem(tmp_path / "dem.tif")],
                        extents={"wildfire_fhsz": ext, "buildings": ext})


def test_outside_fhsz_inside_queried_area_is_labelled(tmp_path):
    idx = _clipped_index(tmp_path, "Very High")  # drop the Moderate zone in the south
    assert idx.wildfire_class(__import__("shapely.geometry", fromlist=["Point"]).Point(
        CENTER_LNG, CENTER_LAT - 0.015)) == "Outside FHSZ"


def test_point_outside_queried_area_raises(tmp_path):
    from shapely.geometry import Point

    idx = _clipped_index(tmp_path, "Very High")
    far = Point(CENTER_LNG + 0.1, CENTER_LAT)  # outside extent, no FHSZ polygon there
    with pytest.raises(LayerCoverageError):
        idx.wildfire_class(far)
    with pytest.raises(LayerCoverageError):
        idx.building_metrics(far)


def test_missing_buildings_layer_raises(tmp_path):
    frames = build_sample_frames()
    frames["buildings"] = None
    idx = SpatialIndex(frames, dem_paths=[write_sample_dem(tmp_path / "dem.tif")])
    with pytest.raises(LayerCoverageError):
        idx.lookup(*EXAMPLE)


# --- Regression tests for the 2026-11-30 Codex review fixes ----------------


def _single_storm_index(event_pt, storm_years=None):
    import geopandas as gpd

    frames = build_sample_frames()
    frames["storm_events"] = gpd.GeoDataFrame(
        {"event_type": ["Hail"], "magnitude": [2.0], "year": [2010], "geometry": [event_pt]},
        crs=4326,
    )
    return SpatialIndex(frames, storm_years=storm_years)


def test_storm_event_due_east_within_radius_is_counted():
    # 9 km due east: ~0.098 deg of longitude at this latitude, wider than a
    # buffer sized in latitude degrees (0.090 deg) — it used to be dropped.
    import math

    from shapely.geometry import Point

    dlng = 9_000 / (111_320 * math.cos(math.radians(CENTER_LAT)))
    idx = _single_storm_index(Point(CENTER_LNG + dlng, CENTER_LAT), storm_years=10)
    # 1 event / 10 observed years = 1 per decade -> 1/25 * 100
    assert idx.storm_density(Point(CENTER_LNG, CENTER_LAT)) == pytest.approx(4.0)


def test_storm_density_uses_downloaded_year_count():
    from shapely.geometry import Point

    pt = Point(CENTER_LNG, CENTER_LAT)
    ev = Point(CENTER_LNG + 0.01, CENTER_LAT)
    # Without the manifest year count the span collapses to the one event year.
    assert _single_storm_index(ev).storm_density(pt) == pytest.approx(40.0)
    assert _single_storm_index(ev, storm_years=20).storm_density(pt) == pytest.approx(2.0)


def test_severe_wind_threshold_is_knots():
    from propshield.spatial_layers import SEVERE_WIND_KT

    assert SEVERE_WIND_KT == 50  # NOAA stores wind in knots; 50 kt = 58 mph


def test_bfe_margin_positive_means_site_above_bfe(index):
    from shapely.geometry import Point

    from propshield.spatial import FT_PER_M

    lat, lng = AE_POINT
    site_m, _ = index._dem_sample(Point(lng, lat))
    r = index.lookup(lat, lng)
    assert r.bfe_elevation_margin_ft == pytest.approx(site_m * FT_PER_M - 1050.0)


def test_bfe_on_other_vertical_datum_gives_no_margin():
    frames = build_sample_frames()
    frames["fema_bfe"] = frames["fema_bfe"].assign(v_datum="NGVD29")
    import tempfile

    with tempfile.TemporaryDirectory() as d:
        idx = SpatialIndex(frames, dem_paths=[write_sample_dem(Path(d) / "dem.tif")])
        assert idx.lookup(*AE_POINT).bfe_elevation_margin_ft is None


def test_arcgis_empty_page_with_more_records_raises(monkeypatch):
    from propshield import spatial_layers

    def fake_fetch(url):
        if "/query?" in url:
            return {"type": "FeatureCollection", "features": [], "exceededTransferLimit": True}
        return {"objectIdField": "OBJECTID", "maxRecordCount": 1000}

    monkeypatch.setattr(spatial_layers, "_fetch_json", fake_fetch)
    with pytest.raises(RuntimeError, match="incomplete"):
        spatial_layers.arcgis_query_layer("https://example.test/arcgis/rest/services/X/MapServer/0")
