from datetime import datetime
from typing import Dict, List, Literal, Optional, Union
from typing_extensions import Annotated
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

# Bounds on free text so an export request cannot make the PDF/DOCX renderer
# lay out megabytes of text (requests are also capped in bytes in main.py).
Text = Annotated[str, StringConstraints(max_length=2000)]
ShortText = Annotated[str, StringConstraints(max_length=100)]
MetricValue = Union[None, bool, float, Annotated[str, StringConstraints(max_length=500)]]

class Model(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)

class Coordinates(Model):
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)

class Building(Model):
    building_type: Literal['Multifamily', 'Warehouse', 'Retail'] = 'Multifamily'
    year_built: Optional[int] = Field(default=None, ge=1700, le=2100)
    stories: Optional[int] = Field(default=None, ge=1)
    total_sqft: Optional[float] = Field(default=None, gt=0)
    replacement_cost_usd: Optional[float] = Field(default=None, gt=0)

class Scores(Model):
    flood_score: float = Field(ge=0, le=100)
    wildfire_score: float = Field(ge=0, le=100)
    wind_hail_score: float = Field(ge=0, le=100)
    composite_risk_score: float = Field(ge=0, le=100)
    insurance_friction_tier: Literal['LOW', 'ELEVATED', 'HIGH']
    estimated_premium_multiplier: Optional[str] = None

    @model_validator(mode='after')
    def check_tier(self):
        peak = max(self.flood_score, self.wildfire_score, self.wind_hail_score)
        expected = 'HIGH' if peak >= 75 else 'ELEVATED' if peak >= 45 else 'LOW'
        if self.insurance_friction_tier != expected:
            raise ValueError('Insurance tier does not agree with the blueprint thresholds')
        return self

class Action(Model):
    code: ShortText
    hazard: ShortText
    action: Text
    estimated_capex_usd: Optional[float] = Field(default=None, ge=0)
    underwriting_impact: Optional[Text] = None

class Attestation(Model):
    # Issued by the API (see attestation.py); export renders only verified properties.
    issued_at: str = Field(max_length=40)
    signature: str = Field(pattern=r'^[0-9a-f]{64}$')

class Property(Model):
    property_id: str = Field(min_length=1, max_length=100)
    property_name: str = Field(min_length=1, max_length=200)
    address: str = Field(min_length=1, max_length=500)
    coordinates: Optional[Coordinates] = None
    building_attributes: Building = Field(default_factory=Building)
    spatial_metrics: Dict[ShortText, MetricValue] = Field(default_factory=dict, max_length=50)
    risk_scores: Optional[Scores] = None
    capex_mitigation_actions: List[Action] = Field(default_factory=list, max_length=20)
    status: Literal['evaluated', 'pending_data', 'error'] = 'pending_data'
    warnings: List[Text] = Field(default_factory=list, max_length=50)
    provenance: Dict[ShortText, Text] = Field(default_factory=dict, max_length=50)
    attestation: Optional[Attestation] = None

    @model_validator(mode='after')
    def check_status(self):
        if self.status == 'evaluated' and (self.risk_scores is None or self.coordinates is None):
            raise ValueError('Evaluated properties require coordinates and scores')
        if self.status != 'evaluated' and self.risk_scores is not None:
            raise ValueError('Incomplete properties cannot carry evaluated scores')
        return self

class Metadata(Model):
    portfolio_name: str = Field(min_length=1, max_length=200)
    evaluated_at: datetime
    total_properties: int = Field(ge=1, le=500)

class Portfolio(Model):
    request_metadata: Metadata
    properties: List[Property] = Field(min_length=1, max_length=500)

    @model_validator(mode='after')
    def check_count(self):
        if self.request_metadata.total_properties != len(self.properties):
            raise ValueError('total_properties must match the property count')
        ids = [p.property_id for p in self.properties]
        if len(ids) != len(set(ids)):
            raise ValueError('Duplicate property IDs')
        return self
