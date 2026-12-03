"""PropShield AI — RiskProvider adapter (owner: Muse).

Bridges Muse's `spatial_lookup` + Claude's `risk_engine` into the
`RiskProvider` protocol defined by GPT in `propshield.services`:

    async evaluate(coordinates, building, address="") -> {
        spatial_metrics, risk_scores, capex_mitigation_actions, provenance }

Honesty rules inherited from both sides:
  * Missing building inputs the engine needs -> ServiceError (GPT's protocol:
    "No fabricated defaults").
  * A point outside prepared layer coverage -> ServiceError carrying the
    LayerCoverageError message (GPT's analyze() records it as a warning and
    leaves the property unevaluated instead of inventing numbers).
  * Engine input rejections (pydantic ValidationError while building the
    engine's input models, RiskInputError for an unrecognized hazard label)
    -> ServiceError, so one bad property stays unscored with a warning instead
    of failing the whole batch. Anything else propagates as a real bug.
  * The property address is forwarded so the engine can add the California
    "Safer from Wildfires" note.
"""

from __future__ import annotations

import asyncio
import importlib.util
import os
from pathlib import Path
from typing import Optional

from pydantic import ValidationError

from .services import ServiceError
from .spatial import LayerCoverageError, SpatialIndex
from .spatial_layers import DEFAULT_DATA_DIR

_REQUIRED_BUILDING_FIELDS = (
    "building_type",
    "year_built",
    "stories",
    "total_sqft",
    "replacement_cost_usd",
)

_PROVENANCE_SPATIAL = (
    "PropShield spatial_lookup over FEMA NFHL, CAL FIRE FHSZ / USFS WHP, "
    "Microsoft Building Footprints, FEMA NRI, NOAA Storm Events, USGS 3DEP DEM"
)
_PROVENANCE_SAMPLE = (
    "SYNTHETIC SAMPLE LAYERS (offline demo around Pasadena) - not real FEMA / CAL FIRE / "
    "NOAA data; scores are for integration testing only"
)


def _load_risk_engine():
    """Import Claude's risk_engine.py from its known locations.

    It currently lives at the Climate project root (one level above backend/);
    also accept backend/risk_engine.py or $PROPSHIELD_RISK_ENGINE.
    """
    candidates = []
    if os.environ.get("PROPSHIELD_RISK_ENGINE"):
        candidates.append(Path(os.environ["PROPSHIELD_RISK_ENGINE"]))
    here = Path(__file__).resolve()
    candidates += [here.parent.parent.parent / "risk_engine.py", here.parent.parent / "risk_engine.py"]
    for path in candidates:
        if path.exists():
            spec = importlib.util.spec_from_file_location("risk_engine", path)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            return module
    raise ServiceError(
        "Claude risk_engine.py not found (looked at project root and backend/); "
        "scoring unavailable."
    )


class PropShieldRiskProvider:
    """GPT RiskProvider backed by the real spatial pipeline + scoring engine."""

    def __init__(self, index: SpatialIndex, engine=None, sample_data: bool = False):
        self._index = index
        self._sample_data = sample_data
        self._engine = engine  # loaded lazily on first evaluate()

    @property
    def spatial_index(self) -> SpatialIndex:
        """The loaded layers, so report exports can draw the map exhibit from them."""
        return self._index

    @classmethod
    def from_default_data_dir(cls) -> "PropShieldRiskProvider":
        """Build from $PROPSHIELD_DATA_DIR (or backend/data).

        Raises FileNotFoundError when no prepared layers exist yet, so the
        caller (main.get_risk_provider) can fall back to the unavailable
        provider and the API still boots.
        Set PROPSHIELD_USE_SAMPLE_DATA=1 to run on the synthetic sample world
        (integration testing before the real layers are downloaded).
        """
        if os.environ.get("PROPSHIELD_USE_SAMPLE_DATA") == "1":
            from .sample_data import build_sample_frames, write_sample_dem, write_sample_whp
            import tempfile

            tmp = Path(tempfile.mkdtemp(prefix="propshield-sample-"))
            index = SpatialIndex.from_frames(
                build_sample_frames(),
                dem_paths=[write_sample_dem(tmp / "dem.tif")],
                whp_path=write_sample_whp(tmp / "whp.tif"),
            )
            index.synthetic = True
            return cls(index, sample_data=True)
        data_dir = Path(DEFAULT_DATA_DIR)
        if not (data_dir / "processed" / "fema_flood.parquet").exists():
            raise FileNotFoundError(
                f"No prepared spatial layers under {data_dir}; run spatial_layers prep first."
            )
        return cls(SpatialIndex.from_data_dir(data_dir))

    async def evaluate(self, coordinates, building, address: str = "") -> dict:
        missing = [f for f in _REQUIRED_BUILDING_FIELDS if getattr(building, f, None) is None]
        if missing:
            raise ServiceError(
                "Building inputs required by the scoring engine are missing: "
                + ", ".join(missing)
            )
        if self._engine is None:
            self._engine = _load_risk_engine()
        engine = self._engine

        try:
            result = await asyncio.to_thread(
                self._index.lookup, coordinates.lat, coordinates.lng
            )
        except LayerCoverageError as exc:
            raise ServiceError(str(exc)) from exc

        try:
            metrics = engine.SpatialMetrics(**result.as_dict())
            attrs = engine.BuildingAttributes(
                building_type=building.building_type,
                year_built=building.year_built,
                stories=building.stories,
                total_sqft=building.total_sqft,
                replacement_cost_usd=building.replacement_cost_usd,
            )
        except ValidationError as exc:
            raise ServiceError(f"Scoring inputs rejected by risk_engine: {exc.error_count()} invalid field(s).") from exc
        try:
            scores = engine.compute_risk_scores(metrics, attrs)
            actions = engine.mitigation_actions(metrics, attrs, scores, address=address or "")
        except engine.RiskInputError as exc:
            raise ServiceError(f"Scoring input not recognized by risk_engine: {exc}") from exc
        return {
            "spatial_metrics": result.as_dict(),
            "risk_scores": scores.model_dump(),
            "capex_mitigation_actions": [a.model_dump() for a in actions],
            "provenance": {
                "spatial": _PROVENANCE_SAMPLE if self._sample_data else _PROVENANCE_SPATIAL,
                "layers": ", ".join(result.provenance.get("layers", [])),
                # Signed with the assessment; the report map is drawn only from this revision.
                "layer_revision": self._index.revision,
                "scoring": "Claude risk_engine.py deterministic rules (no LLM)",
            },
        }
