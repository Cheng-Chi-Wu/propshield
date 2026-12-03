import io
from zipfile import ZipFile

import pytest
from PIL import Image
from shapely.geometry import Point

from propshield.models import Portfolio
from propshield.report_map import (MAX_MAPS_PER_EXPORT, MapUnavailable, build_maps, caption,
                                   render_property_map)
from propshield.reports import NO_MAP_LAYERS, docx_report, pdf_report
from propshield.sample_data import CENTER_LAT, CENTER_LNG, build_sample_frames
from propshield.spatial import SpatialIndex


@pytest.fixture(scope='module')
def index():
    idx = SpatialIndex.from_frames(build_sample_frames())
    idx.fetched_at = {'fema_flood': '2026-11-22T10:37:04+00:00', 'buildings': '2026-11-22T10:33:37+00:00'}
    return idx


def test_map_is_a_png_and_matches_scored_neighbor_distance(index):
    png, facts = render_property_map(index, CENTER_LAT, CENTER_LNG)
    with Image.open(io.BytesIO(png)) as im:
        assert im.format == 'PNG' and im.size[0] == 1500
        assert im.size[1] == 802 + 34 * facts['legend_rows'] + 24  # panels + legend rows + margin
    nn, _ = index.building_metrics(Point(CENTER_LNG, CENTER_LAT))
    assert facts['nearest_neighbor_ft'] == pytest.approx(nn)


def test_caption_names_sources_dates_and_gaps(index):
    _, facts = render_property_map(index, CENTER_LAT, CENTER_LNG)
    facts['covered']['fema_bfe'] = False
    text = caption(index, facts)
    assert 'FEMA NFHL flood zones (downloaded 2026-11-22)' in text
    assert 'FEMA NFHL base flood elevations: not available at this location' in text
    assert 'Road centrelines not available at this location' in text and text.isascii()


def test_point_with_no_layer_coverage_raises(index):
    empty = SpatialIndex.from_frames({k: None for k in build_sample_frames()})
    with pytest.raises(MapUnavailable):
        render_property_map(empty, CENTER_LAT, CENTER_LNG)


def _portfolio(statuses, revision=None):
    props = []
    for i, status in enumerate(statuses):
        p = {'property_id': 'p%d' % i, 'property_name': 'Prop %d' % i, 'address': 'Addr', 'status': status,
             'coordinates': {'lat': CENTER_LAT, 'lng': CENTER_LNG} if status == 'evaluated' else None,
             'building_attributes': {}, 'spatial_metrics': {}, 'capex_mitigation_actions': [],
             'provenance': {'layer_revision': revision} if revision else {},
             'risk_scores': dict(flood_score=10, wildfire_score=10, wind_hail_score=10, composite_risk_score=10,
                                 insurance_friction_tier='LOW') if status == 'evaluated' else None}
        props.append(p)
    return Portfolio.model_validate({'request_metadata': {'portfolio_name': 'T', 'evaluated_at': '2026-12-02T00:00:00Z',
                                                          'total_properties': len(props)}, 'properties': props})


def test_build_maps_reasons_and_cap(index, monkeypatch):
    import propshield.report_map as rm
    monkeypatch.setattr(rm, 'MAX_MAPS_PER_EXPORT', 1)
    maps = build_maps(index, _portfolio(['evaluated', 'pending_data', 'evaluated'], index.revision).properties)
    assert maps['p0'][0] and 'Sources:' in maps['p0'][1]
    assert maps['p1'][0] is None and 'not assessed' in maps['p1'][1]
    assert maps['p2'][0] is None and 'first 1 assessed properties' in maps['p2'][1]


def test_reports_embed_the_map(index):
    pf = _portfolio(['evaluated', 'pending_data'], index.revision)
    maps = build_maps(index, pf.properties)
    z = ZipFile(io.BytesIO(docx_report(pf, maps)))
    assert any(n.startswith('word/media/') for n in z.namelist())
    xml = z.read('word/document.xml').decode()
    assert xml.count('>Map exhibit<') == 2 and 'not assessed' in xml  # one heading per property
    pdf = pdf_report(pf, maps)
    assert b'/Subtype /Image' in pdf
    assert b'/Subtype /Image' not in pdf_report(pf, None)
    assert NO_MAP_LAYERS in ZipFile(io.BytesIO(docx_report(pf, None))).read('word/document.xml').decode()


def test_invalid_polygon_is_repaired_not_fatal(index):
    import geopandas as gpd
    from shapely.geometry import Polygon
    from propshield.report_map import _Frame, _fill_layer
    p = index.map_layers(CENTER_LAT, CENTER_LNG, 200)['point']
    bowtie = Polygon([(p.x - 50, p.y - 50), (p.x + 50, p.y + 50), (p.x + 50, p.y - 50), (p.x - 50, p.y + 50)])
    assert not bowtie.is_valid
    img = Image.new('RGBA', (300, 300), (255, 255, 255, 255))
    _fill_layer(img, _Frame(0, 0, 300, 300, p.x, p.y, 300), [bowtie], (31, 95, 158, 110))
    assert img.getpixel((190, 150)) != (255, 255, 255, 255)  # inside the right lobe: filled, no GEOSException


def _with_buildings(base_frames, geoms):
    import geopandas as gpd
    frames = dict(base_frames)
    frames['buildings'] = gpd.GeoDataFrame(geometry=geoms, crs=4326)
    return SpatialIndex.from_frames(frames)


def test_map_neighbor_matches_score_even_when_off_panel():
    """Codex R1: the only other building is ~400 m away (outside the 300 m panel, inside the 1 km search)."""
    from shapely.geometry import box as bbox
    d = 0.00015
    target = bbox(CENTER_LNG - d, CENTER_LAT - d, CENTER_LNG + d, CENTER_LAT + d)
    far = bbox(CENTER_LNG + 0.0045 - d, CENTER_LAT - d, CENTER_LNG + 0.0045 + d, CENTER_LAT + d)
    idx = _with_buildings(build_sample_frames(), [target, far])
    scored, _ = idx.building_metrics(Point(CENTER_LNG, CENTER_LAT))
    _, facts = render_property_map(idx, CENTER_LAT, CENTER_LNG)
    assert scored > 1000 * 0.75 and facts['nearest_neighbor_ft'] == pytest.approx(scored)
    assert facts['neighbor_off_map'] is True
    assert 'outside the site panel' in caption(idx, facts)
    assert facts['target_offset_ft'] == 0  # the point is on the target footprint
    _, off = render_property_map(idx, CENTER_LAT - 0.001, CENTER_LNG)  # ~110 m south of any building
    assert off['target_offset_ft'] > 300 and 'do not fall on a building footprint' in caption(idx, off)


def test_map_only_for_the_scored_layer_revision(index):
    pf = _portfolio(['evaluated', 'evaluated'], index.revision)
    pf.properties[1].provenance['layer_revision'] = 'older-revision'
    maps = build_maps(index, pf.properties)
    assert maps['p0'][0] is not None
    assert maps['p1'][0] is None and 'differ from the ones used for this assessment' in maps['p1'][1]
    pf.properties[0].provenance.clear()  # assessed before revisions were recorded
    assert build_maps(index, pf.properties)['p0'][0] is None


def test_synthetic_layers_are_labelled_as_such(index):
    idx = SpatialIndex.from_frames(build_sample_frames())
    idx.synthetic = True
    assert idx.revision == 'synthetic-sample'
    _, facts = render_property_map(idx, CENTER_LAT, CENTER_LNG)
    text = caption(idx, facts)
    assert 'SYNTHETIC SAMPLE LAYERS' in text and 'FEMA NFHL flood zones (downloaded' not in text


def test_area_outside_prepared_extent_is_hatched_and_explained():
    idx = SpatialIndex.from_frames(build_sample_frames())
    e = 0.004  # prepared box ends ~400 m east of the point: most of the 4 km panel is outside it
    idx._extents = {k: (CENTER_LNG - e, CENTER_LAT - e, CENTER_LNG + e, CENTER_LAT + e)
                    for k in ('fema_flood', 'wildfire_fhsz')}
    _, facts = render_property_map(idx, CENTER_LAT, CENTER_LNG)
    assert facts['outside_extent'] is True
    assert 'missing shading there is not evidence of no hazard' in caption(idx, facts)
    _, inside = render_property_map(SpatialIndex.from_frames(build_sample_frames()), CENTER_LAT, CENTER_LNG)
    assert inside['outside_extent'] is False


def test_one_failed_map_does_not_break_the_export(index, monkeypatch):
    import propshield.report_map as rm
    real = rm.render_property_map
    calls = []
    def flaky(idx, lat, lng):
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError('boom')
        return real(idx, lat, lng)
    monkeypatch.setattr(rm, 'render_property_map', flaky)
    pf = _portfolio(['evaluated', 'evaluated'], index.revision)
    maps = build_maps(index, pf.properties)
    assert maps['p0'][0] is None and 'could not be drawn' in maps['p0'][1]
    assert maps['p1'][0] is not None
    for render in (docx_report, pdf_report):
        assert render(pf, maps)  # both formats still build


def test_cap_counts_attempts_not_successes(index, monkeypatch):
    import propshield.report_map as rm
    monkeypatch.setattr(rm, 'MAX_MAPS_PER_EXPORT', 2)
    monkeypatch.setattr(rm, 'render_property_map', lambda *a: (_ for _ in ()).throw(MapUnavailable('no layer')))
    maps = build_maps(index, _portfolio(['evaluated'] * 3, index.revision).properties)
    assert [m[1].split(':')[0] for m in maps.values()] == ['Not available', 'Not available', 'Not included']


def test_api_starts_and_exports_without_the_spatial_stack():
    """Codex R2: with geopandas/shapely/pyproj/rasterio absent (API-only install), the app
    must import, analyze (pending) and export a report that says the map is unavailable."""
    import subprocess, sys, textwrap
    code = textwrap.dedent("""
        import importlib.abc, sys
        BLOCKED = ('geopandas', 'shapely', 'pyproj', 'rasterio')
        class Block(importlib.abc.MetaPathFinder):
            def find_spec(self, name, path, target=None):
                if name.split('.')[0] in BLOCKED:
                    raise ImportError('blocked for test: ' + name)
        sys.meta_path.insert(0, Block())
        import io, zipfile
        from fastapi.testclient import TestClient
        from propshield.main import app
        c = TestClient(app)
        assert c.get('/health').json()['assessment_provider'] == 'not_configured'
        data = c.post('/api/analyze-portfolio',
                      files={'file': ('p.csv', b'property_id,address,lat,lng\\np1,A,34,-118\\n', 'text/csv')}).json()
        out = c.post('/api/export-dd-report?format=docx', json=data)
        assert out.status_code == 200, out.text
        xml = zipfile.ZipFile(io.BytesIO(out.content)).read('word/document.xml').decode()
        assert 'spatial layers are not loaded on this server' in xml
        print('ok', 'propshield.report_map' in sys.modules)
    """)
    out = subprocess.run([sys.executable, '-c', code], capture_output=True, text=True)
    assert out.returncode == 0, out.stderr[-2000:]
    assert out.stdout.split() == ['ok', 'False']


def test_site_panel_widens_to_show_a_distant_assessed_building():
    """Codex R8: coordinates ~500 m from the only footprints; the panel must include the assessed building."""
    from shapely.geometry import box as bbox
    d = 0.00015
    lng0 = CENTER_LNG + 0.0055  # ~500 m east
    target = bbox(lng0 - d, CENTER_LAT - d, lng0 + d, CENTER_LAT + d)
    neighbor = bbox(lng0 + 0.0006 - d, CENTER_LAT - d, lng0 + 0.0006 + d, CENTER_LAT + d)
    idx = _with_buildings(build_sample_frames(), [target, neighbor])
    _, facts = render_property_map(idx, CENTER_LAT, CENTER_LNG)
    assert facts['site_span_m'] > 1000 and facts['target_off_map'] is False
    assert facts['target_offset_ft'] > 1500
    scored, _ = idx.building_metrics(Point(CENTER_LNG, CENTER_LAT))
    assert facts['nearest_neighbor_ft'] == pytest.approx(scored)


def test_revision_is_a_content_hash_of_the_prepared_files(tmp_path):
    """Codex R9: same files -> same revision; any changed file -> different revision."""
    frames = build_sample_frames()
    for d in ('a', 'b'):
        pdir = tmp_path / d / 'processed'
        pdir.mkdir(parents=True)
        for name, gdf in frames.items():
            if gdf is not None:
                gdf.to_parquet(pdir / ('%s.parquet' % name))
    a = SpatialIndex.from_data_dir(tmp_path / 'a')
    assert a.revision == SpatialIndex.from_data_dir(tmp_path / 'b').revision
    changed = frames['fema_flood'].copy()
    changed['zone'] = 'AE'
    changed.to_parquet(tmp_path / 'b' / 'processed' / 'fema_flood.parquet')
    assert SpatialIndex.from_data_dir(tmp_path / 'b').revision != a.revision
    # In-memory indexes never share a revision with each other.
    assert SpatialIndex.from_frames(frames).revision != SpatialIndex.from_frames(frames).revision


def test_bfe_caption_matches_scoring_rule(index):
    _, facts = render_property_map(index, CENTER_LAT, CENTER_LNG)
    assert 'closest BFE line within 500 ft' in caption(index, facts)


def test_large_footprint_containing_the_point_widens_the_panel():
    """Codex R12: a ~330 m footprint centred on the point must fit in the site panel."""
    from shapely.geometry import box as bbox
    h = 0.0015  # ~165 m half-width
    big = bbox(CENTER_LNG - h, CENTER_LAT - h * 0.8, CENTER_LNG + h, CENTER_LAT + h * 0.8)
    small = bbox(CENTER_LNG + 0.0025, CENTER_LAT, CENTER_LNG + 0.0026, CENTER_LAT + 0.0001)
    idx = _with_buildings(build_sample_frames(), [big, small])
    _, facts = render_property_map(idx, CENTER_LAT, CENTER_LNG)
    assert facts['target_offset_ft'] == 0 and facts['site_span_m'] > 330


def test_in_memory_revisions_never_repeat():
    """Codex R14: id() reuse must not let two released indexes share a revision."""
    revs = {SpatialIndex.from_frames({}).revision for _ in range(50)}
    assert len(revs) == 50


def test_in_memory_revision_is_stable_under_concurrent_first_reads():
    """Codex R15: two threads reading a fresh index's revision at once must agree."""
    import threading
    for _ in range(20):
        idx = SpatialIndex.from_frames({})
        seen, gate = [], threading.Barrier(2)
        def read():
            gate.wait()
            seen.append(idx.revision)
        threads = [threading.Thread(target=read) for _ in range(2)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        assert seen[0] == seen[1]
