import io
import re
from zipfile import ZipFile
import httpx
import pytest
from fastapi.testclient import TestClient
from propshield.main import app, get_geocoder, get_risk_provider
from propshield.models import Coordinates
from propshield.services import CensusGeocoder, ServiceError

client = TestClient(app)
CSV = b'property_id,address,lat,lng\np1,Example address,34,-118\n'

@pytest.fixture(autouse=True)
def reset():
    app.dependency_overrides.clear()
    yield
    app.dependency_overrides.clear()

def upload(data=CSV):
    return client.post('/api/analyze-portfolio', files={'file': ('p.csv', data, 'text/csv')})

def test_pending_and_exports():
    r = upload()
    assert r.status_code == 200
    p = r.json()['properties'][0]
    assert p['status'] == 'pending_data' and p['risk_scores'] is None
    assert p['warnings']
    for fmt in ('pdf', 'docx'):
        out = client.post('/api/export-dd-report?format='+fmt, json=r.json())
        assert out.status_code == 200
        if fmt == 'pdf':
            assert out.content.startswith(b'%PDF')
        else:
            xml = ZipFile(io.BytesIO(out.content)).read('word/document.xml')
            assert b'NOT AVAILABLE' in xml and b'Map exhibit' in xml

@pytest.mark.parametrize('csv', [b'foo\na\n', b'address,lat,lng\na,34,\n',
    b'address,lat,lng\na,100,-118\n', b'address\n', b'address,address\na,a\n',
    b'property_id,address\na,a\na,b\n', b'address\na,b\n', b'address\n\xff'])
def test_invalid_csv(csv):
    assert upload(csv).status_code == 422

def test_limits():
    assert upload(b'x' * (2*1024*1024+1)).status_code == 413
    assert upload(b'address\n'+b'a\n'*501).status_code == 422

def test_geocoding_partial_failure():
    class Geocoder:
        async def lookup(self, address):
            if address == 'bad':
                raise ServiceError('No match')
            return Coordinates(lat=34, lng=-118)
    app.dependency_overrides[get_geocoder] = lambda: Geocoder()
    data = upload(b'address\ngood\nbad\n').json()
    assert [p['status'] for p in data['properties']] == ['pending_data', 'error']

@pytest.mark.parametrize('score,tier', [(44, 'LOW'), (45, 'ELEVATED'), (74, 'ELEVATED'), (75, 'HIGH')])
def test_provider_integration(score, tier):
    class Provider:
        async def evaluate(self, coordinates, building, address=''):
            return {'spatial_metrics': {'fema_flood_zone': 'X'},
                    'risk_scores': dict(flood_score=score, wildfire_score=10, wind_hail_score=10,
                        composite_risk_score=score, insurance_friction_tier=tier),
                    'capex_mitigation_actions': [dict(code='TEST', hazard='Flood', action='Test fixture action')],
                    'provenance': {'risk_engine': 'TEST FIXTURE ONLY'}}
    app.dependency_overrides[get_risk_provider] = lambda: Provider()
    data = upload().json()
    assert data['properties'][0]['status'] == 'evaluated'
    for fmt in ('pdf', 'docx'):
        assert client.post('/api/export-dd-report?format='+fmt, json=data).status_code == 200

def test_export_rejects_inconsistent_data():
    data = upload().json()
    data['request_metadata']['total_properties'] = 2
    assert client.post('/api/export-dd-report', json=data).status_code == 422
    data = upload().json()
    data['properties'][0]['status'] = 'evaluated'
    assert client.post('/api/export-dd-report', json=data).status_code == 422


@pytest.mark.parametrize('kind', ['unique', 'none', 'multiple', 'malformed', 'unavailable'])
def test_census_response_handling(monkeypatch, kind):
    import asyncio
    import propshield.services as services
    def handler(request):
        assert request.url.params['benchmark'] == 'Public_AR_Current'
        assert request.url.params['address'] == 'Example address'
        if kind == 'unavailable':
            return httpx.Response(503)
        if kind == 'malformed':
            return httpx.Response(200, json={'invalid': True})
        match = {'coordinates': {'x': -118, 'y': 34}}
        matches = [match] if kind == 'unique' else [] if kind == 'none' else [match, match]
        return httpx.Response(200, json={'result': {'addressMatches': matches}})
    original = httpx.AsyncClient
    monkeypatch.setattr(services.httpx, 'AsyncClient',
        lambda **kwargs: original(transport=httpx.MockTransport(handler), **kwargs))
    if kind == 'unique':
        result = asyncio.run(CensusGeocoder().lookup('Example address'))
        assert result.lat == 34 and result.lng == -118
    else:
        with pytest.raises(ServiceError):
            asyncio.run(CensusGeocoder().lookup('Example address'))


# --- Export integrity and request-size limits (2026-11-30) -----------------

def _evaluated_portfolio():
    class Provider:
        async def evaluate(self, coordinates, building, address=''):
            return {'spatial_metrics': {'fema_flood_zone': 'X', 'pluvial_ponding_index': 30.0},
                    'risk_scores': dict(flood_score=30, wildfire_score=10, wind_hail_score=10,
                        composite_risk_score=24, insurance_friction_tier='LOW'),
                    'capex_mitigation_actions': [],
                    'provenance': {'risk_engine': 'TEST FIXTURE ONLY'}}
    app.dependency_overrides[get_risk_provider] = lambda: Provider()
    return upload().json()

def test_analysis_properties_are_signed_and_export():
    data = _evaluated_portfolio()
    att = data['properties'][0]['attestation']
    assert len(att['signature']) == 64 and att['issued_at']
    assert client.post('/api/export-dd-report?format=pdf', json=data).status_code == 200

def test_export_rejects_edited_scores():
    data = _evaluated_portfolio()
    data['properties'][0]['risk_scores']['flood_score'] = 10  # still schema-valid (LOW)
    r = client.post('/api/export-dd-report?format=pdf', json=data)
    assert r.status_code == 403 and 'p1' in r.json()['detail']

def test_export_rejects_edited_warnings_and_missing_attestation():
    data = _evaluated_portfolio()
    data['properties'][0]['provenance']['risk_engine'] = 'Official insurer model'
    assert client.post('/api/export-dd-report', json=data).status_code == 403
    data = _evaluated_portfolio()
    del data['properties'][0]['attestation']
    assert client.post('/api/export-dd-report', json=data).status_code == 403

def test_signature_survives_browser_number_formatting():
    # JavaScript's JSON.stringify writes 30.0 as 30; that must not break export.
    import json
    data = _evaluated_portfolio()
    text = json.dumps(data).replace('"flood_score": 30.0', '"flood_score": 30') \
                           .replace('"pluvial_ponding_index": 30.0', '"pluvial_ponding_index": 30')
    assert '"flood_score": 30,' in text
    r = client.post('/api/export-dd-report', content=text, headers={'content-type': 'application/json'})
    assert r.status_code == 200

def test_single_property_export_from_portfolio():
    # The workstation exports one property with its own metadata wrapper.
    data = _evaluated_portfolio()
    one = {'request_metadata': {**data['request_metadata'], 'total_properties': 1},
           'properties': data['properties'][:1]}
    assert client.post('/api/export-dd-report?format=docx', json=one).status_code == 200

def test_upload_over_limit_rejected_without_content_length():
    def chunks():
        boundary = b'--b\r\nContent-Disposition: form-data; name="file"; filename="p.csv"\r\n\r\n'
        yield boundary
        for _ in range(3):
            yield b'x' * (1024 * 1024)
        yield b'\r\n--b--\r\n'
    r = client.post('/api/analyze-portfolio', content=chunks(),
                    headers={'content-type': 'multipart/form-data; boundary=b'})
    assert r.status_code == 413

def test_export_body_over_limit_rejected():
    from propshield.main import BODY_LIMITS
    big = b'{"x":"' + b'a' * BODY_LIMITS['/api/export-dd-report'] + b'"}'
    r = client.post('/api/export-dd-report', content=big, headers={'content-type': 'application/json'})
    assert r.status_code == 413

def test_export_rejects_unbounded_text():
    data = _evaluated_portfolio()
    data['properties'][0]['warnings'] = ['w' * 2001]
    assert client.post('/api/export-dd-report', json=data).status_code == 422
    data = _evaluated_portfolio()
    data['properties'][0]['warnings'] = ['w'] * 51
    assert client.post('/api/export-dd-report', json=data).status_code == 422

def test_docx_strips_xml_invalid_characters():
    csv = b'property_id,property_name,address,lat,lng\np1,Bad\x01Name,Addr\x0bess,34,-118\n'
    data = upload(csv).json()
    assert data['properties'][0]['property_name'] == 'Bad\x01Name'
    out = client.post('/api/export-dd-report?format=docx', json=data)
    assert out.status_code == 200
    assert b'BadName' in ZipFile(io.BytesIO(out.content)).read('word/document.xml')

def _report_portfolio(name='Plain name', metrics=None):
    from propshield.models import Portfolio
    data = _evaluated_portfolio()
    prop = data['properties'][0]
    prop['property_name'] = name
    if metrics is not None:
        prop['spatial_metrics'] = metrics
    return Portfolio.model_validate(data)

def test_report_rounds_float_metrics():
    from propshield.reports import sections
    lines = [l for _, ls in sections(_report_portfolio(metrics={
        'nearest_neighbor_ft': 25.258652546519553, 'fema_nri_percentile': 92.0, 'in_sfha': True})) for l in ls]
    assert 'Metric - nearest_neighbor_ft: 25.26' in lines
    assert 'Metric - fema_nri_percentile: 92' in lines
    assert 'Metric - in_sfha: True' in lines
    assert not any('PLACEHOLDER' in l for l in lines)

def test_pdf_uses_cjk_font_only_for_cjk_text():
    from propshield.reports import CJK_FONT, pdf_markup, pdf_report
    assert pdf_markup('A&B 橡樹公寓 (LA)') == 'A&amp;B <font name="%s">橡樹公寓</font> (LA)' % CJK_FONT
    assert pdf_markup('Plain <b>') == 'Plain &lt;b&gt;'
    font_ref = CJK_FONT.encode() if CJK_FONT == 'MSung-Light' else b'FontFile2'  # embedded TrueType subset
    assert font_ref in pdf_report(_report_portfolio('橡樹公寓'))
    assert font_ref not in pdf_report(_report_portfolio('Oakwood'))

def test_cjk_font_rejected_without_glyph_coverage(tmp_path):
    import os, reportlab
    from propshield.reports import _register_cjk_font
    vera = os.path.join(os.path.dirname(reportlab.__file__), 'fonts', 'Vera.ttf')
    assert os.path.isfile(vera)
    name, embedded, cmap = _register_cjk_font([vera])  # Latin-only font
    assert (name, embedded, cmap) == ('MSung-Light', False, None)

def test_embedded_cjk_font_covers_report_text():
    from propshield.reports import CJK_FONT_EMBEDDED, _CJK_RUN, missing_glyphs
    assert _CJK_RUN.fullmatch('𠮷橡')  # supplementary Han is routed to the CJK font
    if not CJK_FONT_EMBEDDED:
        pytest.skip('no embeddable CJK font on this machine')
    assert missing_glyphs('橡樹公寓 國際 简体 あア 한') == ''

def test_pdf_font_notices_are_ascii_and_cover_both_failure_modes(monkeypatch):
    from propshield import reports
    # Embedded font missing a glyph: listed by code point.
    monkeypatch.setattr(reports, 'CJK_FONT_EMBEDDED', True)
    monkeypatch.setattr(reports, '_CJK_CMAP', {ord('吉'): 1})
    notes = reports.pdf_font_notices(['吉𠮷 Oakwood'])
    assert len(notes) == 1 and 'U+20BB7' in notes[0] and notes[0].isascii()
    assert reports.pdf_font_notices(['吉 Oakwood', 'Plain']) == []
    many = ''.join(chr(0x4E00 + i) for i in range(800))  # 800 distinct undrawable characters
    note, = reports.pdf_font_notices([many])
    assert note.startswith('Note: use the Word export') and 'cannot draw 800 character(s)' in note
    assert note.count('U+') == reports.MAX_LISTED_CODEPOINTS and note.endswith(' and 780 more.')
    from reportlab.lib.styles import getSampleStyleSheet
    w, h = reports.Paragraph(note, getSampleStyleSheet()['BodyText']).wrap(528, 636)
    assert h < 100  # a few lines, well inside page one
    # Non-embedded CID fallback: viewer warning whenever CJK text is present.
    monkeypatch.setattr(reports, 'CJK_FONT_EMBEDDED', False)
    monkeypatch.setattr(reports, '_CJK_CMAP', None)
    notes = reports.pdf_font_notices(['橡樹公寓'])
    assert len(notes) == 1 and 'not embedded' in notes[0] and notes[0].isascii()
    assert reports.pdf_font_notices(['Oakwood']) == []

def test_pdf_report_places_font_notice_on_first_page(monkeypatch):
    from propshield import reports
    monkeypatch.setattr(reports, 'CJK_FONT_EMBEDDED', True)
    monkeypatch.setattr(reports, '_CJK_CMAP', {})
    seen = []
    real = reports.Paragraph
    monkeypatch.setattr(reports, 'Paragraph', lambda text, style: seen.append(text) or real(text, style))
    reports.pdf_report(_report_portfolio('吉'))
    assert seen[1].startswith('Note: use the Word export') and 'U+5409' in seen[1]

def _mixed_portfolio():
    """Two assessed properties and one not assessed (report-level; no signing involved)."""
    from propshield.models import Portfolio
    data = _evaluated_portfolio()
    a = data['properties'][0]
    a['building_attributes']['replacement_cost_usd'] = 1_000_000
    a['risk_scores'].update(flood_score=80, composite_risk_score=60, insurance_friction_tier='HIGH')
    a['capex_mitigation_actions'] = [dict(code='FL-01', hazard='Flood', action='Barriers', estimated_capex_usd=2500)]
    b = {**a, 'property_id': 'p2', 'property_name': '橡樹公寓',
         'risk_scores': {**a['risk_scores'], 'flood_score': 10, 'composite_risk_score': 12, 'insurance_friction_tier': 'LOW'},
         'capex_mitigation_actions': [], 'building_attributes': {**a['building_attributes'], 'replacement_cost_usd': 500_000}}
    c = {**a, 'property_id': 'p3', 'property_name': 'Pending one', 'status': 'pending_data', 'risk_scores': None,
         'capex_mitigation_actions': [], 'building_attributes': {**a['building_attributes'], 'replacement_cost_usd': 250_000}}
    data['properties'] = [a, b, c]
    data['request_metadata']['total_properties'] = 3
    return Portfolio.model_validate(data)

def test_portfolio_summary_rollup():
    from propshield.reports import summary_lines, summary_rows
    lines = summary_lines(_mixed_portfolio())
    assert 'Properties: 3 (assessed 2, not assessed 1)' in lines
    assert 'Insurance friction: HIGH 1 | ELEVATED 0 | LOW 1' in lines
    assert 'Replacement cost, all properties: USD 1,750,000' in lines
    assert 'Replacement cost in HIGH friction: USD 1,000,000' in lines
    assert 'Estimated mitigation CapEx, triggered actions: USD 2,500' in lines
    assert lines[0].startswith('Covers only the properties included in this export')
    assert any('must not be read as low risk' in l for l in lines)
    rows = summary_rows(_mixed_portfolio())
    assert rows[1][0] == 'p1' and rows[1][2:] == ['HIGH', '60', '80', '10', '10', '2,500']
    assert rows[2][-1] == '0 (none triggered)'
    assert rows[3] == ['p3', 'Pending one', 'NOT ASSESSED', '-', '-', '-', '-', '-']

def test_multi_property_reports_include_summary_single_does_not():
    from propshield.reports import docx_report, pdf_report
    xml = ZipFile(io.BytesIO(docx_report(_mixed_portfolio()))).read('word/document.xml').decode()
    assert 'Summary of properties in this export' in xml and 'NOT ASSESSED' in xml and '橡樹公寓' in xml
    assert 'Portfolio (name as submitted): ' in xml
    assert xml.count('w:type="page"') == 3  # each property starts on a new page
    pages = lambda pdf: len(re.findall(rb'/Type /Page\b', pdf))
    assert pages(pdf_report(_mixed_portfolio())) == 4  # summary page + one page per property
    assert pages(pdf_report(_report_portfolio())) == 1
    single = ZipFile(io.BytesIO(docx_report(_report_portfolio()))).read('word/document.xml').decode()
    assert 'Summary of properties' not in single and 'w:type="page"' not in single

def test_whole_portfolio_export_via_api():
    class Provider:
        async def evaluate(self, coordinates, building, address=''):
            return {'spatial_metrics': {'fema_flood_zone': 'X'},
                    'risk_scores': dict(flood_score=30, wildfire_score=10, wind_hail_score=10,
                                        composite_risk_score=24, insurance_friction_tier='LOW'),
                    'capex_mitigation_actions': [], 'provenance': {'risk_engine': 'TEST FIXTURE ONLY'}}
    app.dependency_overrides[get_risk_provider] = lambda: Provider()
    csv = b'property_id,address,lat,lng\n' + b''.join(b'p%d,Addr %d,34,-118\n' % (i, i) for i in range(3))
    data = upload(csv).json()
    assert data['request_metadata']['total_properties'] == 3
    out = client.post('/api/export-dd-report?format=docx', json=data)
    assert out.status_code == 200
    xml = ZipFile(io.BytesIO(out.content)).read('word/document.xml')
    assert b'Summary of properties in this export' in xml and xml.count(b'p2 | ') == 1
    data['properties'] = data['properties'][:2]  # dropping a property without fixing the count
    assert client.post('/api/export-dd-report?format=pdf', json=data).status_code == 422

def test_summary_treats_missing_amounts_as_missing_not_zero():
    from propshield.reports import summary_lines, summary_rows
    pf = _mixed_portfolio()
    pf.properties[1].building_attributes.replacement_cost_usd = None
    pf.properties[0].capex_mitigation_actions[0].estimated_capex_usd = None
    lines = summary_lines(pf)
    assert ('Replacement cost, all properties: USD 1,250,000 '
            '(sum of known amounts; 2 of 3 properties have one)') in lines
    assert 'Estimated mitigation CapEx, triggered actions: unavailable (no action has an amount)' in lines
    assert summary_rows(pf)[1][-1] == 'Not estimated'
    pf.properties[0].building_attributes.replacement_cost_usd = None
    assert 'Replacement cost in HIGH friction: unavailable (no property has an amount)' in summary_lines(pf)
    from propshield.models import Action
    pf.properties[0].capex_mitigation_actions.append(Action(code='FL-02', hazard='Flood', action='x', estimated_capex_usd=1000))
    assert summary_rows(pf)[1][-1] == '1,000 + 1 not estimated'

def test_whole_portfolio_export_rejects_one_tampered_row():
    class Provider:
        async def evaluate(self, coordinates, building, address=''):
            return {'spatial_metrics': {}, 'risk_scores': dict(flood_score=30, wildfire_score=10, wind_hail_score=10,
                    composite_risk_score=24, insurance_friction_tier='LOW'),
                    'capex_mitigation_actions': [], 'provenance': {}}
    app.dependency_overrides[get_risk_provider] = lambda: Provider()
    csv = b'property_id,address,lat,lng\np0,A,34,-118\np1,B,34,-118\np2,C,34,-118\n'
    data = upload(csv).json()
    data['properties'][2]['address'] = 'Somewhere else'
    out = client.post('/api/export-dd-report?format=pdf', json=data)
    assert out.status_code == 403 and 'p2' in out.json()['detail'] and 'p0' not in out.json()['detail']
