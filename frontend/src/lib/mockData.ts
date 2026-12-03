import { PortfolioAnalysisResponse } from '@/types/propshield';

// Built-in demo shown before any upload. The inputs are illustrative (not live
// spatial lookups), but every score, tier, premium band and mitigation action
// below is real risk_engine.py output for those inputs, so the wording matches
// the engine and the Chinese translation in engineText.ts applies to it.
export const MOCK_PORTFOLIO_DATA: PortfolioAnalysisResponse = {
  request_metadata: {
    portfolio_name: 'SoCal Multifamily & CRE Acquisition Q4',
    evaluated_at: '2026-11-21T23:40:00Z',
    total_properties: 5,
  },
  properties: [
    {
      "property_id": "PROP-001",
      "property_name": "Oakwood 24-Unit Apartments",
      "address": "1420 N Altadena Dr, Pasadena, CA 91107",
      "coordinates": {
        "lat": 34.1706,
        "lng": -118.1318
      },
      "building_attributes": {
        "building_type": "Multifamily",
        "year_built": 1974,
        "stories": 2,
        "total_sqft": 21500.0,
        "replacement_cost_usd": 5375000.0
      },
      "spatial_metrics": {
        "fema_flood_zone": "X (Unshaded)",
        "pluvial_ponding_index": 28.4,
        "wildfire_hazard_class": "Very High (FHSZ)",
        "nearest_neighbor_ft": 18.5,
        "historical_hail_wind_density": 12.0,
        "fema_nri_percentile": 84.2,
        "bfe_elevation_margin_ft": null,
        "structure_density_100ft": 7.0
      },
      "risk_scores": {
        "flood_score": 17,
        "wildfire_score": 82,
        "wind_hail_score": 36,
        "composite_risk_score": 67,
        "insurance_friction_tier": "HIGH",
        "estimated_premium_multiplier": "2.2x - 3.0x (E&S / FAIR Plan Likely)"
      },
      "capex_mitigation_actions": [
        {
          "code": "WF-01",
          "hazard": "Wildfire",
          "action": "Install 1/8-inch metal mesh ember-resistant attic/crawlspace vents and clear 0-5ft non-combustible zone.",
          "estimated_capex_usd": 8500,
          "underwriting_impact": "Modeled wildfire score 82 -> 72 (peril HIGH -> ELEVATED); overall tier HIGH -> ELEVATED. May support a California Safer from Wildfires discount once work is completed, verified, and the insurer's program applies."
        },
        {
          "code": "WF-02",
          "hazard": "Wildfire",
          "action": "Upgrade to a Class A fire-rated roof assembly.",
          "estimated_capex_usd": 142000,
          "underwriting_impact": "Modeled wildfire score 82 -> 70 (peril HIGH -> ELEVATED); overall tier HIGH -> ELEVATED. May support a California Safer from Wildfires discount once work is completed, verified, and the insurer's program applies."
        }
      ]
    },
    {
      "property_id": "PROP-002",
      "property_name": "Harbor Logistics Warehouse B",
      "address": "2150 E Sepulveda Blvd, Long Beach, CA 90810",
      "coordinates": {
        "lat": 33.8091,
        "lng": -118.2153
      },
      "building_attributes": {
        "building_type": "Warehouse",
        "year_built": 1998,
        "stories": 1,
        "total_sqft": 42000.0,
        "replacement_cost_usd": 8400000.0
      },
      "spatial_metrics": {
        "fema_flood_zone": "X (Shaded)",
        "pluvial_ponding_index": 64.0,
        "wildfire_hazard_class": "Non-burnable",
        "nearest_neighbor_ft": 65.0,
        "historical_hail_wind_density": 10.0,
        "fema_nri_percentile": 61.5,
        "bfe_elevation_margin_ft": null,
        "structure_density_100ft": 2.0
      },
      "risk_scores": {
        "flood_score": 50,
        "wildfire_score": 0,
        "wind_hail_score": 23,
        "composite_risk_score": 40,
        "insurance_friction_tier": "ELEVATED",
        "estimated_premium_multiplier": "1.5x - 2.5x (Standard Market, Higher Deductible)"
      },
      "capex_mitigation_actions": [
        {
          "code": "FL-01",
          "hazard": "Flood",
          "action": "Install deployable flood barriers at ground-floor entrances, loading doors and garage openings.",
          "estimated_capex_usd": 92000,
          "underwriting_impact": "Modeled flood score 50 -> 40 (peril ELEVATED -> LOW); overall tier ELEVATED -> LOW."
        },
        {
          "code": "FL-02",
          "hazard": "Flood",
          "action": "Elevate MEP equipment (electrical panels, HVAC, water heaters) at least 1 ft above the design flood elevation; no BFE is available, so first establish it via an Elevation Certificate or site survey.",
          "estimated_capex_usd": 78000,
          "underwriting_impact": "Modeled flood score 50 -> 42 (peril ELEVATED -> LOW); overall tier ELEVATED -> LOW."
        },
        {
          "code": "FL-03",
          "hazard": "Flood",
          "action": "Add automatic sump pumps with battery backup and backflow valves for any below-grade space.",
          "estimated_capex_usd": 14500,
          "underwriting_impact": "Modeled flood score 50 -> 46 (peril stays ELEVATED); overall tier stays ELEVATED."
        }
      ]
    },
    {
      "property_id": "PROP-003",
      "property_name": "Pacific Coast Retail Plaza",
      "address": "22917 Pacific Coast Hwy, Malibu, CA 90265",
      "coordinates": {
        "lat": 34.0369,
        "lng": -118.6775
      },
      "building_attributes": {
        "building_type": "Retail",
        "year_built": 1982,
        "stories": 2,
        "total_sqft": 16800.0,
        "replacement_cost_usd": 6720000.0
      },
      "spatial_metrics": {
        "fema_flood_zone": "VE",
        "pluvial_ponding_index": 51.2,
        "wildfire_hazard_class": "Very High (FHSZ)",
        "nearest_neighbor_ft": 14.0,
        "historical_hail_wind_density": 18.0,
        "fema_nri_percentile": 93.8,
        "bfe_elevation_margin_ft": -2.0,
        "structure_density_100ft": 6.0
      },
      "risk_scores": {
        "flood_score": 85,
        "wildfire_score": 100,
        "wind_hail_score": 34,
        "composite_risk_score": 89,
        "insurance_friction_tier": "HIGH",
        "estimated_premium_multiplier": "2.2x - 3.0x (E&S / FAIR Plan Likely)"
      },
      "capex_mitigation_actions": [
        {
          "code": "FL-01",
          "hazard": "Flood",
          "action": "Install deployable flood barriers at ground-floor entrances, loading doors and garage openings.",
          "estimated_capex_usd": 41000,
          "underwriting_impact": "Modeled flood score 85 -> 85 (SFHA floor; zone unchanged); overall tier stays HIGH. If the loan carries a mandatory flood insurance requirement, mitigation does not remove it; verified floodproofing may reduce flood premium subject to insurer criteria."
        },
        {
          "code": "FL-02",
          "hazard": "Flood",
          "action": "Elevate MEP equipment (electrical panels, HVAC, water heaters) at least 1 ft above Base Flood Elevation (BFE).",
          "estimated_capex_usd": 40000,
          "underwriting_impact": "Modeled flood score 85 -> 85 (SFHA floor; zone unchanged); overall tier stays HIGH. If the loan carries a mandatory flood insurance requirement, mitigation does not remove it; verified floodproofing may reduce flood premium subject to insurer criteria."
        },
        {
          "code": "FL-03",
          "hazard": "Flood",
          "action": "Add automatic sump pumps with battery backup and backflow valves for any below-grade space.",
          "estimated_capex_usd": 7500,
          "underwriting_impact": "Modeled flood score 85 -> 85 (SFHA floor; zone unchanged); overall tier stays HIGH. If the loan carries a mandatory flood insurance requirement, mitigation does not remove it; verified floodproofing may reduce flood premium subject to insurer criteria."
        },
        {
          "code": "WF-01",
          "hazard": "Wildfire",
          "action": "Install 1/8-inch metal mesh ember-resistant attic/crawlspace vents and clear 0-5ft non-combustible zone.",
          "estimated_capex_usd": 7000,
          "underwriting_impact": "Modeled wildfire score 100 -> 90 (peril stays HIGH); overall tier stays HIGH. May support a California Safer from Wildfires discount once work is completed, verified, and the insurer's program applies."
        },
        {
          "code": "WF-02",
          "hazard": "Wildfire",
          "action": "Upgrade to a Class A fire-rated roof assembly.",
          "estimated_capex_usd": 111000,
          "underwriting_impact": "Modeled wildfire score 100 -> 88 (peril stays HIGH); overall tier stays HIGH. May support a California Safer from Wildfires discount once work is completed, verified, and the insurer's program applies."
        }
      ]
    },
    {
      "property_id": "PROP-004",
      "property_name": "Koreatown Courtyard 18-Unit",
      "address": "620 S Berendo St, Los Angeles, CA 90005",
      "coordinates": {
        "lat": 34.0623,
        "lng": -118.2937
      },
      "building_attributes": {
        "building_type": "Multifamily",
        "year_built": 2006,
        "stories": 3,
        "total_sqft": 18400.0,
        "replacement_cost_usd": 5900000.0
      },
      "spatial_metrics": {
        "fema_flood_zone": "X (Unshaded)",
        "pluvial_ponding_index": 19.5,
        "wildfire_hazard_class": "Non-burnable",
        "nearest_neighbor_ft": 22.0,
        "historical_hail_wind_density": 8.0,
        "fema_nri_percentile": 48.0,
        "bfe_elevation_margin_ft": null,
        "structure_density_100ft": 9.0
      },
      "risk_scores": {
        "flood_score": 14,
        "wildfire_score": 0,
        "wind_hail_score": 14,
        "composite_risk_score": 12,
        "insurance_friction_tier": "LOW",
        "estimated_premium_multiplier": "1.0x - 1.2x (Standard Market)"
      },
      "capex_mitigation_actions": []
    },
    {
      "property_id": "PROP-005",
      "property_name": "Mission Valley Garden 32-Unit",
      "address": "1550 Camino De La Reina, San Diego, CA 92108",
      "coordinates": {
        "lat": 32.7664,
        "lng": -117.1489
      },
      "building_attributes": {
        "building_type": "Multifamily",
        "year_built": 1988,
        "stories": 3,
        "total_sqft": 29600.0,
        "replacement_cost_usd": 8880000.0
      },
      "spatial_metrics": {
        "fema_flood_zone": "X (Shaded)",
        "pluvial_ponding_index": 58.6,
        "wildfire_hazard_class": "Moderate",
        "nearest_neighbor_ft": 38.0,
        "historical_hail_wind_density": 9.0,
        "fema_nri_percentile": 71.4,
        "bfe_elevation_margin_ft": null,
        "structure_density_100ft": 4.0
      },
      "risk_scores": {
        "flood_score": 47,
        "wildfire_score": 27,
        "wind_hail_score": 30,
        "composite_risk_score": 42,
        "insurance_friction_tier": "ELEVATED",
        "estimated_premium_multiplier": "1.5x - 2.5x (Standard Market, Higher Deductible)"
      },
      "capex_mitigation_actions": []
    }
  ],
};
