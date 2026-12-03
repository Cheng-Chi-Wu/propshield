"""Regenerate examples without live external data or fabricated risk scores."""
import json
from pathlib import Path
from fastapi.testclient import TestClient
from propshield.main import app
from propshield.models import Portfolio

root = Path(__file__).parent
(root / 'schema.json').write_text(json.dumps(Portfolio.model_json_schema(), indent=2))
with TestClient(app) as client:
    response = client.post('/api/analyze-portfolio',
        files={'file': ('portfolio.csv', (root/'examples/portfolio.csv').read_bytes(), 'text/csv')})
    response.raise_for_status()
    payload = response.json()
    (root/'examples/analysis.json').write_text(json.dumps(payload, indent=2))
    for fmt in ['pdf', 'docx']:
        result = client.post('/api/export-dd-report?format='+fmt, json=payload)
        result.raise_for_status()
        (root/('examples/report.'+fmt)).write_bytes(result.content)
