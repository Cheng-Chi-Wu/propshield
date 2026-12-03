"""Unit tests for risk_engine.py. Run: python3 -m unittest -v test_risk_engine"""

import decimal
import importlib.util
import json
import unittest
from datetime import datetime, timedelta, timezone, tzinfo
from zoneinfo import ZoneInfo
from pathlib import Path

from pydantic import ValidationError

import risk_engine as re_
from risk_engine import (
    BuildingAttributes,
    PropertyAssessment,
    PropertyInput,
    RiskInputError,
    RiskScores,
    SpatialMetrics,
    composite_score,
    compute_risk_scores,
    evaluate_portfolio,
    evaluate_property,
    friction_tier,
    mitigation_actions,
    parse_flood_zone,
    parse_wildfire_class,
    score_flood,
    score_wildfire,
    score_wind_hail,
)

EVALUATED_AT = datetime(2026, 11, 21, 23, 40, tzinfo=timezone.utc)


def metrics(**kw) -> SpatialMetrics:
    base = dict(
        fema_flood_zone="X (Unshaded)",
        pluvial_ponding_index=0.0,
        wildfire_hazard_class="Non-burnable",
        nearest_neighbor_ft=None,
        historical_hail_wind_density=0.0,
        fema_nri_percentile=50.0,
    )
    base.update(kw)
    return SpatialMetrics(**base)


def building(**kw) -> BuildingAttributes:
    base = dict(building_type="Multifamily", year_built=2015, stories=2, total_sqft=21500, replacement_cost_usd=5375000)
    base.update(kw)
    return BuildingAttributes(**base)


def prop(address="1420 N Altadena Dr, Pasadena, CA 91107", m=None, b=None, pid="PROP-001") -> PropertyInput:
    return PropertyInput(
        property_id=pid,
        property_name="Oakwood 24-Unit Apartments",
        address=address,
        coordinates={"lat": 34.1706, "lng": -118.1318},
        building_attributes=b or building(),
        spatial_metrics=m or metrics(),
    )


# The blueprint §IV example, plus the storm density the engine requires.
BLUEPRINT_METRICS = dict(
    fema_flood_zone="X (Unshaded)",
    pluvial_ponding_index=28.4,
    wildfire_hazard_class="Very High (FHSZ)",
    nearest_neighbor_ft=18.5,
    fema_nri_percentile=84.2,
)


def blueprint_property() -> PropertyInput:
    return prop(
        m=metrics(**BLUEPRINT_METRICS, historical_hail_wind_density=2.0),
        b=building(year_built=1974),
    )


class TestFloodZoneParsing(unittest.TestCase):
    def test_accepted_labels(self):
        cases = {
            "V": (100, "V"), "VE": (100, "V"), "V1": (100, "V"), "V30": (100, "V"),
            "A": (90, "A"), "AE": (90, "A"), "AH": (90, "A"), "AO": (90, "A"),
            "AR": (90, "A"), "A99": (90, "A"), "A1": (90, "A"), "A30": (90, "A"),
            "X (Shaded)": (40, None), "X500": (40, None), "B": (40, None),
            "D": (35, None),
            "X (Unshaded)": (10, None), "C": (10, None),
        }
        for label, expected in cases.items():
            with self.subTest(label=label):
                self.assertEqual(parse_flood_zone(label), expected)

    def test_every_numbered_zone(self):
        for i in range(1, 31):
            with self.subTest(i=i):
                self.assertEqual(parse_flood_zone(f"A{i}"), (90, "A"))
                self.assertEqual(parse_flood_zone(f"V{i}"), (100, "V"))

    def test_normalization(self):
        self.assertEqual(parse_flood_zone("  ae "), (90, "A"))
        self.assertEqual(parse_flood_zone("x(  shaded )"), (40, None))
        self.assertEqual(parse_flood_zone("X  (UNSHADED)"), (10, None))

    def test_rejected_labels(self):
        for label in ["X", "A31", "V0", "AE (foo)", "", "AREA NOT INCLUDED", "Zone AE", "OPEN WATER"]:
            with self.subTest(label=label), self.assertRaises(RiskInputError):
                parse_flood_zone(label)


class TestWildfireClassParsing(unittest.TestCase):
    def test_accepted_labels(self):
        cases = {"Very High": 100, "High": 75, "Moderate": 45, "Low": 20, "Very Low": 5,
                 "Non-burnable": 0, "Water": 0, "Very High (FHSZ)": 100, "moderate (whp)": 45,
                 "Outside FHSZ": 20,
                 "  very   high  ": 100}
        for label, pts in cases.items():
            with self.subTest(label=label):
                self.assertEqual(parse_wildfire_class(label), pts)

    def test_rejected_labels(self):
        for label in ["Low confidence", "", "Extreme", "High (CALFIRE)", "Very", "High(WHP)", "Very High(FHSZ)",
                      "None", "Outside"]:
            with self.subTest(label=label), self.assertRaises(RiskInputError):
                parse_wildfire_class(label)


class TestFloodScore(unittest.TestCase):
    def test_weighted(self):
        self.assertEqual(score_flood(metrics(pluvial_ponding_index=28.4)), 17)  # 6 + 11.36
        self.assertEqual(score_flood(metrics(fema_flood_zone="X (Shaded)", pluvial_ponding_index=100)), 64)

    def test_sfha_floor(self):
        self.assertEqual(score_flood(metrics(fema_flood_zone="AE")), 75)
        self.assertEqual(score_flood(metrics(fema_flood_zone="VE")), 85)
        self.assertEqual(score_flood(metrics(fema_flood_zone="AE", pluvial_ponding_index=100)), 94)
        self.assertEqual(score_flood(metrics(fema_flood_zone="VE", pluvial_ponding_index=100)), 100)


class TestWildfireScore(unittest.TestCase):
    def wf(self, cls, ft):
        return score_wildfire(metrics(wildfire_hazard_class=cls, nearest_neighbor_ft=ft))

    def test_blueprint_example(self):
        self.assertEqual(self.wf("Very High (FHSZ)", 18.5), 82)

    def test_spacing_boundaries(self):
        self.assertEqual(self.wf("Very High", 14.9), 100)
        self.assertEqual(self.wf("Very High", 15), 82)
        self.assertEqual(self.wf("Very High", 29.9), 82)
        self.assertEqual(self.wf("Very High", 30), 60)
        self.assertEqual(self.wf("Very High", None), 60)

    def test_penalty_only_in_moderate_plus(self):
        self.assertEqual(self.wf("Moderate", 10), 67)  # 27 + 40
        self.assertEqual(self.wf("Low", 5), 12)
        self.assertEqual(self.wf("Very Low", 5), 3)
        self.assertEqual(self.wf("Non-burnable", 5), 0)

    def test_nearest_neighbor_is_required(self):
        data = metrics().model_dump()
        del data["nearest_neighbor_ft"]
        with self.assertRaises(ValidationError):
            SpatialMetrics(**data)


class TestWindHailScore(unittest.TestCase):
    def test_age_eras(self):
        for year, pts in [(2010, 10), (2009, 20), (2000, 20), (1999, 35), (1990, 35),
                          (1989, 50), (1980, 50), (1979, 60), (1700, 60)]:
            with self.subTest(year=year):
                self.assertEqual(score_wind_hail(metrics(historical_hail_wind_density=0), year), round(pts / 2))

    def test_pre_1980_elevated_threshold(self):
        def tier(d):
            s = score_wind_hail(metrics(historical_hail_wind_density=d), 1974)
            return s, friction_tier(0, 0, s)
        self.assertEqual(tier(28), (44, "LOW"))
        self.assertEqual(tier(28.999999999999996), (44, "LOW"))
        self.assertEqual(tier(29), (45, "ELEVATED"))

    def test_independent_of_caller_decimal_context(self):
        p = prop(m=metrics(historical_hail_wind_density=28.999999999999996, pluvial_ponding_index=28.4),
                 b=building(year_built=1974))
        baseline = evaluate_property(p).risk_scores
        with decimal.localcontext() as ctx:
            ctx.prec = 3
            ctx.rounding = decimal.ROUND_HALF_EVEN
            self.assertEqual(evaluate_property(p).risk_scores, baseline)
        self.assertEqual((baseline.wind_hail_score, baseline.insurance_friction_tier), (44, "LOW"))


class TestCompositeAndTier(unittest.TestCase):
    def test_composite(self):
        self.assertEqual(composite_score(24, 82, 31), 67)
        self.assertEqual(composite_score(17, 82, 31), 67)
        self.assertEqual(composite_score(0, 0, 0), 0)
        self.assertEqual(composite_score(100, 100, 100), 100)

    def test_tier_boundaries(self):
        for worst, tier in [(44, "LOW"), (45, "ELEVATED"), (74, "ELEVATED"), (75, "HIGH")]:
            with self.subTest(worst=worst):
                self.assertEqual(friction_tier(0, worst, 0), tier)
                self.assertEqual(friction_tier(worst, 0, 0), tier)
                self.assertEqual(friction_tier(0, 0, worst), tier)

    def test_premium_multiplier_follows_tier(self):
        s = compute_risk_scores(metrics(fema_flood_zone="AE"), building())
        self.assertEqual(s.insurance_friction_tier, "HIGH")
        self.assertEqual(s.estimated_premium_multiplier, "2.2x - 3.0x (E&S / FAIR Plan Likely)")


class TestMitigation(unittest.TestCase):
    def codes(self, p):
        return [a.code for a in evaluate_property(p).capex_mitigation_actions]

    def test_no_actions_below_trigger(self):
        # Moderate + 15ft -> 27 + 22 = 49
        p = prop(m=metrics(wildfire_hazard_class="Moderate", nearest_neighbor_ft=15,
                           fema_flood_zone="X (Shaded)", pluvial_ponding_index=62))  # 24 + 24.8 = 49
        a = evaluate_property(p)
        self.assertEqual((a.risk_scores.flood_score, a.risk_scores.wildfire_score), (49, 49))
        self.assertEqual(a.capex_mitigation_actions, [])

    def test_flood_trigger_at_50(self):
        p = prop(m=metrics(fema_flood_zone="X (Shaded)", pluvial_ponding_index=65))  # 24 + 26 = 50
        self.assertEqual(evaluate_property(p).risk_scores.flood_score, 50)
        self.assertEqual(self.codes(p), ["FL-01", "FL-02", "FL-03"])

    def test_wildfire_trigger(self):
        p = prop(m=metrics(wildfire_hazard_class="Very High", nearest_neighbor_ft=None))  # 60
        self.assertEqual(self.codes(p), ["WF-01", "WF-02"])

    def test_wildfire_trigger_boundary_via_public_function(self):
        # No label combination scores exactly 49/50, so drive the trigger directly.
        def codes(w):
            tier = friction_tier(0, w, 0)
            s = RiskScores(flood_score=0, wildfire_score=w, wind_hail_score=0, composite_risk_score=0,
                           insurance_friction_tier=tier, estimated_premium_multiplier=re_.PREMIUM_MULTIPLIER[tier])
            return [a.code for a in mitigation_actions(metrics(wildfire_hazard_class="Moderate"), building(), s, "x")]
        self.assertEqual(codes(49), [])
        self.assertEqual(codes(50), ["WF-01", "WF-02"])

    def test_sfha_floor_holds_projection(self):
        p = prop(m=metrics(fema_flood_zone="AE"))
        fl01 = evaluate_property(p).capex_mitigation_actions[0]
        self.assertTrue(fl01.underwriting_impact.startswith(
            "Modeled flood score 75 -> 75 (SFHA floor; zone unchanged); overall tier stays HIGH."))
        self.assertIn("mandatory flood insurance requirement", fl01.underwriting_impact)

    def test_sfha_not_floored_when_score_high(self):
        p = prop(m=metrics(fema_flood_zone="AE", pluvial_ponding_index=100))  # 94
        fl01 = evaluate_property(p).capex_mitigation_actions[0]
        self.assertIn("Modeled flood score 94 -> 84 (peril stays HIGH)", fl01.underwriting_impact)

    def test_wildfire_drops_but_overall_held_by_flood(self):
        p = prop(m=metrics(fema_flood_zone="AE", wildfire_hazard_class="Very High (FHSZ)", nearest_neighbor_ft=18.5))
        wf01 = next(a for a in evaluate_property(p).capex_mitigation_actions if a.code == "WF-01")
        self.assertTrue(wf01.underwriting_impact.startswith(
            "Modeled wildfire score 82 -> 72 (peril HIGH -> ELEVATED); overall tier stays HIGH."))

    def test_overall_tier_change_reported(self):
        p = prop(m=metrics(wildfire_hazard_class="Very High (FHSZ)", nearest_neighbor_ft=18.5))
        wf01 = next(a for a in evaluate_property(p).capex_mitigation_actions if a.code == "WF-01")
        self.assertIn("overall tier HIGH -> ELEVATED.", wf01.underwriting_impact)

    def test_ca_note_conditional(self):
        m = metrics(wildfire_hazard_class="Very High")
        ca = evaluate_property(prop(m=m)).capex_mitigation_actions
        tx = evaluate_property(prop(m=m, address="100 Main St, Austin, TX 78701")).capex_mitigation_actions
        self.assertEqual([a.code for a in ca], ["WF-01", "WF-02"])
        self.assertEqual([a.code for a in tx], ["WF-01", "WF-02"])
        self.assertTrue(all("Safer from Wildfires" in a.underwriting_impact for a in ca))
        self.assertTrue(all("may support" in a.underwriting_impact.lower() for a in ca))
        self.assertFalse(any("Safer from Wildfires" in a.underwriting_impact for a in tx))

    def test_ca_address_forms(self):
        m = metrics(wildfire_hazard_class="Very High")
        for addr in ["1420 N Altadena Dr, Pasadena CA 91107", "1420 N Altadena Dr, Pasadena, ca 91107",
                     "1420 N Altadena Dr, Pasadena, CA 91107-1234"]:
            with self.subTest(addr=addr):
                acts = evaluate_property(prop(m=m, address=addr)).capex_mitigation_actions
                self.assertTrue(acts and all("Safer from Wildfires" in a.underwriting_impact for a in acts))
        acts = evaluate_property(prop(m=m, address="CA 91107")).capex_mitigation_actions
        self.assertTrue(all("Safer from Wildfires" in a.underwriting_impact for a in acts))
        for addr in ["1 Ocean Dr, Miami, FL 33139", "1 Main St, Austin TX 78701", "no state here",
                     "1420 N Altadena Dr, Pasadena, CA, 91107"]:
            with self.subTest(addr=addr):
                acts = evaluate_property(prop(m=m, address=addr)).capex_mitigation_actions
                self.assertTrue(acts and not any("Safer from Wildfires" in a.underwriting_impact for a in acts))

    def test_capex_rounds_exactly_at_500_midpoints(self):
        def fl02(sqft):
            p = prop(m=metrics(fema_flood_zone="AE"), b=building(total_sqft=sqft))
            return next(a.estimated_capex_usd for a in evaluate_property(p).capex_mitigation_actions if a.code == "FL-02")
        self.assertEqual(fl02(20833.333333333332), 46000)  # 46249.999999999998 -> down
        self.assertEqual(fl02(20500), 46000)                # 45750 exactly -> half up
        self.assertEqual(fl02(20499.999), 45500)            # 45749.9985 -> down

    def test_no_sfha_note_outside_sfha(self):
        p = prop(m=metrics(fema_flood_zone="X (Shaded)", pluvial_ponding_index=100))
        self.assertFalse(any("mandatory" in a.underwriting_impact for a in evaluate_property(p).capex_mitigation_actions))

    def test_fl02_wording_without_bfe(self):
        p = prop(m=metrics(fema_flood_zone="X (Shaded)", pluvial_ponding_index=100))
        a = evaluate_property(p)
        self.assertEqual(a.risk_scores.flood_score, 64)
        fl02 = next(x for x in a.capex_mitigation_actions if x.code == "FL-02")
        self.assertIn("no BFE is available", fl02.action)
        self.assertIn("Elevation Certificate", fl02.action)

    def test_fl02_wording_with_bfe(self):
        p = prop(m=metrics(fema_flood_zone="AE", bfe_elevation_margin_ft=-1.5))
        fl02 = next(x for x in evaluate_property(p).capex_mitigation_actions if x.code == "FL-02")
        self.assertIn("above Base Flood Elevation (BFE)", fl02.action)

    def test_capex_values(self):
        p = prop(m=metrics(fema_flood_zone="AE", wildfire_hazard_class="Very High"))
        got = {a.code: a.estimated_capex_usd for a in evaluate_property(p).capex_mitigation_actions}
        # footprint 10750 sf, perimeter ~414.7 ft
        self.assertEqual(got, {"FL-01": 46500, "FL-02": 47500, "FL-03": 8000, "WF-01": 8500, "WF-02": 142000})
        self.assertTrue(all(v % 500 == 0 for v in got.values()))

    def test_max_size_does_not_overflow(self):
        p = prop(m=metrics(fema_flood_zone="VE", wildfire_hazard_class="Very High"),
                 b=building(total_sqft=20_000_000, stories=1, replacement_cost_usd=1e11))
        actions = evaluate_property(p).capex_mitigation_actions
        self.assertEqual(len(actions), 5)
        self.assertTrue(all(isinstance(a.estimated_capex_usd, int) for a in actions))


class TestValidation(unittest.TestCase):
    def test_model_input_errors_are_validation_errors(self):
        bad = [
            lambda: metrics(pluvial_ponding_index=100.1),
            lambda: metrics(historical_hail_wind_density=float("inf")),
            lambda: metrics(pluvial_ponding_index=float("nan")),
            lambda: metrics(bfe_elevation_margin_ft=float("-inf")),
            lambda: metrics(nearest_neighbor_ft=-1),
            lambda: metrics(unknown_field=1),
            lambda: building(year_built=1699),
            lambda: building(total_sqft=float("inf")),
            lambda: building(total_sqft=20_000_001),
            lambda: building(stories=0),
            lambda: building(stories=201),
            lambda: building(replacement_cost_usd=1e12),
            lambda: building(replacement_cost_usd=0),
            lambda: metrics(structure_density_100ft=float("inf")),
        ]
        for i, make in enumerate(bad):
            with self.subTest(case=i), self.assertRaises(ValidationError):
                make()

    def test_large_carried_field_accepted(self):
        p = prop(m=metrics(structure_density_100ft=1_000_001))
        a = evaluate_property(p)
        self.assertEqual(type(a).model_validate_json(a.model_dump_json()), a)

    def test_label_errors_are_risk_input_errors_at_scoring(self):
        p = prop(m=metrics(fema_flood_zone="X"))  # constructs fine
        with self.assertRaises(RiskInputError):
            evaluate_property(p)
        self.assertTrue(issubclass(RiskInputError, ValueError))

    def test_blueprint_example_as_is_is_rejected(self):
        with self.assertRaises(ValidationError):
            SpatialMetrics(**BLUEPRINT_METRICS)  # missing historical_hail_wind_density


class TestEndToEnd(unittest.TestCase):
    def test_blueprint_property(self):
        a = evaluate_property(blueprint_property())
        s = a.risk_scores
        self.assertEqual((s.flood_score, s.wildfire_score, s.wind_hail_score, s.composite_risk_score), (17, 82, 31, 67))
        self.assertEqual(s.insurance_friction_tier, "HIGH")
        self.assertEqual(s.estimated_premium_multiplier, "2.2x - 3.0x (E&S / FAIR Plan Likely)")
        self.assertEqual([x.code for x in a.capex_mitigation_actions], ["WF-01", "WF-02"])

    def test_output_shape_matches_blueprint(self):
        d = evaluate_property(blueprint_property()).model_dump()
        self.assertEqual(set(d), {"property_id", "property_name", "address", "coordinates",
                                  "building_attributes", "spatial_metrics", "risk_scores",
                                  "capex_mitigation_actions"})
        self.assertEqual(set(d["risk_scores"]), {"flood_score", "wildfire_score", "wind_hail_score",
                                                 "composite_risk_score", "insurance_friction_tier",
                                                 "estimated_premium_multiplier"})
        self.assertEqual(set(d["capex_mitigation_actions"][0]),
                         {"code", "hazard", "action", "estimated_capex_usd", "underwriting_impact"})
        self.assertEqual(set(d["building_attributes"]), {"building_type", "year_built", "stories",
                                                         "total_sqft", "replacement_cost_usd"})
        self.assertEqual(set(d["spatial_metrics"]), {
            "fema_flood_zone", "pluvial_ponding_index", "wildfire_hazard_class", "nearest_neighbor_ft",
            "fema_nri_percentile", "historical_hail_wind_density", "bfe_elevation_margin_ft",
            "structure_density_100ft"})
        sm = json.loads(evaluate_property(blueprint_property()).model_dump_json())["spatial_metrics"]
        self.assertEqual(sm["historical_hail_wind_density"], 2.0)
        self.assertIsNone(sm["bfe_elevation_margin_ft"])
        self.assertIsNone(sm["structure_density_100ft"])
        sm2 = json.loads(evaluate_property(prop(m=metrics(bfe_elevation_margin_ft=-1.5, structure_density_100ft=3.0)))
                         .model_dump_json())["spatial_metrics"]
        self.assertEqual((sm2["bfe_elevation_margin_ft"], sm2["structure_density_100ft"], sm2["nearest_neighbor_ft"]),
                         (-1.5, 3.0, None))

    def test_portfolio_json_round_trip_and_determinism(self):
        props = [blueprint_property(), prop(pid="PROP-002", m=metrics(fema_flood_zone="AE", bfe_elevation_margin_ft=-2.0))]
        r1 = evaluate_portfolio("SoCal Multifamily Acquisition Q4", props, EVALUATED_AT)
        r2 = evaluate_portfolio("SoCal Multifamily Acquisition Q4", props, EVALUATED_AT)
        self.assertEqual(r1, r2)
        self.assertEqual(r1.request_metadata.total_properties, 2)
        self.assertEqual(r1.request_metadata.evaluated_at, EVALUATED_AT)
        self.assertEqual(type(r1).model_validate_json(r1.model_dump_json()), r1)
        json.loads(r1.model_dump_json())  # plain JSON, no NaN/Infinity tokens

    def test_evaluated_at_naive_like_tzinfo_not_localized(self):
        class NoOffset(tzinfo):  # tzinfo whose utcoffset() is None -> naive per Python
            def utcoffset(self, dt): return None
            def tzname(self, dt): return None
            def dst(self, dt): return None
        ts = datetime(2026, 11, 21, 0, 0, tzinfo=NoOffset())
        r = evaluate_portfolio("P", [blueprint_property()], ts)
        self.assertEqual(r.request_metadata.evaluated_at.replace(tzinfo=None), datetime(2026, 11, 21, 0, 0))

    def test_evaluated_at_unrepresentable_utc_rejected(self):
        ts = datetime(1, 1, 1, 0, 0, tzinfo=timezone(timedelta(hours=1)))
        with self.assertRaises(RiskInputError):
            evaluate_portfolio("P", [blueprint_property()], ts)

    def test_evaluated_at_round_trip_keeps_instant(self):
        stamps = [
            datetime(2026, 11, 21, 23, 40, tzinfo=timezone(timedelta(seconds=30))),
            datetime(2026, 11, 1, 1, 30, fold=1, tzinfo=ZoneInfo("America/Los_Angeles")),  # repeated DST hour
            datetime(2026, 11, 21, 23, 40),  # naive kept as-is
        ]
        for ts in stamps:
            with self.subTest(ts=ts):
                r = evaluate_portfolio("P", [blueprint_property()], ts)
                back = type(r).model_validate_json(r.model_dump_json())
                self.assertEqual(back, r)
                got = back.request_metadata.evaluated_at
                if ts.tzinfo is None:
                    self.assertEqual(got, ts)
                else:
                    # Compare instants: PEP 495 makes fold=1 times unequal across zones by design.
                    self.assertEqual(got.timestamp(), ts.timestamp())
                    self.assertEqual(got.utcoffset(), timedelta(0))


class TestLoadedLikeBackendAdapter(unittest.TestCase):
    """backend/propshield/risk_provider.py loads this file without sys.modules registration."""

    def test_models_build_when_loaded_by_path(self):
        spec = importlib.util.spec_from_file_location("risk_engine_by_path", Path(__file__).parent / "risk_engine.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)  # deliberately NOT added to sys.modules
        m = mod.SpatialMetrics(**BLUEPRINT_METRICS, historical_hail_wind_density=2.0)
        b = mod.BuildingAttributes(building_type="Multifamily", year_built=1974, stories=2,
                                   total_sqft=21500, replacement_cost_usd=5375000)
        s = mod.compute_risk_scores(m, b)
        self.assertEqual((s.wildfire_score, s.insurance_friction_tier), (82, "HIGH"))
        self.assertEqual(len(mod.mitigation_actions(m, b, s, "x, CA 91107")), 2)


def _load_backend_models():
    path = Path(__file__).parent / "backend" / "propshield" / "models.py"
    if not path.exists():
        return None
    spec = importlib.util.spec_from_file_location("_backend_models", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


BACKEND = _load_backend_models()


@unittest.skipIf(BACKEND is None, "backend/propshield/models.py not present")
class TestBackendCompatibility(unittest.TestCase):
    """Minimal adapter mapping (status='evaluated'); the real adapter is GPT's."""

    def map_property(self, a: PropertyAssessment) -> dict:
        return {**a.model_dump(mode="json"), "status": "evaluated"}

    def test_mapped_portfolio_validates(self):
        props = [blueprint_property(), prop(pid="PROP-002", m=metrics(fema_flood_zone="AE"),
                                            b=building(replacement_cost_usd=0.01))]  # smallest-style valid cost
        r = evaluate_portfolio("SoCal Multifamily Acquisition Q4", props, EVALUATED_AT)
        self.assertTrue(any(p.capex_mitigation_actions for p in r.properties))
        payload = {
            "request_metadata": r.request_metadata.model_dump(mode="json"),
            "properties": [self.map_property(p) for p in r.properties],
        }
        BACKEND.Portfolio.model_validate(payload)
        for p in payload["properties"]:
            BACKEND.Property.model_validate(p)


if __name__ == "__main__":
    unittest.main()
