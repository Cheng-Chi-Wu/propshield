export interface RequestMetadata {
  portfolio_name: string;
  evaluated_at: string;
  total_properties: number;
}
export interface Coordinates { lat: number; lng: number; }
export interface BuildingAttributes {
  building_type: 'Multifamily' | 'Warehouse' | 'Retail' | 'Industrial' | string;
  year_built: number;
  stories: number;
  total_sqft: number;
  replacement_cost_usd: number;
}
export interface SpatialMetrics {
  fema_flood_zone: string;
  bfe_elevation_margin_ft?: number | null;
  pluvial_ponding_index: number;
  wildfire_hazard_class: string;
  nearest_neighbor_ft: number | null; // null = no neighbor within search radius
  structure_density_100ft?: number | null;
  historical_hail_wind_density?: number;
  fema_nri_percentile: number;
}
export type InsuranceFrictionTier = 'LOW' | 'ELEVATED' | 'HIGH';
export interface RiskScores {
  flood_score: number;
  wildfire_score: number;
  wind_hail_score: number;
  composite_risk_score: number;
  insurance_friction_tier: InsuranceFrictionTier;
  estimated_premium_multiplier: string;
}
export interface CapexMitigationAction {
  code: string;
  hazard: 'Flood' | 'Wildfire' | 'Wind/Hail' | string;
  action: string;
  estimated_capex_usd: number;
  underwriting_impact: string;
}
export interface PropertyAssessment {
  property_id: string;
  property_name: string;
  address: string;
  coordinates: Coordinates;
  building_attributes: BuildingAttributes;
  spatial_metrics: SpatialMetrics;
  /** null when the backend could not assess the property (status !== 'evaluated'). */
  risk_scores: RiskScores | null;
  capex_mitigation_actions: CapexMitigationAction[];
  /** Backend-only fields (GPT FastAPI). Absent in the built-in demo data. */
  status?: 'evaluated' | 'pending_data' | 'error';
  warnings?: string[];
  provenance?: Record<string, string>;
  /** Server signature; export is accepted only for unedited, server-issued results. */
  attestation?: { issued_at: string; signature: string };
}
export interface PortfolioAnalysisResponse {
  request_metadata: RequestMetadata;
  properties: PropertyAssessment[];
}
export interface GisLayerVisibility {
  femaFlood: boolean;
  wildfireFhsz: boolean;
  buildingFootprints: boolean;
}
