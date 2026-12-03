"""Road centrelines in the report map: reference data, pinned, never part of the scored revision."""
import io
import json
import os
import subprocess
import sys
import textwrap

import geopandas as gpd
import pytest
from PIL import Image
from shapely.geometry import LineString

from propshield import reference_roads as rr
from propshield.report_map import ROAD_WIDTH_CTX, caption, render_property_map
from propshield.sample_data import CENTER_LAT, CENTER_LNG, build_sample_frames
from propshield.spatial import SpatialIndex

D = 0.0009  # ~100 m


def _roads(shift=0.0):
    lines = [
        ('S1400', LineString([(CENTER_LNG - 0.01, CENTER_LAT + D + shift), (CENTER_LNG + 0.01, CENTER_LAT + D + shift)])),
        ('S1100', LineString([(CENTER_LNG - 0.02, CENTER_LAT - 0.004), (CENTER_LNG + 0.02, CENTER_LAT - 0.004)])),
        ('S1710', LineString([(CENTER_LNG, CENTER_LAT - 0.01), (CENTER_LNG, CENTER_LAT + 0.01)])),  # walkway: dropped
        ('S1400', LineString([(CENTER_LNG + 1.0, CENTER_LAT), (CENTER_LNG + 1.01, CENTER_LAT)])),  # far away
    ]
    return gpd.GeoDataFrame({'mtfcc': [c for c, _ in lines]}, geometry=[g for _, g in lines], crs=4326)


def _data_dir(tmp_path, roads_shift=None):
    pdir = tmp_path / 'processed'
    pdir.mkdir(parents=True, exist_ok=True)
    for name, gdf in build_sample_frames().items():
        if gdf is not None:
            gdf.to_parquet(pdir / ('%s.parquet' % name))
    if roads_shift is not None:
        rr.publish(_roads(roads_shift), tmp_path, fetched_at='2026-12-03T04:25:31+00:00')
    return tmp_path


def test_query_returns_only_lines_in_the_box_and_classes(tmp_path):
    rr.publish(_roads(), tmp_path, fetched_at='2026-12-03T00:00:00+00:00')
    layer = rr.RoadLayer.from_data_dir(tmp_path)
    near = layer.query(CENTER_LNG - 0.005, CENTER_LAT - 0.005, CENTER_LNG + 0.005, CENTER_LAT + 0.005)
    assert sorted(near['mtfcc']) == ['S1100', 'S1400']  # walkway dropped at publish, far line not read
    major = layer.query(CENTER_LNG - 0.005, CENTER_LAT - 0.005, CENTER_LNG + 0.005, CENTER_LAT + 0.005,
                        classes=('S1100',))
    assert list(major['mtfcc']) == ['S1100']


def test_adding_roads_leaves_the_scored_revision_unchanged(tmp_path):
    before = SpatialIndex.from_data_dir(_data_dir(tmp_path))
    assert before.roads is None
    rr.publish(_roads(), tmp_path, fetched_at='2026-12-03T00:00:00+00:00')
    after = SpatialIndex.from_data_dir(tmp_path)
    assert after.roads is not None and after.revision == before.revision


def test_map_draws_roads_and_caption_names_the_road_revision(tmp_path):
    idx = SpatialIndex.from_data_dir(_data_dir(tmp_path, roads_shift=0.0))
    png, facts = render_property_map(idx, CENTER_LAT, CENTER_LNG)
    assert facts['roads_drawn'] and facts['roads_covered']
    text = caption(idx, facts)
    assert 'US Census TIGER/Line 2024, Los Angeles County, primary/secondary/local/ramps (downloaded 2026-12-03, ' \
        'road revision %s)' % idx.roads.revision in text
    assert 'not used for scoring' in text and 'no street names' in text and text.isascii()
    plain_idx = SpatialIndex.from_data_dir(tmp_path)
    plain_idx.roads = None
    plain, plain_facts = render_property_map(plain_idx, CENTER_LAT, CENTER_LNG)
    assert not plain_facts['roads_drawn'] and plain != png
    assert 'Road centrelines not available at this location' in caption(plain_idx, plain_facts)


def test_context_panel_reads_only_major_roads(tmp_path, monkeypatch):
    idx = SpatialIndex.from_data_dir(_data_dir(tmp_path, roads_shift=0.0))
    calls = []
    real = idx.roads.query
    monkeypatch.setattr(idx.roads, 'query', lambda *b, classes: calls.append(classes) or real(*b, classes=classes))
    render_property_map(idx, CENTER_LAT, CENTER_LNG)
    assert len(calls) == 2 and set(calls[1]) == set(ROAD_WIDTH_CTX) == {'S1100', 'S1200'}


def test_a_failed_second_panel_read_draws_no_roads_anywhere(tmp_path, monkeypatch):
    idx = SpatialIndex.from_data_dir(_data_dir(tmp_path, roads_shift=0.0))
    real = idx.roads.query
    calls = []

    def flaky(*b, classes):
        calls.append(1)
        if len(calls) == 2:
            raise OSError('disk went away')
        return real(*b, classes=classes)

    monkeypatch.setattr(idx.roads, 'query', flaky)
    png, facts = render_property_map(idx, CENTER_LAT, CENTER_LNG)
    assert not facts['roads_drawn']
    roads, idx.roads = idx.roads, None
    plain, _ = render_property_map(idx, CENTER_LAT, CENTER_LNG)
    idx.roads = roads
    assert png == plain  # neither panel has roads
    assert 'Road centrelines not available' in caption(idx, facts)


def test_publish_never_overwrites_a_revision_and_failure_keeps_the_pinned_pair(tmp_path):
    m1 = rr.publish(_roads(), tmp_path, fetched_at='2026-12-03T00:00:00+00:00')
    pinned = rr.RoadLayer.from_data_dir(tmp_path)
    manifest_before = (tmp_path / 'reference' / rr.MANIFEST).read_text()
    f = tmp_path / 'reference' / m1['file']
    original = f.read_bytes()
    # Same digest-named path with different bytes: publish must refuse, not replace.
    f.write_bytes(original[:-1] + bytes([original[-1] ^ 1]))
    with pytest.raises(rr.RoadPublishError):
        rr.publish(_roads(), tmp_path, fetched_at='2026-12-04T00:00:00+00:00')
    assert (tmp_path / 'reference' / rr.MANIFEST).read_text() == manifest_before
    assert not list((tmp_path / 'reference').glob('.*tmp'))
    # The tampered file no longer matches its manifest digest: the loader refuses it.
    assert rr.RoadLayer.from_data_dir(tmp_path) is None
    f.write_bytes(original)
    assert pinned.revision == rr.RoadLayer.from_data_dir(tmp_path).revision == m1['road_revision']
    # Republishing identical content reuses the file.
    assert rr.publish(_roads(), tmp_path, fetched_at='2026-12-04T00:00:00+00:00')['file'] == m1['file']


@pytest.mark.parametrize('content', ['{not json', json.dumps({'file': 'x.parquet'}),
                                     json.dumps({'file': '../processed/buildings.parquet', 'bytes': 1,
                                                 'sha256': 'a' * 64, 'road_revision': 'a' * 16})])
def test_bad_manifest_disables_roads_without_breaking_the_index(tmp_path, content):
    _data_dir(tmp_path)
    (tmp_path / 'reference').mkdir()
    (tmp_path / 'reference' / rr.MANIFEST).write_text(content)
    idx = SpatialIndex.from_data_dir(tmp_path)
    assert idx.roads is None
    _, facts = render_property_map(idx, CENTER_LAT, CENTER_LNG)
    assert not facts['roads_drawn']


def test_old_assessment_exports_after_a_road_refresh_and_restart_with_a_fixed_key(tmp_path):
    """Codex plan R2-1: roads refreshed between two server processes sharing PROPSHIELD_REPORT_KEY."""
    _data_dir(tmp_path, roads_shift=0.0)
    env = dict(os.environ, PROPSHIELD_REPORT_KEY='test-key-for-restart', PYTHONDONTWRITEBYTECODE='1')
    sign_code = textwrap.dedent("""
        import json, sys
        from propshield.attestation import sign
        from propshield.models import Portfolio
        from propshield.spatial import SpatialIndex
        from propshield.sample_data import CENTER_LAT, CENTER_LNG
        idx = SpatialIndex.from_data_dir(sys.argv[1])
        p = {'property_id': 'p1', 'property_name': 'P', 'address': 'A', 'status': 'evaluated',
             'coordinates': {'lat': CENTER_LAT, 'lng': CENTER_LNG}, 'building_attributes': {},
             'spatial_metrics': {}, 'capex_mitigation_actions': [],
             'provenance': {'layer_revision': idx.revision},
             'risk_scores': dict(flood_score=10, wildfire_score=10, wind_hail_score=10,
                                 composite_risk_score=10, insurance_friction_tier='LOW')}
        pf = Portfolio.model_validate({'request_metadata': {'portfolio_name': 'T',
              'evaluated_at': '2026-12-03T00:00:00Z', 'total_properties': 1}, 'properties': [p]})
        pf.properties[0] = sign(pf.properties[0])
        print(json.dumps({'portfolio': pf.model_dump(mode='json'), 'road': idx.roads.revision}))
    """)
    first = subprocess.run([sys.executable, '-c', sign_code, str(tmp_path)], capture_output=True, text=True, env=env)
    assert first.returncode == 0, first.stderr[-2000:]
    signed = json.loads(first.stdout)

    new_rev = rr.publish(_roads(shift=0.0002), tmp_path, fetched_at='2026-12-05T00:00:00+00:00')['road_revision']
    assert new_rev != signed['road']

    export_code = textwrap.dedent("""
        import io, json, sys, zipfile
        from fastapi.testclient import TestClient
        from propshield.main import app, get_risk_provider
        from propshield.spatial import SpatialIndex
        class P:
            spatial_index = SpatialIndex.from_data_dir(sys.argv[1])
        app.dependency_overrides[get_risk_provider] = lambda: P()
        out = TestClient(app).post('/api/export-dd-report?format=docx', json=json.loads(sys.stdin.read()))
        assert out.status_code == 200, out.text
        z = zipfile.ZipFile(io.BytesIO(out.content))
        assert any(n.startswith('word/media/') for n in z.namelist())
        print(z.read('word/document.xml').decode())
    """)
    second = subprocess.run([sys.executable, '-c', export_code, str(tmp_path)], input=json.dumps(signed['portfolio']),
                            capture_output=True, text=True, env=env)
    assert second.returncode == 0, second.stderr[-2000:]
    assert 'road revision %s' % new_rev in second.stdout


def test_legend_grows_the_canvas_for_the_longest_case(tmp_path, monkeypatch):
    idx = SpatialIndex.from_data_dir(_data_dir(tmp_path, roads_shift=0.0))
    import propshield.report_map as rm
    monkeypatch.setattr(rm, '_mask_outside', lambda *a: True)  # force the hatching entry too
    png, facts = render_property_map(idx, CENTER_LAT, CENTER_LNG)
    with Image.open(io.BytesIO(png)) as im:
        assert facts['roads_drawn'] and facts['outside_extent']
        assert im.size[1] == rm.LEGEND_TOP + facts['legend_rows'] * rm.LEGEND_ROW_H + rm.PAD
        assert facts['legend_rows'] >= 3
    # Every entry fits inside the canvas width.
    long_items = [('fill', (0, 0, 0, 255), 'Outside full hazard-data coverage')] * 12
    meas = rm.ImageDraw.Draw(Image.new('RGBA', (1, 1)))
    for x, _, item in rm._legend_layout(long_items)[0]:
        assert x + 34 + meas.textlength(item[2], font=rm._font(17)) <= rm.W - rm.PAD


def _good_manifest(tmp_path):
    rr.publish(_roads(), tmp_path, fetched_at='2026-12-03T00:00:00+00:00')
    return json.loads((tmp_path / 'reference' / rr.MANIFEST).read_text())


@pytest.mark.parametrize('field, value', [('bbox', [1.0]), ('bbox', None), ('fetched_at', 20261203),
                                          ('fetched_at', 'yesterday'), ('classes', None), ('rows', '12'),
                                          ('bytes', True), ('extract', '')])
def test_manifest_schema_is_enforced_at_load(tmp_path, field, value):
    meta = _good_manifest(tmp_path)
    assert rr.validate_manifest(dict(meta)) == meta
    if value is None:
        del meta[field]
    else:
        meta[field] = value
    (tmp_path / 'reference' / rr.MANIFEST).write_text(json.dumps(meta))
    assert rr.RoadLayer.from_data_dir(tmp_path) is None


def test_partial_download_is_not_reused(tmp_path, monkeypatch):
    raw = tmp_path / 'raw' / 'roads' / 'tl_2024_06037_roads.zip'
    raw.parent.mkdir(parents=True)
    raw.write_bytes(b'PK\x03\x04 truncated')  # left by an interrupted download
    assert not rr._zip_ok(raw)
    calls = []

    def fake_download(url, dest):
        calls.append(dest)
        raise RuntimeError('stop after the decision to download')

    monkeypatch.setattr(rr, '_download', fake_download)
    with pytest.raises(RuntimeError):
        rr.prep(tmp_path)
    assert calls == [raw]


def test_download_validates_before_moving_into_place(tmp_path, monkeypatch):
    import propshield.spatial_layers as sl
    dest = tmp_path / 'roads.zip'
    monkeypatch.setattr(sl, '_fetch', lambda url, path: path.write_bytes(b'not a zip'))
    with pytest.raises(rr.RoadPublishError):
        rr._download('https://example.invalid/x.zip', dest)
    assert not dest.exists() and not list(tmp_path.glob('.download-*'))


def test_zip_with_a_damaged_member_counts_as_incomplete(tmp_path):
    import zipfile
    path = tmp_path / 'roads.zip'
    with zipfile.ZipFile(path, 'w', compression=zipfile.ZIP_DEFLATED) as z:
        z.writestr('tl_roads.shp', b'shape data ' * 2000)
    assert rr._zip_ok(path)
    data = bytearray(path.read_bytes())
    start = data.index(b'tl_roads.shp') + len('tl_roads.shp')  # first bytes of the compressed member
    for i in range(start, start + 40):
        data[i] ^= 0xFF
    path.write_bytes(bytes(data))  # central directory intact, member corrupted
    assert rr._zip_ok(path) is False
