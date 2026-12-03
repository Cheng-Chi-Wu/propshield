import asyncio
import os
from datetime import datetime, timezone
from typing import Literal
from fastapi import Depends, FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response
from .attestation import sign, verify
from .models import Metadata, Portfolio
from .services import CensusGeocoder, UnavailableRiskProvider, MAX_BYTES, parse_csv, analyze
from .reports import docx_report, pdf_report

# Request-body caps, enforced while the body streams in, i.e. before FastAPI
# parses multipart (which spools the whole upload to disk first) or JSON.
MULTIPART_OVERHEAD = 64 * 1024  # boundaries, part headers, portfolio_name
BODY_LIMITS = {
    '/api/analyze-portfolio': MAX_BYTES + MULTIPART_OVERHEAD,
    '/api/export-dd-report': 4 * 1024 * 1024,  # 500 assessed properties fit in ~1 MB
}


class _BodyTooLarge(Exception):
    pass


class BodyLimitMiddleware:
    def __init__(self, app, limits):
        self.app = app
        self.limits = limits

    async def __call__(self, scope, receive, send):
        limit = self.limits.get(scope.get('path')) if scope['type'] == 'http' else None
        if limit is None:
            return await self.app(scope, receive, send)
        declared = dict(scope.get('headers') or []).get(b'content-length')
        if declared is not None and declared.isdigit() and int(declared) > limit:
            return await self._reject(send, limit)
        seen = 0
        started = False
        rejected = False

        async def limited_receive():
            nonlocal seen, rejected
            message = await receive()
            if message['type'] == 'http.request':
                seen += len(message.get('body', b''))
                if seen > limit:
                    # Answer 413 now: FastAPI turns errors raised while it parses
                    # a form into its own 400, which tracking_send then drops.
                    if not started and not rejected:
                        rejected = True
                        await self._reject(send, limit)
                    raise _BodyTooLarge()
            return message

        async def tracking_send(message):
            nonlocal started
            if rejected:
                return
            if message['type'] == 'http.response.start':
                started = True
            await send(message)

        try:
            await self.app(scope, limited_receive, tracking_send)
        except _BodyTooLarge:
            if not rejected:
                raise

    @staticmethod
    async def _reject(send, limit):
        body = ('{"detail":"Request body exceeds %d bytes"}' % limit).encode()
        await send({'type': 'http.response.start', 'status': 413,
                    'headers': [(b'content-type', b'application/json'),
                                (b'content-length', str(len(body)).encode())]})
        await send({'type': 'http.response.body', 'body': body})


app = FastAPI(title='PropShield AI Backend', version='0.1.0')
app.add_middleware(BodyLimitMiddleware, limits=BODY_LIMITS)
# Gemini's Next.js workstation calls this API from the browser (default http://localhost:3000).
app.add_middleware(
    CORSMiddleware,
    allow_origins=os.environ.get('PROPSHIELD_CORS_ORIGINS', 'http://localhost:3000,http://127.0.0.1:3000').split(','),
    allow_methods=['GET', 'POST'],
    allow_headers=['*'],
)

def get_geocoder():
    return CensusGeocoder()

_risk_provider = None

def get_risk_provider():
    # Wired by Muse: real spatial_lookup + risk_engine when prepared layers
    # exist (or PROPSHIELD_USE_SAMPLE_DATA=1); otherwise stay unavailable.
    global _risk_provider
    if _risk_provider is None:
        try:
            from .risk_provider import PropShieldRiskProvider
            _risk_provider = PropShieldRiskProvider.from_default_data_dir()
        except Exception:
            _risk_provider = UnavailableRiskProvider()
    return _risk_provider

@app.get('/health')
def health():
    configured = not isinstance(get_risk_provider(), UnavailableRiskProvider)
    return {'status': 'ok', 'assessment_provider': 'propshield' if configured else 'not_configured'}

@app.post('/api/analyze-portfolio', response_model=Portfolio)
async def analyze_portfolio(file: UploadFile = File(...),
                            portfolio_name: str = Form('Acquisition Portfolio', min_length=1, max_length=200),
                            geocoder=Depends(get_geocoder), provider=Depends(get_risk_provider)):
    try:
        raw = await file.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            raise HTTPException(413, 'CSV exceeds 2 MiB')
        try:
            properties = parse_csv(raw)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        results = [sign(p) for p in await analyze(properties, geocoder, provider)]
        return Portfolio(request_metadata=Metadata(portfolio_name=portfolio_name,
                         evaluated_at=datetime.now(timezone.utc), total_properties=len(results)), properties=results)
    finally:
        await file.close()

# At most two report renders at once; further export requests wait their turn.
_export_slots = asyncio.Semaphore(2)

@app.post('/api/export-dd-report')
async def export_report(portfolio: Portfolio, format: Literal['docx', 'pdf'] = 'docx',
                        provider=Depends(get_risk_provider)):
    unverified = [p.property_id for p in portfolio.properties if not verify(p)]
    if unverified:
        raise HTTPException(403, 'Not issued by this server (edited, or analysed before a server '
                            'restart): %s. Re-run the analysis, then export.' % ', '.join(unverified[:10]))
    renderer = docx_report if format == 'docx' else pdf_report
    index = getattr(provider, 'spatial_index', None)

    def render():
        maps = None
        if index is not None:
            # Imported here: the map needs the spatial stack (shapely/geopandas), which the
            # API-only install does not have. Drawn from the server's own layers at the signed coordinates.
            from .report_map import build_maps
            maps = build_maps(index, portfolio.properties)
        return renderer(portfolio, maps)

    async with _export_slots:  # bound concurrent CPU-heavy renders (maps + PDF layout)
        data = await run_in_threadpool(render)
    media = 'application/vnd.openxmlformats-officedocument.wordprocessingml.document' if format == 'docx' else 'application/pdf'
    return Response(data, media_type=media, headers={
        'Content-Disposition': 'attachment; filename="propshield-dd-report.%s"' % format})
