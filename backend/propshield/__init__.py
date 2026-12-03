"""PropShield AI backend package.

Owner map (blueprint section 5):
  * propshield.spatial         — Muse: spatial_lookup(lat, lng)
  * propshield.spatial_layers  — Muse: layer registry + prep pipeline
  * propshield.risk_provider   — Muse: adapter into GPT's RiskProvider protocol
  * propshield.main / models / services / reports — GPT: FastAPI + DD reports
  * risk_engine (sibling module, owned by Claude): deterministic scoring

The spatial imports are defensive: the API app must still boot on a machine
without the GIS stack installed (it then serves with the risk provider
unavailable instead of crashing on import).
"""

try:
    from .spatial import LayerCoverageError, SpatialIndex, SpatialLookupResult, spatial_lookup

    __all__ = [
        "LayerCoverageError",
        "SpatialIndex",
        "SpatialLookupResult",
        "spatial_lookup",
    ]
except ImportError:  # GIS dependencies not installed yet
    __all__ = []
