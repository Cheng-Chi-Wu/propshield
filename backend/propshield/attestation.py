"""Server-issued signatures for assessed properties.

`/api/export-dd-report` renders whatever property JSON it receives into a
branded PDF/DOCX appendix. Without a check, a caller could post hand-written
scores and get an official-looking report. Every property returned by
`/api/analyze-portfolio` therefore carries an HMAC-SHA256 attestation over its
full content; the export endpoint renders only properties whose attestation
verifies, so any edited score, status, warning or provenance is rejected.

Key: `PROPSHIELD_REPORT_KEY` (set it to keep attestations valid across
restarts or between workers). Without it a random per-process key is used, so
analyses issued before a restart must be re-run before export.
"""

import hashlib
import hmac
import json
import os
import secrets
from datetime import datetime, timezone

from .models import Attestation, Property

_ENV_KEY = os.environ.get('PROPSHIELD_REPORT_KEY')
_KEY = _ENV_KEY.encode('utf-8') if _ENV_KEY else secrets.token_bytes(32)


def _canon(value):
    """JSON-stable form: numbers as floats, so 30 and 30.0 sign the same.

    The browser re-serialises the analysis (JavaScript writes 30.0 as 30), and
    free-form `spatial_metrics` values keep whatever type arrives.
    """
    if value is None or isinstance(value, (bool, str)):
        return value
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, dict):
        return {k: _canon(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_canon(v) for v in value]
    raise TypeError('Unsupported value in property: %r' % type(value))


def _digest(prop: Property, issued_at: str) -> str:
    body = _canon(prop.model_dump(mode='json', exclude={'attestation'}))
    payload = json.dumps({'issued_at': issued_at, 'property': body}, sort_keys=True,
                         separators=(',', ':'), ensure_ascii=False, allow_nan=False)
    return hmac.new(_KEY, payload.encode('utf-8'), hashlib.sha256).hexdigest()


def sign(prop: Property) -> Property:
    issued_at = datetime.now(timezone.utc).isoformat(timespec='seconds')
    return prop.model_copy(update={
        'attestation': Attestation(issued_at=issued_at, signature=_digest(prop, issued_at))})


def verify(prop: Property) -> bool:
    if prop.attestation is None:
        return False
    expected = _digest(prop, prop.attestation.issued_at)
    return hmac.compare_digest(expected, prop.attestation.signature)
