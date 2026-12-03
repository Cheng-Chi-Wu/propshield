"""Adapter test: Muse's spatial_lookup + Claude's risk_engine behind
GPT's RiskProvider protocol (propshield.services / propshield.models).

Skips cleanly when GPT's modules (models.py / services.py) are not present
next to the spatial package — they live in the same package on the Mac.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

models = pytest.importorskip("propshield.models")
services = pytest.importorskip("propshield.services")
from propshield.risk_provider import PropShieldRiskProvider, _load_risk_engine  # noqa: E402

# Load the engine exactly the way the production adapter does (by file path).
risk_engine = _load_risk_engine()
from propshield.sample_data import (  # noqa: E402
    CENTER_LAT,
    CENTER_LNG,
    build_sample_frames,
    write_sample_dem,
)
from propshield.spatial import SpatialIndex  # noqa: E402


@pytest.fixture(scope="module")
def provider(tmp_path_factory) -> PropShieldRiskProvider:
    tmp = tmp_path_factory.mktemp("provider")
    index = SpatialIndex.from_frames(
        build_sample_frames(), dem_paths=[write_sample_dem(tmp / "dem.tif")]
    )
    return PropShieldRiskProvider(index, engine=risk_engine)


def _building(**over):
    base = dict(
        building_type="Multifamily",
        year_built=1974,
        stories=2,
        total_sqft=21500,
        replacement_cost_usd=5375000,
    )
    base.update(over)
    return models.Building(**base)


def test_evaluate_matches_gpt_property_contract(provider):
    coords = models.Coordinates(lat=CENTER_LAT, lng=CENTER_LNG)
    result = asyncio.run(provider.evaluate(coords, _building()))
    # Merge exactly the way services.analyze() does, then validate.
    prop = models.Property(
        property_id="PROP-001",
        property_name="Oakwood 24-Unit Apartments",
        address="1420 N Altadena Dr, Pasadena, CA 91107",
        coordinates=coords,
        building_attributes=_building(),
    )
    merged = models.Property.model_validate(
        {**prop.model_dump(), **result, "status": "evaluated"}
    )
    assert merged.risk_scores.wildfire_score == 82
    assert merged.risk_scores.insurance_friction_tier == "HIGH"
    assert merged.spatial_metrics["nearest_neighbor_ft"] == pytest.approx(18.5, abs=0.6)
    assert merged.provenance["scoring"].startswith("Claude risk_engine")


def test_missing_building_input_raises_service_error(provider):
    coords = models.Coordinates(lat=CENTER_LAT, lng=CENTER_LNG)
    with pytest.raises(services.ServiceError, match="year_built"):
        asyncio.run(provider.evaluate(coords, _building(year_built=None)))


def test_uncovered_point_raises_service_error(provider):
    coords = models.Coordinates(lat=40.0, lng=-100.0)  # outside the sample world
    with pytest.raises(services.ServiceError):
        asyncio.run(provider.evaluate(coords, _building()))


class _FakeResult:
    provenance = {"layers": ["fake"]}

    def __init__(self, zone):
        self.zone = zone

    def as_dict(self):
        return dict(fema_flood_zone=self.zone, pluvial_ponding_index=10.0,
                    wildfire_hazard_class="Very High (FHSZ)", nearest_neighbor_ft=18.5,
                    historical_hail_wind_density=5.0, fema_nri_percentile=50.0)


class _FakeIndex:
    """lat > 35 returns an unrecognized flood zone label."""

    revision = "fake-rev"

    def lookup(self, lat, lng):
        return _FakeResult("X" if lat > 35 else "X (Unshaded)")


def _prop(pid, lat, address="1420 N Altadena Dr, Pasadena, CA 91107"):
    return models.Property(property_id=pid, property_name=pid, address=address,
                           coordinates=models.Coordinates(lat=lat, lng=-118.13),
                           building_attributes=_building())


def test_analyze_isolates_rejected_label_merges_provenance_and_passes_address():
    provider = PropShieldRiskProvider(_FakeIndex(), engine=risk_engine)
    good, bad = asyncio.run(services.analyze([_prop("GOOD", 34.17), _prop("BAD", 36.0)], None, provider))
    assert good.status == "evaluated"
    assert "geocoding" in good.provenance and "scoring" in good.provenance
    assert any("Safer from Wildfires" in (a.underwriting_impact or "") for a in good.capex_mitigation_actions)
    assert bad.status == "pending_data" and bad.risk_scores is None
    assert any("not recognized by risk_engine" in w for w in bad.warnings)


def test_unexpected_error_still_propagates():
    class Boom:
        def lookup(self, lat, lng):
            raise ValueError("internal bug")

    provider = PropShieldRiskProvider(Boom(), engine=risk_engine)
    with pytest.raises(ValueError, match="internal bug"):
        asyncio.run(services.analyze([_prop("X", 34.17)], None, provider))
