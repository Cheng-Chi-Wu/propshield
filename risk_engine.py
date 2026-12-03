"""PropShield AI — deterministic underwriting scoring engine (owner: Claude).

White-box rules only: every score is reproducible from the inputs and the
constants in this file. No LLM, no I/O, no clock reads. Spec: PLAN.md.

Inputs come from Muse's `spatial_lookup(lat, lng)` (spatial_metrics) plus the
building attributes; output matches the `properties[]` item of schema.json.

Errors: invalid model input raises pydantic.ValidationError at construction;
unknown hazard labels raise RiskInputError during scoring. Both are ValueError
subclasses; anything else is a programming error.

No `from __future__ import annotations`: the backend loads this file via
importlib without registering it in sys.modules, and Pydantic must then
resolve annotations eagerly. Keep annotations Python 3.9-compatible.
"""

import math
import re
from datetime import datetime, timezone
from fractions import Fraction
from typing import Literal, Optional, Union

from pydantic import BaseModel, ConfigDict, Field

ENGINE_VERSION = "1.0.0"


class RiskInputError(ValueError):
    """An input label the rule tables do not recognize. Never guessed."""


# ---------------------------------------------------------------------------
# Data contract (schema.json)
# ---------------------------------------------------------------------------

FrictionTier = Literal["LOW", "ELEVATED", "HIGH"]
Hazard = Literal["Flood", "Wildfire"]


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Coordinates(_Model):
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)


class BuildingAttributes(_Model):
    building_type: str
    year_built: int = Field(ge=1700, le=2100)
    stories: int = Field(ge=1, le=200)
    total_sqft: float = Field(gt=0, le=20_000_000)
    replacement_cost_usd: float = Field(gt=0, le=1e11)


class SpatialMetrics(_Model):
    """Output of Muse's spatial_lookup(). Index fields are normalized 0–100."""

    fema_flood_zone: str
    pluvial_ponding_index: float = Field(ge=0, le=100)
    wildfire_hazard_class: str
    # Required. Explicit null = search completed, no neighbor in range.
    nearest_neighbor_ft: Optional[float] = Field(ge=0)
    historical_hail_wind_density: float = Field(ge=0, le=100)
    fema_nri_percentile: float = Field(ge=0, le=100)  # carried, not scored
    bfe_elevation_margin_ft: Optional[float] = Field(default=None, ge=-1000, le=1000)
    structure_density_100ft: Optional[float] = Field(default=None, ge=0)


class RiskScores(_Model):
    flood_score: int = Field(ge=0, le=100)
    wildfire_score: int = Field(ge=0, le=100)
    wind_hail_score: int = Field(ge=0, le=100)
    composite_risk_score: int = Field(ge=0, le=100)
    insurance_friction_tier: FrictionTier
    estimated_premium_multiplier: str


class CapexMitigationAction(_Model):
    code: str
    hazard: Hazard
    action: str
    estimated_capex_usd: int = Field(ge=0)
    underwriting_impact: str


class PropertyInput(_Model):
    property_id: str
    property_name: str
    address: str
    coordinates: Coordinates
    building_attributes: BuildingAttributes
    spatial_metrics: SpatialMetrics


class PropertyAssessment(PropertyInput):
    risk_scores: RiskScores
    capex_mitigation_actions: list[CapexMitigationAction]


class RequestMetadata(_Model):
    portfolio_name: str
    evaluated_at: datetime
    total_properties: int = Field(ge=0)


class PortfolioReport(_Model):
    """Engine-only result. The backend adapter maps it to its own payload."""

    request_metadata: RequestMetadata
    properties: list[PropertyAssessment]


# ---------------------------------------------------------------------------
# Rule tables
# ---------------------------------------------------------------------------

# FEMA NFHL zone -> (hazard points, SFHA class).
_FLOOD_ZONES: dict[str, tuple[int, Optional[str]]] = {
    **{z: (100, "V") for z in ["V", "VE", *(f"V{i}" for i in range(1, 31))]},
    **{z: (90, "A") for z in ["A", "AE", "AH", "AO", "AR", "A99", *(f"A{i}" for i in range(1, 31))]},
    "X (SHADED)": (40, None),
    "X500": (40, None),
    "B": (40, None),
    "D": (35, None),
    "X (UNSHADED)": (10, None),
    "C": (10, None),
}

# Federally regulated lenders require flood insurance inside the SFHA, so the
# score never drops below HIGH there.
SFHA_FLOOR = {"V": 85, "A": 75}

_WILDFIRE_CLASSES = {
    "very high": 100,
    "high": 75,
    "moderate": 45,
    "low": 20,
    "very low": 5,
    # CA: inside the mapped FHSZ area but in no Moderate+ zone. Unzoned is not
    # non-burnable, so it scores like Low rather than zero.
    "outside fhsz": 20,
    "non-burnable": 0,
    "water": 0,
}
SPACING_PENALTY_MIN_HAZARD = 45  # spread penalty only applies in Moderate+ zones

TIER_ELEVATED_MIN = 45
TIER_HIGH_MIN = 75

PREMIUM_MULTIPLIER = {
    "LOW": "1.0x - 1.2x (Standard Market)",
    "ELEVATED": "1.5x - 2.5x (Standard Market, Higher Deductible)",
    "HIGH": "2.2x - 3.0x (E&S / FAIR Plan Likely)",
}

MITIGATION_TRIGGER = 50

_W60, _W40, _W50 = Fraction(3, 5), Fraction(2, 5), Fraction(1, 2)


# ---------------------------------------------------------------------------
# Exact arithmetic helpers
# ---------------------------------------------------------------------------


def _q(x: float) -> Fraction:
    """Exact rational of the float's shortest decimal form (no decimal context)."""
    return Fraction(repr(x))


def _score(x: Fraction) -> int:
    """Half-up round and clamp to 0–100."""
    return max(0, min(100, math.floor(x + Fraction(1, 2))))


# ---------------------------------------------------------------------------
# Label parsing
# ---------------------------------------------------------------------------


def parse_flood_zone(zone: str) -> tuple[int, Optional[str]]:
    """Return (hazard points, SFHA class 'V'/'A'/None). Unknown labels raise."""
    z = re.sub(r"\s+", " ", zone.strip().upper())
    z = re.sub(r"\s*\(\s*", " (", z)
    z = re.sub(r"\s*\)", ")", z)
    try:
        return _FLOOD_ZONES[z]
    except KeyError:
        raise RiskInputError(f"Unrecognized FEMA flood zone: {zone!r}") from None


def parse_wildfire_class(hazard_class: str) -> int:
    c = re.sub(r"\s+\((FHSZ|WHP)\)$", "", hazard_class.strip(), flags=re.IGNORECASE)
    c = re.sub(r"\s+", " ", c).lower()
    try:
        return _WILDFIRE_CLASSES[c]
    except KeyError:
        raise RiskInputError(f"Unrecognized wildfire hazard class: {hazard_class!r}") from None


# ---------------------------------------------------------------------------
# Scoring
# ---------------------------------------------------------------------------


def _spacing_penalty(nearest_neighbor_ft: Optional[float]) -> int:
    """Structure-to-structure fire spread penalty (0–100)."""
    if nearest_neighbor_ft is None or nearest_neighbor_ft >= 30:
        return 0
    if nearest_neighbor_ft >= 15:
        return 55
    return 100


def _building_age_points(year_built: int) -> int:
    """Wind/hail vulnerability by building-code era (pure: no clock read)."""
    if year_built >= 2010:
        return 10
    if year_built >= 2000:  # IBC 2000 adoption
        return 20
    if year_built >= 1990:
        return 35
    if year_built >= 1980:
        return 50
    return 60  # capped so age alone can't push a calm-area building past LOW


def _apply_sfha_floor(score: int, sfha: Optional[str]) -> int:
    return max(score, SFHA_FLOOR[sfha]) if sfha else score


def score_flood(m: SpatialMetrics) -> int:
    """60% FEMA zone + 40% pluvial ponding index, floored inside the SFHA."""
    zone_points, sfha = parse_flood_zone(m.fema_flood_zone)
    return _apply_sfha_floor(_score(_W60 * zone_points + _W40 * _q(m.pluvial_ponding_index)), sfha)


def score_wildfire(m: SpatialMetrics) -> int:
    """60% hazard class + 40% structure-spacing (<30 ft) spread penalty."""
    hazard = parse_wildfire_class(m.wildfire_hazard_class)
    penalty = _spacing_penalty(m.nearest_neighbor_ft) if hazard >= SPACING_PENALTY_MIN_HAZARD else 0
    return _score(_W60 * hazard + _W40 * penalty)


def score_wind_hail(m: SpatialMetrics, year_built: int) -> int:
    """50% NOAA storm density index + 50% building-age vulnerability."""
    return _score(_W50 * _q(m.historical_hail_wind_density) + _W50 * _building_age_points(year_built))


def composite_score(flood: int, wildfire: int, wind_hail: int) -> int:
    """Worst peril dominates: 60% max + 40% mean."""
    s = (flood, wildfire, wind_hail)
    return _score(_W60 * max(s) + _W40 * Fraction(sum(s), 3))


def friction_tier(flood: int, wildfire: int, wind_hail: int) -> FrictionTier:
    worst = max(flood, wildfire, wind_hail)
    if worst >= TIER_HIGH_MIN:
        return "HIGH"
    if worst >= TIER_ELEVATED_MIN:
        return "ELEVATED"
    return "LOW"


def compute_risk_scores(m: SpatialMetrics, b: BuildingAttributes) -> RiskScores:
    flood = score_flood(m)
    wildfire = score_wildfire(m)
    wind_hail = score_wind_hail(m, b.year_built)
    tier = friction_tier(flood, wildfire, wind_hail)
    return RiskScores(
        flood_score=flood,
        wildfire_score=wildfire,
        wind_hail_score=wind_hail,
        composite_risk_score=composite_score(flood, wildfire, wind_hail),
        insurance_friction_tier=tier,
        estimated_premium_multiplier=PREMIUM_MULTIPLIER[tier],
    )


# ---------------------------------------------------------------------------
# CapEx mitigation triggers
# ---------------------------------------------------------------------------
# Planning-grade cost estimates (order of magnitude for a DD memo), not
# contractor quotes. Footprint/perimeter assume a square building.

_SFHA_NOTE = (
    " If the loan carries a mandatory flood insurance requirement, mitigation does not remove it;"
    " verified floodproofing may reduce flood premium subject to insurer criteria."
)
_CA_NOTE = (
    " May support a California Safer from Wildfires discount once work is completed, verified,"
    " and the insurer's program applies."
)


def _footprint_sqft(b: BuildingAttributes) -> Fraction:
    return _q(b.total_sqft) / b.stories


def _perimeter_ft(b: BuildingAttributes) -> float:
    return 4 * math.sqrt(_footprint_sqft(b))  # irrational: float is fine here


def _round_to_500(x: Union[Fraction, float]) -> int:
    """Half-up to the nearest $500 (exact when given a Fraction)."""
    return int(math.floor(Fraction(x) / 500 + Fraction(1, 2)) * 500)


def _state_of(address: str) -> Optional[str]:
    m = re.search(r"(?:^|[\s,])([A-Za-z]{2})\s+\d{5}(?:-\d{4})?$", address.strip())
    return m.group(1).upper() if m else None


def _impact(hazard: Hazard, credit: int, scores: RiskScores, sfha: Optional[str]) -> str:
    """Single-action projection: peril change, then overall tier with the other perils."""
    flood, wildfire, wind = scores.flood_score, scores.wildfire_score, scores.wind_hail_score
    if hazard == "Flood":
        before = flood
        after = _apply_sfha_floor(max(0, flood - credit), sfha)
        flood = after
    else:
        before = wildfire
        after = max(0, wildfire - credit)
        wildfire = after
    name = hazard.lower()
    peril_before, peril_after = friction_tier(before, 0, 0), friction_tier(after, 0, 0)
    if hazard == "Flood" and sfha and after == SFHA_FLOOR[sfha] and before - credit < after:
        peril = f"Modeled {name} score {before} -> {after} (SFHA floor; zone unchanged)"
    elif peril_before == peril_after:
        peril = f"Modeled {name} score {before} -> {after} (peril stays {peril_before})"
    else:
        peril = f"Modeled {name} score {before} -> {after} (peril {peril_before} -> {peril_after})"
    overall_before = scores.insurance_friction_tier
    overall_after = friction_tier(flood, wildfire, wind)
    if overall_before == overall_after:
        overall = f"overall tier stays {overall_before}."
    else:
        overall = f"overall tier {overall_before} -> {overall_after}."
    return f"{peril}; {overall}"


def mitigation_actions(
    m: SpatialMetrics, b: BuildingAttributes, scores: RiskScores, address: str
) -> list[CapexMitigationAction]:
    actions: list[CapexMitigationAction] = []

    if scores.flood_score >= MITIGATION_TRIGGER:
        _, sfha = parse_flood_zone(m.fema_flood_zone)
        sfha_note = _SFHA_NOTE if sfha else ""
        if m.bfe_elevation_margin_ft is not None:
            mep_target = "at least 1 ft above Base Flood Elevation (BFE)"
        else:
            mep_target = (
                "at least 1 ft above the design flood elevation; no BFE is available, so first establish it"
                " via an Elevation Certificate or site survey"
            )
        actions += [
            CapexMitigationAction(
                code="FL-01",
                hazard="Flood",
                action="Install deployable flood barriers at ground-floor entrances, loading doors and garage openings.",
                estimated_capex_usd=_round_to_500(_perimeter_ft(b) * 0.25 * 450),
                underwriting_impact=_impact("Flood", 10, scores, sfha) + sfha_note,
            ),
            CapexMitigationAction(
                code="FL-02",
                hazard="Flood",
                action=f"Elevate MEP equipment (electrical panels, HVAC, water heaters) {mep_target}.",
                estimated_capex_usd=_round_to_500(15000 + Fraction(3, 2) * _q(b.total_sqft)),
                underwriting_impact=_impact("Flood", 8, scores, sfha) + sfha_note,
            ),
            CapexMitigationAction(
                code="FL-03",
                hazard="Flood",
                action="Add automatic sump pumps with battery backup and backflow valves for any below-grade space.",
                estimated_capex_usd=_round_to_500(6000 + Fraction(1, 5) * _footprint_sqft(b)),
                underwriting_impact=_impact("Flood", 4, scores, sfha) + sfha_note,
            ),
        ]

    if scores.wildfire_score >= MITIGATION_TRIGGER:
        ca_note = _CA_NOTE if _state_of(address) == "CA" else ""
        actions += [
            CapexMitigationAction(
                code="WF-01",
                hazard="Wildfire",
                action="Install 1/8-inch metal mesh ember-resistant attic/crawlspace vents and clear 0-5ft non-combustible zone.",
                estimated_capex_usd=_round_to_500(3000 + Fraction(1, 4) * _q(b.total_sqft)),
                underwriting_impact=_impact("Wildfire", 10, scores, None) + ca_note,
            ),
            CapexMitigationAction(
                code="WF-02",
                hazard="Wildfire",
                action="Upgrade to a Class A fire-rated roof assembly.",
                estimated_capex_usd=_round_to_500(_footprint_sqft(b) * Fraction(11, 10) * 12),
                underwriting_impact=_impact("Wildfire", 12, scores, None) + ca_note,
            ),
        ]

    return actions


# ---------------------------------------------------------------------------
# Entry points
# ---------------------------------------------------------------------------


def evaluate_property(p: PropertyInput) -> PropertyAssessment:
    scores = compute_risk_scores(p.spatial_metrics, p.building_attributes)
    return PropertyAssessment(
        **p.model_dump(),
        risk_scores=scores,
        capex_mitigation_actions=mitigation_actions(
            p.spatial_metrics, p.building_attributes, scores, p.address
        ),
    )


def evaluate_portfolio(
    portfolio_name: str, properties: list[PropertyInput], evaluated_at: datetime
) -> PortfolioReport:
    """`evaluated_at` is passed in so the engine stays a pure function.

    Aware datetimes are stored in UTC so the JSON round trip keeps the instant.
    """
    if evaluated_at.utcoffset() is not None:  # aware; naive (incl. tzinfo returning None) kept as-is
        try:
            evaluated_at = evaluated_at.astimezone(timezone.utc)
        except OverflowError:
            raise RiskInputError(f"evaluated_at has no representable UTC instant: {evaluated_at!r}") from None
    return PortfolioReport(
        request_metadata=RequestMetadata(
            portfolio_name=portfolio_name,
            evaluated_at=evaluated_at,
            total_properties=len(properties),
        ),
        properties=[evaluate_property(p) for p in properties],
    )
