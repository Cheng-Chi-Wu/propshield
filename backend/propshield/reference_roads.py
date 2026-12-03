"""Road centrelines for the report map: reference data, never used for scoring.

Source: US Census TIGER/Line 2024 roads, Los Angeles County (public domain).
Kept in `data/reference/`, outside `data/processed/`, so the scored layer
revision (a hash of `data/processed`) is unaffected by adding or refreshing
roads, and maps of existing signed assessments keep drawing.

Publication is immutable: each prepared file is named by its content digest
(`roads-<sha16>.parquet`) and never rewritten; the manifest that points to it
is replaced atomically. A running server pins the file and metadata it loaded,
so a later `prep` cannot change what it draws or captions (the new revision is
used after a restart).

Maps read only the rows near each panel (pyarrow filters on per-feature bbox
columns); nothing stays in memory between maps.

    python -m propshield.reference_roads prep
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import sys
import tempfile
import threading
from pathlib import Path
from typing import Optional

from .spatial_layers import DEFAULT_DATA_DIR

log = logging.getLogger(__name__)

TIGER_URL = 'https://www2.census.gov/geo/tiger/TIGER2024/ROADS/tl_2024_06037_roads.zip'
VINTAGE = '2024'
EXTRACT = 'Los Angeles County'
# MTFCC classes kept: primary, secondary, local, ramp. Trails, walkways, alleys,
# private and parking roads, and bike paths are dropped.
CLASSES = ('S1100', 'S1200', 'S1400', 'S1630')
MAJOR = ('S1100', 'S1200')
ROW_GROUP_SIZE = 2000
MANIFEST = 'roads_manifest.json'


def reference_dir(data_dir: Path) -> Path:
    return Path(data_dir) / 'reference'


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


class RoadPublishError(RuntimeError):
    pass


def publish(gdf, data_dir: Path, source_url: str = TIGER_URL, fetched_at: Optional[str] = None) -> dict:
    """Write `gdf` (lines, any CRS, column `mtfcc`) as an immutable road revision and point the manifest at it."""
    import geopandas as gpd  # noqa: F401  (GIS deps only needed for prep)
    from datetime import datetime, timezone

    rdir = reference_dir(data_dir)
    rdir.mkdir(parents=True, exist_ok=True)
    gdf = gdf.to_crs(4326)
    gdf = gdf[gdf['mtfcc'].isin(CLASSES)][['mtfcc', 'geometry']].copy()
    gdf = gdf[~gdf.geometry.is_empty & gdf.geometry.notna()]
    b = gdf.geometry.bounds
    gdf['minx'], gdf['miny'], gdf['maxx'], gdf['maxy'] = b.minx, b.miny, b.maxx, b.maxy
    if len(gdf):
        gdf = gdf.iloc[gdf.geometry.hilbert_distance().argsort()]
    gdf = gdf.reset_index(drop=True)

    fd, tmp_name = tempfile.mkstemp(prefix='.roads-', suffix='.tmp', dir=rdir)
    os.close(fd)
    tmp = Path(tmp_name)
    try:
        gdf.to_parquet(tmp, row_group_size=ROW_GROUP_SIZE)
        os.chmod(tmp, 0o644)
        with open(tmp, 'rb') as f:
            os.fsync(f.fileno())
        sha = _sha256(tmp)
        size = tmp.stat().st_size
        final = rdir / ('roads-%s.parquet' % sha[:16])
        if final.exists():
            # Same name means same digest prefix: reuse only if it is byte-identical; never overwrite.
            if final.stat().st_size != size or _sha256(final) != sha:
                raise RoadPublishError('%s exists with different content; refusing to overwrite' % final.name)
            tmp.unlink()
        else:
            os.link(tmp, final)  # fails if `final` appeared meanwhile: never replaces an existing revision
            tmp.unlink()
    finally:
        if tmp.exists():
            tmp.unlink()

    manifest = {
        'file': final.name,
        'road_revision': sha[:16],
        'sha256': sha,
        'bytes': size,
        'rows': int(len(gdf)),
        'bbox': [float(x) for x in gdf.total_bounds] if len(gdf) else None,
        'classes': list(CLASSES),
        'source_url': source_url,
        'vintage': VINTAGE,
        'extract': EXTRACT,
        'fetched_at': fetched_at or datetime.now(timezone.utc).isoformat(timespec='seconds'),
    }
    fd, mtmp = tempfile.mkstemp(prefix='.manifest-', suffix='.tmp', dir=rdir)
    os.chmod(mtmp, 0o644)
    with os.fdopen(fd, 'w') as f:
        json.dump(manifest, f, indent=2)
        f.flush()
        os.fsync(f.fileno())
    os.replace(mtmp, rdir / MANIFEST)
    return manifest


def validate_manifest(meta) -> dict:
    """Raise ValueError unless `meta` has every field the map and caption use, with the right types."""
    import re
    from datetime import datetime

    def need(cond, what):
        if not cond:
            raise ValueError('manifest: ' + what)

    need(isinstance(meta, dict), 'not an object')
    f = meta.get('file')
    need(isinstance(f, str) and re.fullmatch(r'roads-[0-9a-f]{16}\.parquet', f or ''), 'file')
    sha, rev = meta.get('sha256'), meta.get('road_revision')
    need(isinstance(sha, str) and re.fullmatch(r'[0-9a-f]{64}', sha or ''), 'sha256')
    need(isinstance(rev, str) and rev == sha[:16] and f == 'roads-%s.parquet' % rev, 'road_revision')
    need(type(meta.get('bytes')) is int and meta['bytes'] > 0, 'bytes')
    need(type(meta.get('rows')) is int and meta['rows'] >= 0, 'rows')
    b = meta.get('bbox')
    need(isinstance(b, list) and len(b) == 4 and all(type(x) in (int, float) for x in b)
         and b[0] <= b[2] and b[1] <= b[3], 'bbox')
    c = meta.get('classes')
    need(isinstance(c, list) and c and all(x in CLASSES for x in c), 'classes')
    for key in ('source_url', 'vintage', 'extract', 'fetched_at'):
        need(isinstance(meta.get(key), str) and meta[key], key)
    try:
        datetime.fromisoformat(meta['fetched_at'])
    except ValueError:
        raise ValueError('manifest: fetched_at') from None
    return meta


class RoadLayer:
    """One pinned road revision: the file and metadata read at load time."""

    def __init__(self, path: Path, meta: dict):
        self.path = path
        self.meta = meta
        self.revision = meta['road_revision']
        self.fetched_at = meta.get('fetched_at') or ''
        self.bbox = tuple(meta['bbox']) if meta.get('bbox') else None
        self._lock = threading.Lock()
        self._pf = None          # pyarrow ParquetFile, opened on first query
        self._groups = None      # [(minx, miny, maxx, maxy)] per row group, from column statistics

    def _open(self):
        import pyarrow.parquet as pq
        pf = pq.ParquetFile(self.path)
        names = pf.schema_arrow.names
        cols = {c: names.index(c) for c in ('minx', 'miny', 'maxx', 'maxy')}
        groups = []
        for i in range(pf.metadata.num_row_groups):
            rg = pf.metadata.row_group(i)
            st = {c: rg.column(j).statistics for c, j in cols.items()}
            groups.append((st['minx'].min, st['miny'].min, st['maxx'].max, st['maxy'].max))
        self._pf, self._groups = pf, groups

    @classmethod
    def from_data_dir(cls, data_dir: Path | str = DEFAULT_DATA_DIR) -> Optional['RoadLayer']:
        """The published revision, or None (with a warning) if absent or not intact. Never raises."""
        rdir = reference_dir(Path(data_dir))
        mpath = rdir / MANIFEST
        if not mpath.exists():
            return None
        try:
            meta = validate_manifest(json.loads(mpath.read_text()))
            path = rdir / meta['file']
            if path.stat().st_size != meta['bytes']:
                raise ValueError('size mismatch')
            if _sha256(path) != meta['sha256']:
                raise ValueError('digest mismatch')
            return cls(path, meta)
        except Exception as exc:  # optional reference data: run without roads, scoring unaffected
            log.warning('Road centrelines disabled: %s (%s)', mpath, exc)
            return None

    def covers_box(self, minx, miny, maxx, maxy) -> bool:
        b = self.bbox
        return b is not None and not (maxx < b[0] or minx > b[2] or maxy < b[1] or miny > b[3])

    def query(self, minx, miny, maxx, maxy, classes=CLASSES):
        """Road lines (EPSG:4326 GeoDataFrame) whose bbox intersects the lng/lat box.

        Reads only the row groups whose statistics overlap the box (rows are Hilbert-sorted, so
        a panel touches a few groups), then applies the exact row-level bbox and class filters.
        """
        import geopandas as gpd
        import numpy as np
        import shapely
        with self._lock:  # one shared file handle; reads are short
            if self._pf is None:
                self._open()
            hit = [i for i, (a, b, c, d) in enumerate(self._groups)
                   if not (c < minx or a > maxx or d < miny or b > maxy)]
            table = self._pf.read_row_groups(hit, columns=['mtfcc', 'minx', 'miny', 'maxx', 'maxy', 'geometry']) \
                if hit else None
        if table is None or table.num_rows == 0:
            return gpd.GeoDataFrame({'mtfcc': []}, geometry=[], crs=4326)
        cols = {c: table.column(c).to_numpy() for c in ('minx', 'miny', 'maxx', 'maxy')}
        mtfcc = np.asarray(table.column('mtfcc').to_pylist(), dtype=object)
        keep = ((cols['maxx'] >= minx) & (cols['minx'] <= maxx) & (cols['maxy'] >= miny) & (cols['miny'] <= maxy)
                & np.isin(mtfcc, list(classes)))
        idx = np.nonzero(keep)[0]
        geoms = shapely.from_wkb(table.column('geometry').take(idx).to_pylist())
        return gpd.GeoDataFrame({'mtfcc': mtfcc[idx]}, geometry=geoms, crs=4326)


def _zip_ok(path: Path) -> bool:
    """A complete TIGER zip: opens, CRCs check, and holds a shapefile."""
    import zipfile
    if not path.is_file():
        return False
    try:
        with zipfile.ZipFile(path) as z:
            return z.testzip() is None and any(n.endswith('.shp') for n in z.namelist())
    except Exception:  # BadZipFile, OSError, zlib.error, EOFError...: any damage means re-download
        return False


def _download(url: str, dest: Path) -> None:
    """Download to a temp file beside `dest`, validate it, then move it into place."""
    from .spatial_layers import _fetch
    dest.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix='.download-', suffix='.zip', dir=dest.parent)
    os.close(fd)
    tmp = Path(tmp_name)
    try:
        _fetch(url, tmp)
        if not _zip_ok(tmp):
            raise RoadPublishError('downloaded %s is not a complete shapefile zip' % url)
        os.replace(tmp, dest)
    finally:
        if tmp.exists():
            tmp.unlink()


def prep(data_dir: Path = DEFAULT_DATA_DIR, source: Optional[str] = None) -> dict:
    """Read the TIGER zip (local `data/raw/roads/` copy if present, else download) and publish."""
    import geopandas as gpd
    raw = Path(data_dir) / 'raw' / 'roads' / Path(TIGER_URL).name
    if source:
        src = source
    else:
        if not _zip_ok(raw):  # missing, or left partial by an interrupted download
            _download(TIGER_URL, raw)
        src = str(raw)
    gdf = gpd.read_file('zip://' + src if src.endswith('.zip') and '://' not in src else src)
    gdf = gdf.rename(columns={'MTFCC': 'mtfcc'})
    from datetime import datetime, timezone
    fetched = datetime.fromtimestamp(Path(src).stat().st_mtime, timezone.utc).isoformat(timespec='seconds') \
        if Path(src).exists() else None
    m = publish(gdf, data_dir, source_url=TIGER_URL, fetched_at=fetched)
    print('[roads] %d rows -> %s (revision %s)' % (m['rows'], m['file'], m['road_revision']))
    return m


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog='propshield.reference_roads')
    ap.add_argument('--data-dir', type=Path, default=DEFAULT_DATA_DIR)
    sub = ap.add_subparsers(dest='cmd', required=True)
    p = sub.add_parser('prep')
    p.add_argument('--source', default=None, help='local TIGER roads zip/shapefile instead of the default')
    args = ap.parse_args(argv)
    prep(args.data_dir, args.source)
    return 0


if __name__ == '__main__':
    sys.exit(main())
