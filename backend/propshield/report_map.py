"""Map exhibit for the due-diligence appendix, drawn from the scoring layers.

The map is rendered on the server from the same prepared layers that
`spatial_lookup` scored (FEMA NFHL flood zones and BFE lines, CAL FIRE FHSZ,
Microsoft building footprints), at the property's server-signed coordinates.
Nothing comes from the browser, so the exhibit cannot disagree with the
numbers next to it and cannot be swapped by a caller.

Two panels: the site (about 300 m across: footprints, the 100 ft structure
buffer, the nearest-building line) and the surroundings (4 km: hazard zones).
Road centrelines (Census TIGER/Line, reference only, see reference_roads.py)
are drawn above the hazard tint and below the buildings when a road revision is published; there are no street
names. The caption names the road revision separately from the scored layers.
"""

from __future__ import annotations

import io
import logging
import os
from dataclasses import dataclass

import reportlab
from PIL import Image, ImageDraw, ImageFont
from shapely.geometry import LineString, MultiLineString, MultiPolygon, Point, Polygon, box
from shapely import clip_by_rect, make_valid
from shapely.ops import nearest_points

from .spatial import DENSITY_BUFFER_FT, FT_PER_M, SpatialIndex

# Layout (pixels). Printed at ~7 in wide in the PDF. Height grows with the legend rows.
W = 1500
LEGEND_ROW_H = 34
PAD = 24
TITLE_H = 40
PANEL_TOP = PAD + TITLE_H
PANEL_H = 720
SITE_W = 880
CTX_W = W - 3 * PAD - SITE_W
LEGEND_TOP = PANEL_TOP + PANEL_H + 18

SITE_SPAN_M = 300.0     # default site panel width in metres
MAX_SITE_SPAN_M = 2000.0  # widest site panel: stays inside the 1 km footprint search radius
CONTEXT_SPAN_M = 4000.0  # context panel width in metres

# Colours match the web app's hazard palette.
PAPER = (250, 251, 251, 255)
PANEL_BG = (238, 241, 242, 255)
INK = (27, 42, 53, 255)
MUTED = (96, 110, 118, 255)
RULE = (190, 198, 202, 255)
FLOOD_SFHA = (31, 95, 158, 110)
FLOOD_MODERATE = (31, 95, 158, 45)
FIRE = {'Very High': (179, 51, 43, 105), 'High': (217, 120, 45, 95), 'Moderate': (227, 178, 60, 90)}
BUILDING = (201, 207, 210, 255)
BUILDING_EDGE = (138, 148, 153, 255)
TARGET = (27, 42, 53, 255)
BUFFER = (185, 122, 14, 255)
NEIGHBOR = (179, 51, 43, 255)
BFE = (107, 79, 160, 255)
SITE_BOX = (27, 42, 53, 255)
OUTSIDE_FILL = (120, 130, 136, 70)
OUTSIDE_LINE = (110, 120, 126, 255)
ROAD = (255, 255, 255, 255)
ROAD_CASING = (150, 160, 166, 255)
# (casing width, fill width) in px per TIGER MTFCC class.
ROAD_WIDTH_SITE = {'S1100': (11, 9), 'S1200': (9, 7), 'S1400': (7, 5), 'S1630': (7, 5)}
ROAD_WIDTH_CTX = {'S1100': (6, 4), 'S1200': (5, 3)}

log = logging.getLogger(__name__)

_FONT_DIR = os.path.join(os.path.dirname(reportlab.__file__), 'fonts')


def _font(size, bold=False):
    return ImageFont.truetype(os.path.join(_FONT_DIR, 'VeraBd.ttf' if bold else 'Vera.ttf'), size)


class MapUnavailable(Exception):
    """The exhibit cannot be drawn; the message goes into the report."""


@dataclass
class _Frame:
    """Maps UTM metres to pixels for one panel (north up, square pixels)."""
    x0: float
    y0: float
    w: int
    h: int
    cx: float
    cy: float
    span_m: float

    @property
    def scale(self):
        return self.w / self.span_m

    @property
    def bounds(self):
        half_w, half_h = self.span_m / 2, self.h / self.scale / 2
        return box(self.cx - half_w, self.cy - half_h, self.cx + half_w, self.cy + half_h)

    def px(self, x, y):
        return (self.x0 + (x - self.cx) * self.scale + self.w / 2,
                self.y0 + (self.cy - y) * self.scale + self.h / 2)


def _polygons(geom):
    if geom.is_empty:
        return []
    if isinstance(geom, Polygon):
        return [geom]
    if isinstance(geom, MultiPolygon):
        return list(geom.geoms)
    return [g for part in getattr(geom, 'geoms', []) for g in _polygons(part)]


def _lines(geom):
    if geom.is_empty:
        return []
    if isinstance(geom, LineString):
        return [geom]
    if isinstance(geom, MultiLineString):
        return list(geom.geoms)
    return [g for part in getattr(geom, 'geoms', []) for g in _lines(part)]


def _fill_layer(img, frame, geoms, colour, outline=None, width=1):
    """Draw polygons (holes respected) on their own layer, then composite."""
    layer = Image.new('RGBA', img.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    rect = frame.bounds.bounds
    for g in geoms:
        # clip_by_rect is fast and does not raise on invalid input (some NFHL polygons
        # self-intersect); only the small clipped piece is repaired.
        g = clip_by_rect(g, *rect)
        if not g.is_valid:
            g = make_valid(g)
        for poly in _polygons(g):
            d.polygon([frame.px(x, y) for x, y in poly.exterior.coords], fill=colour, outline=outline, width=width)
            for hole in poly.interiors:
                d.polygon([frame.px(x, y) for x, y in hole.coords], fill=(0, 0, 0, 0))
    img.alpha_composite(layer)


def _dashed(d, pts, colour, width=3, dash=14, gap=9):
    import math
    for (x1, y1), (x2, y2) in zip(pts, pts[1:]):
        seg = math.hypot(x2 - x1, y2 - y1)
        pos, on = 0.0, True
        while pos < seg:
            step = min(dash if on else gap, seg - pos)
            if on:
                a, b = pos / seg, (pos + step) / seg
                d.line([(x1 + (x2 - x1) * a, y1 + (y2 - y1) * a), (x1 + (x2 - x1) * b, y1 + (y2 - y1) * b)],
                       fill=colour, width=width)
            pos += step
            on = not on


def _flood_colour(zone):
    z = str(zone).upper()
    if z.startswith(('A', 'V')):
        return FLOOD_SFHA
    if 'SHADED' in z and 'UNSHADED' not in z or z in ('X500', 'B'):
        return FLOOD_MODERATE
    return None


def _draw_hazards(img, frame, layers):
    flood = layers.get('fema_flood')
    if flood is not None and len(flood):
        for colour in (FLOOD_MODERATE, FLOOD_SFHA):
            geoms = [g for g, z in zip(flood.geometry, flood['zone']) if _flood_colour(z) == colour]
            _fill_layer(img, frame, geoms, colour)
    fire = layers.get('wildfire_fhsz')
    if fire is not None and len(fire):
        for cls in ('Moderate', 'High', 'Very High'):
            geoms = [g for g, c in zip(fire.geometry, fire['hazard_class']) if str(c) == cls]
            _fill_layer(img, frame, geoms, FIRE[cls])


def _extent_polygon(index, layers, crs):
    """Area (UTM) inside every listed layer's prepared extent, or None if none recorded."""
    import geopandas as gpd
    area = None
    for layer in layers:
        ext = index.prepared_extent(layer)
        if not ext:
            continue
        poly = gpd.GeoSeries([box(*ext).segmentize(0.01)], crs=4326).to_crs(crs).iloc[0]
        area = poly if area is None else area.intersection(poly)
    return area


def _mask_outside(img, frame, area):
    """Hatch the part of the panel outside the prepared data area. True if anything was hatched."""
    if area is None:
        return False
    outside = frame.bounds.difference(area)
    if outside.is_empty or outside.area < 1:
        return False
    _fill_layer(img, frame, [outside], OUTSIDE_FILL)
    layer = Image.new('RGBA', img.size, (0, 0, 0, 0))
    hatch = ImageDraw.Draw(layer)
    for k in range(-img.size[1], img.size[0], 18):
        hatch.line([(k, img.size[1]), (k + img.size[1], 0)], fill=OUTSIDE_LINE, width=1)
    mask = Image.new('L', img.size, 0)
    md = ImageDraw.Draw(mask)
    for poly in _polygons(outside):
        md.polygon([frame.px(x, y) for x, y in poly.exterior.coords], fill=255)
        for hole in poly.interiors:
            md.polygon([frame.px(x, y) for x, y in hole.coords], fill=0)
    img.paste(layer, (0, 0), Image.composite(layer, Image.new('RGBA', img.size), mask).getchannel('A'))
    return True


def _scale_bar(d, frame, length_m, label):
    x = frame.x0 + 16
    y = frame.y0 + frame.h - 22
    px = length_m * frame.scale
    d.rectangle([x - 6, y - 26, x + px + 12 + d.textlength(label, font=_font(16)), y + 10], fill=(255, 255, 255, 220))
    d.line([(x, y), (x + px, y)], fill=INK, width=4)
    for xx in (x, x + px):
        d.line([(xx, y - 8), (xx, y + 4)], fill=INK, width=3)
    d.text((x + px + 8, y - 12), label, fill=INK, font=_font(16))


def _north(d, frame):
    x, y = frame.x0 + frame.w - 34, frame.y0 + 18
    d.polygon([(x, y), (x - 11, y + 30), (x, y + 23), (x + 11, y + 30)], fill=INK)
    # Panels are drawn in UTM, so the arrow is grid north (within ~1 degree of true north here).
    label = 'Grid N'
    d.text((x - d.textlength(label, font=_font(14, True)) / 2, y + 32), label, fill=INK, font=_font(14, True))


def _over(colour, bg):
    """Opaque colour of `colour` (RGBA) composited over `bg`, for legend swatches."""
    a = colour[3] / 255
    return tuple(round(c * a + b * (1 - a)) for c, b in zip(colour[:3], bg[:3])) + (255,)


def _legend_layout(items):
    """[(x, y, item)] with wrapping decided before painting, and the number of rows."""
    f = _font(17)
    meas = ImageDraw.Draw(Image.new('RGBA', (1, 1)))
    x, y, rows, out = PAD, LEGEND_TOP, 1, []
    for item in items:
        width = 34 + meas.textlength(item[2], font=f)
        if x > PAD and x + width > W - PAD:
            x, y, rows = PAD, y + LEGEND_ROW_H, rows + 1
        out.append((x, y, item))
        x += width + 30
    return out, rows


def _legend(d, layout):
    f = _font(17)
    for x, y, (kind, colour, label) in layout:
        if kind == 'fill':
            d.rectangle([x, y + 2, x + 26, y + 20], fill=_over(colour, PANEL_BG), outline=RULE)
        elif kind == 'line':
            d.line([(x, y + 11), (x + 26, y + 11)], fill=colour, width=4)
        elif kind == 'dash':
            _dashed(d, [(x, y + 11), (x + 26, y + 11)], colour, width=3, dash=7, gap=4)
        elif kind == 'dot':
            _marker(d, x + 13, y + 11, 9)
        elif kind == 'road':
            d.line([(x, y + 11), (x + 26, y + 11)], fill=ROAD_CASING, width=9)
            d.line([(x, y + 11), (x + 26, y + 11)], fill=ROAD, width=7)
        elif kind == 'box':
            d.rectangle([x + 1, y + 3, x + 25, y + 19], outline=SITE_BOX, width=3)
        elif kind == 'hatch':
            d.rectangle([x, y + 2, x + 26, y + 20], fill=_over(OUTSIDE_FILL, PANEL_BG), outline=RULE)
            for k in range(-18, 27, 7):
                d.line([(x + max(k, 0), y + 2 + max(-k, 0)), (x + min(k + 18, 26), y + 20 - max(k + 18 - 26, 0))],
                       fill=OUTSIDE_LINE, width=1)
        d.text((x + 34, y + 2), label, fill=INK, font=f)


def _marker(d, cx, cy, r):
    """Property location: white disc, ink ring and centre dot (distinct from the red neighbour line)."""
    d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(255, 255, 255, 255), outline=INK, width=3)
    d.ellipse([cx - 2.5, cy - 2.5, cx + 2.5, cy + 2.5], fill=INK)


def _road_overlays(index, panels, crs):
    """Road layers for every panel, or None if any panel's read fails (all-or-nothing).

    `panels`: [(frame, widths)]. Returns (overlays or None, covered, drawn): `covered` is True
    when a road revision is loaded and overlaps at least one panel; `drawn` when at least one
    clipped segment was painted.
    """
    import geopandas as gpd
    roads = getattr(index, 'roads', None)
    if roads is None:
        return None, False, False
    try:
        staged, covered, drawn = [], False, False
        for frame, widths in panels:
            layer = Image.new('RGBA', (frame.w, frame.h), (0, 0, 0, 0))
            env = gpd.GeoSeries([frame.bounds.segmentize(50)], crs=crs).to_crs(4326).total_bounds
            pad = 0.0005
            box4326 = (env[0] - pad, env[1] - pad, env[2] + pad, env[3] + pad)
            if roads.covers_box(*box4326):
                covered = True
                lines = roads.query(*box4326, classes=tuple(widths))
                if len(lines):
                    lines = lines.to_crs(crs)
                    rect = frame.bounds.bounds
                    d = ImageDraw.Draw(layer)
                    order = sorted(widths, key=lambda c: widths[c][1])  # minor roads first
                    for pass_ in (0, 1):  # all casings, then all fills, so junctions merge
                        for cls in order:
                            w = widths[cls][pass_]
                            colour = ROAD_CASING if pass_ == 0 else ROAD
                            for g in lines.geometry[lines['mtfcc'] == cls]:
                                for line in _lines(clip_by_rect(g, *rect)):
                                    if len(line.coords) < 2:
                                        continue
                                    d.line([frame.px(x, y) for x, y in line.coords], fill=colour, width=w,
                                           joint='curve')
                                    drawn = True
            staged.append(layer)
        return staged, covered, drawn
    except Exception:  # reference data only: the hazard exhibit is drawn without roads
        log.exception('Road centrelines could not be drawn; map continues without them')
        return None, False, False


def render_property_map(index: SpatialIndex, lat: float, lng: float) -> tuple[bytes, dict]:
    """PNG bytes of the two-panel exhibit, plus facts for the caption.

    Facts: {"covered": {layer: bool}, "nearest_neighbor_ft": float | None,
    "neighbor_off_map": bool, "outside_extent": bool}.
    Raises MapUnavailable when no map layer covers the point at all.
    """
    if not any(index.covers(lat, lng, layer) for layer in ('fema_flood', 'wildfire_fhsz', 'buildings')):
        raise MapUnavailable('no prepared map layer covers this location')
    has_buildings = index.covers(lat, lng, 'buildings')
    # Same footprint selection as the score (1 km candidate search).
    sel = index.footprint_selection(Point(lng, lat)) if has_buildings else None
    span = SITE_SPAN_M
    if sel is not None:
        # Widen the site panel (up to the 1 km search radius each way) so the assessed building is in view.
        # Farthest footprint vertex from the point, whether or not the point is inside the footprint.
        reach = sel['target'].hausdorff_distance(sel['point'])
        need_w = 2 * reach * 1.15
        need_h = need_w * SITE_W / PANEL_H
        span = min(MAX_SITE_SPAN_M, max(SITE_SPAN_M, need_w, need_h))
    site = index.map_layers(lat, lng, span * 0.75, layers=('fema_flood', 'wildfire_fhsz', 'fema_bfe'))
    ctx = index.map_layers(lat, lng, CONTEXT_SPAN_M * 0.75, layers=('fema_flood', 'wildfire_fhsz'))
    covered = dict(site['covered'], buildings=has_buildings)
    p = site['point']

    sf = _Frame(0, 0, SITE_W, PANEL_H, p.x, p.y, span)
    cf = _Frame(0, 0, CTX_W, PANEL_H, p.x, p.y, CONTEXT_SPAN_M)
    hazard_area = _extent_polygon(index, ('fema_flood', 'wildfire_fhsz'), site['crs'])
    # Both panels' roads are staged first and used only if both reads succeed.
    road_layers, roads_covered, roads_drawn = _road_overlays(
        index, [(sf, ROAD_WIDTH_SITE), (cf, ROAD_WIDTH_CTX)], site['crs'])
    if road_layers is None:
        roads_drawn = False

    # Site panel ------------------------------------------------------------
    site_img = Image.new('RGBA', (SITE_W, PANEL_H), PANEL_BG)
    _draw_hazards(site_img, sf, site)
    if road_layers is not None:  # above hazard tint (roads are narrow), below buildings
        site_img.alpha_composite(road_layers[0])
    d = ImageDraw.Draw(site_img)
    neighbor_ft, neighbor_off_map, target_offset_ft, target_off_map = None, False, None, False
    if sel is not None:
        target_off_map = not sf.bounds.intersects(sel['target'])
        target_offset_ft = sel['target'].distance(sel['point']) * FT_PER_M
        visible = sel['others'][sel['others'].intersects(sf.bounds)]
        _fill_layer(site_img, sf, list(visible.geometry), BUILDING, outline=BUILDING_EDGE)
        _fill_layer(site_img, sf, [sel['target']], TARGET)
        d = ImageDraw.Draw(site_img)
        ring = sel['target'].buffer(DENSITY_BUFFER_FT / FT_PER_M)
        for poly in _polygons(ring):
            _dashed(d, [sf.px(x, y) for x, y in poly.exterior.coords], BUFFER, width=3)
        if sel['neighbor'] is not None:
            a, b = nearest_points(sel['target'], sel['neighbor'])
            neighbor_ft = sel['neighbor_m'] * FT_PER_M
            neighbor_off_map = not sf.bounds.intersects(sel['neighbor'])
            d.line([sf.px(a.x, a.y), sf.px(b.x, b.y)], fill=NEIGHBOR, width=4)
            # Label next to the target end so it stays on the panel even if the neighbour is off it.
            if target_off_map and neighbor_off_map:
                mx, my = 8, PANEL_H - 70
                label = 'Assessed building and nearest building are off map (%.1f ft apart)' % neighbor_ft
            elif target_off_map:
                mx, my = sf.px(b.x, b.y)
                label = 'Nearest building, %.1f ft from the off-map assessed building' % neighbor_ft
            elif neighbor_off_map:
                mx, my = sf.px(a.x, a.y)
                label = 'Nearest building %.1f ft (off map)' % neighbor_ft
            else:
                mx, my = sf.px((a.x + b.x) / 2, (a.y + b.y) / 2)
                label = '%.1f ft' % neighbor_ft
            tw = d.textlength(label, font=_font(17, True))
            lx = max(8, min(mx + 8, SITE_W - tw - 14))
            ly = max(30, min(my, PANEL_H - 60))
            d.rectangle([lx, ly - 26, lx + 8 + tw, ly - 4], fill=(255, 255, 255, 235))
            d.text((lx + 4, ly - 25), label, fill=NEIGHBOR, font=_font(17, True))
    bfe = site.get('fema_bfe')
    if bfe is not None and len(bfe):
        rect = sf.bounds.bounds
        for g, v in zip(bfe.geometry, bfe['bfe_ft']):
            for line in _lines(clip_by_rect(g, *rect)):
                pts = [sf.px(x, y) for x, y in line.coords]
                d.line(pts, fill=BFE, width=3)
                d.text((pts[0][0] + 4, pts[0][1] + 2), 'BFE %g ft' % v, fill=BFE, font=_font(14))
    outside = _mask_outside(site_img, sf, hazard_area)
    d = ImageDraw.Draw(site_img)
    cx, cy = sf.px(p.x, p.y)
    _marker(d, cx, cy, 11)
    if span <= 400:
        _scale_bar(d, sf, 200 / FT_PER_M, '200 ft')
    else:
        _scale_bar(d, sf, 1000 / FT_PER_M, '1000 ft')
    _north(d, sf)

    # Context panel -----------------------------------------------------------
    ctx_img = Image.new('RGBA', (CTX_W, PANEL_H), PANEL_BG)
    _draw_hazards(ctx_img, cf, ctx)
    if road_layers is not None:
        ctx_img.alpha_composite(road_layers[1])
    outside = _mask_outside(ctx_img, cf, hazard_area) or outside
    d = ImageDraw.Draw(ctx_img)
    sb = sf.bounds
    x1, y1 = cf.px(sb.bounds[0], sb.bounds[3])
    x2, y2 = cf.px(sb.bounds[2], sb.bounds[1])
    d.rectangle([x1, y1, x2, y2], outline=SITE_BOX, width=3)
    cx, cy = cf.px(p.x, p.y)
    _marker(d, cx, cy, 9)
    _scale_bar(d, cf, 1609.344 * 0.5, '0.5 mi')
    _north(d, cf)

    legend_items = [
        ('dot', None, 'Property'),
        ('fill', TARGET, 'Assessed building'),
        ('fill', BUILDING, 'Other buildings'),
        ('dash', BUFFER, '100 ft buffer'),
        ('line', NEIGHBOR, 'Nearest building'),
        ('box', None, 'Site panel extent'),
    ] + ([('road', None, 'Road centreline (Census TIGER)')] if roads_drawn else []) + [
        ('fill', FLOOD_SFHA, 'FEMA SFHA (A/V)'),
        ('fill', FLOOD_MODERATE, 'FEMA 0.2% (X shaded)'),
        ('line', BFE, 'BFE line (reference)'),
        ('fill', FIRE['Very High'], 'Fire: Very High'),
        ('fill', FIRE['High'], 'High'),
        ('fill', FIRE['Moderate'], 'Moderate'),
    ] + ([('hatch', None, 'Outside full hazard-data coverage')] if outside else [])
    layout, rows = _legend_layout(legend_items)
    height = LEGEND_TOP + rows * LEGEND_ROW_H + PAD

    img = Image.new('RGBA', (W, height), PAPER)
    site_x, ctx_x = PAD, 2 * PAD + SITE_W
    img.alpha_composite(site_img, (site_x, PANEL_TOP))
    img.alpha_composite(ctx_img, (ctx_x, PANEL_TOP))
    d = ImageDraw.Draw(img)
    for x0, w in ((site_x, SITE_W), (ctx_x, CTX_W)):
        d.rectangle([x0, PANEL_TOP, x0 + w, PANEL_TOP + PANEL_H], outline=RULE, width=2)
    d.text((site_x, PAD + 6), 'Site, %d m across' % round(span), fill=INK, font=_font(22, True))
    d.text((ctx_x, PAD + 6), 'Surroundings, %g km across' % (CONTEXT_SPAN_M / 1000), fill=INK, font=_font(22, True))

    _legend(d, layout)

    buf = io.BytesIO()
    img.convert('RGB').save(buf, 'PNG', optimize=True)
    return buf.getvalue(), {'covered': covered, 'nearest_neighbor_ft': neighbor_ft,
                            'neighbor_off_map': neighbor_off_map, 'outside_extent': outside,
                            'target_offset_ft': target_offset_ft, 'target_off_map': target_off_map,
                            'site_span_m': span, 'roads_covered': roads_covered, 'roads_drawn': roads_drawn,
                            'legend_rows': rows}


LAYER_LABELS = {
    'fema_flood': 'FEMA NFHL flood zones',
    'fema_bfe': 'FEMA NFHL base flood elevations',
    'wildfire_fhsz': 'CAL FIRE FHSZ (via LA County GIS)',
    'buildings': 'Microsoft Building Footprints',
}


def caption(index: SpatialIndex, facts: dict) -> str:
    """Plain-text source and limitation note printed under the exhibit."""
    notes = []
    if facts.get('outside_extent'):
        notes.append('Hatched areas lie outside the area where both the FEMA flood and CAL FIRE layers were '
                     'prepared. Any shading there comes from the layer that does cover it; missing shading '
                     'there is not evidence of no hazard.')
    if facts.get('target_off_map'):
        notes.append('The footprint treated as the assessed building lies outside the site panel.')
    if (facts.get('target_offset_ft') or 0) > 1:
        notes.append('The coordinates do not fall on a building footprint; the nearest footprint, %.0f ft away, '
                     'is treated as the assessed building (as in the score). Verify the location.'
                     % facts['target_offset_ft'])
    if facts.get('neighbor_off_map'):
        notes.append('The scored nearest building lies outside the site panel; its distance is labelled.')
    notes.append('BFE lines are shown for reference. The score uses the closest BFE line within 500 ft and '
                 'reports no margin if that line is on a datum other than NAVD88.')
    roads = getattr(index, 'roads', None)
    if facts.get('roads_drawn') and roads is not None:
        notes.append('Roads: US Census TIGER/Line %s, %s, primary/secondary/local/ramps (downloaded %s, road '
                     'revision %s); reference only, not used for scoring; gaps can reflect coverage or the class '
                     'filter; no street names.' % (roads.meta.get('vintage', ''), roads.meta.get('extract', ''),
                                           (roads.fetched_at or '')[:10] or 'date unknown', roads.revision))
    elif not index.synthetic:
        notes.append('Road centrelines not available at this location; no street basemap.')
    notes.append('North arrow is UTM grid north. Flood boundaries are generalized to about 3 m; not a survey.')
    if index.synthetic:
        return ('Map exhibit drawn from SYNTHETIC SAMPLE LAYERS (offline demo data), not real FEMA, CAL FIRE '
                'or Microsoft data, at the server-signed coordinates. ' + ' '.join(notes))
    parts = []
    for layer, label in LAYER_LABELS.items():
        date = (index.fetched_at.get(layer) or '')[:10]
        if facts['covered'].get(layer):
            parts.append('%s (downloaded %s)' % (label, date or 'date unknown'))
        else:
            parts.append('%s: not available at this location' % label)
    return ('Map exhibit drawn by PropShield at the server-signed coordinates; hazard and building layers are '
            'from the scored layer revision. Sources: ' + '; '.join(parts) + '. ' + ' '.join(notes))


# Each map costs ~0.1-0.3 s and ~40 KB; bound the work one export request can trigger.
MAX_MAPS_PER_EXPORT = 100


def build_maps(index, properties) -> dict:
    """{property_id: (png bytes or None, caption or reason)} for a report export.

    A map is drawn only when the assessment's signed provenance names the layer
    revision currently loaded, so the exhibit always shows what was scored.
    At most MAX_MAPS_PER_EXPORT render attempts are made per export. A failure
    while drawing one property's map is logged and reported for that property
    only; scores and the other maps are unaffected.
    """
    maps = {}
    attempts = 0
    for p in properties:
        if p.status != 'evaluated' or p.coordinates is None:
            maps[p.property_id] = (None, 'Not available: the property was not assessed, so there is no '
                                         'verified location to map.')
            continue
        if p.provenance.get('layer_revision') != index.revision:
            maps[p.property_id] = (None, 'Not available: the map layers on this server differ from the ones '
                                         'used for this assessment. Re-run the analysis to get a matching map.')
            continue
        if attempts >= MAX_MAPS_PER_EXPORT:
            maps[p.property_id] = (None, 'Not included: maps are drawn for the first %d assessed properties of '
                                         'an export. Export a smaller group to get this map.' % MAX_MAPS_PER_EXPORT)
            continue
        attempts += 1
        try:
            png, facts = render_property_map(index, p.coordinates.lat, p.coordinates.lng)
            maps[p.property_id] = (png, caption(index, facts))
        except MapUnavailable as exc:
            maps[p.property_id] = (None, 'Not available: %s.' % exc)
        except Exception:  # isolate one bad geometry/render to its own property
            log.exception('Map exhibit failed for property %s', p.property_id)
            maps[p.property_id] = (None, 'Not available: the map could not be drawn for this property '
                                         '(the error was logged on the server).')
    return maps
