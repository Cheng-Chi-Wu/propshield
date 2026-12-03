import io
import logging
import os
import re
from datetime import datetime, timezone
from html import escape
from docx import Document
from docx.enum.text import WD_BREAK
from docx.shared import Inches
from reportlab.lib import colors
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Image as PdfImage, KeepTogether, PageBreak, SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle

log = logging.getLogger(__name__)

NOTICE = ('Preliminary due diligence screening only. Scores are not insurance quotes, '
          'coverage eligibility determinations, or guarantees of premium savings. '
          'Confirm findings and mitigation costs with qualified local professionals and insurers.')

# Characters XML 1.0 forbids; python-docx raises on them and a CSV can carry them.
_XML_INVALID = re.compile('[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]')

def clean(text):
    return _XML_INVALID.sub('', text)

def fmt(value):
    """Report form of a metric/attribute value: floats to at most 2 decimals."""
    if isinstance(value, float):
        return ('%.2f' % value).rstrip('0').rstrip('.')
    return str(value)

# ReportLab's built-in Helvetica has no CJK glyphs, so Chinese/Japanese/Korean
# text (e.g. a property name from the CSV) would print as empty boxes. Runs of
# CJK characters are switched to a TrueType font that is embedded (subset) in
# the PDF, so every viewer shows the right characters. Set PROPSHIELD_CJK_FONT
# to a .ttf/.ttc with TrueType outlines; otherwise common system fonts are tried.
# Last resort is ReportLab's built-in CID font, which is NOT embedded: Acrobat
# renders it, but macOS Preview substitutes wrong glyphs.
_CJK_FONT_CANDIDATES = [
    os.environ.get('PROPSHIELD_CJK_FONT', ''),
    '/System/Library/Fonts/Supplemental/Arial Unicode.ttf',              # macOS
    '/Library/Fonts/Arial Unicode.ttf',
    '/usr/share/fonts/truetype/arphic/uming.ttc',                         # Debian/Ubuntu fonts-arphic-uming
    '/usr/share/fonts/truetype/wqy/wqy-microhei.ttc',                     # fonts-wqy-microhei
    'C:/Windows/Fonts/msjh.ttc',                                          # Microsoft JhengHei
]

# A font only qualifies if it has glyphs for these (Traditional + Simplified
# Chinese, Japanese kana, Korean hangul samples); otherwise text would silently
# render as blank/notdef boxes.
CJK_COVERAGE_SAMPLE = '橡樹公寓國際中文简体万あア한'

def _register_cjk_font(candidates):
    for path in candidates:
        if path and os.path.isfile(path):
            try:
                font = TTFont('PropShieldCJK', path)
            except Exception as exc:  # e.g. CFF-outline OpenType, which ReportLab cannot embed
                log.warning('CJK font %s unusable for PDF: %s', path, exc)
                continue
            missing = [c for c in CJK_COVERAGE_SAMPLE if ord(c) not in font.face.charToGlyph]
            if missing:
                log.warning('CJK font %s lacks glyphs for %s; skipped', path, ''.join(missing))
                continue
            pdfmetrics.registerFont(font)
            return 'PropShieldCJK', True, font.face.charToGlyph
    log.warning('No embeddable CJK font found; PDF falls back to non-embedded MSung-Light '
                '(correct in Adobe Acrobat, wrong glyphs in macOS Preview). '
                'Set PROPSHIELD_CJK_FONT to a TrueType font path.')
    pdfmetrics.registerFont(UnicodeCIDFont('MSung-Light'))
    return 'MSung-Light', False, None

CJK_FONT, CJK_FONT_EMBEDDED, _CJK_CMAP = _register_cjk_font(_CJK_FONT_CANDIDATES)
# BMP CJK blocks plus supplementary Han (Extension B and later, U+20000-U+3134F).
_CJK_RUN = re.compile('[\\u2e80-\\u9fff\\uac00-\\ud7af\\uf900-\\ufaff\\ufe30-\\ufe4f\\uff00-\\uffef'
                      '\\U00020000-\\U0003134f]+')

def missing_glyphs(text):
    """CJK characters in `text` the embedded font cannot draw (empty if unknown/CID)."""
    if _CJK_CMAP is None:
        return ''
    return ''.join(c for run in _CJK_RUN.findall(text) for c in run if ord(c) not in _CJK_CMAP)

def pdf_markup(text):
    return _CJK_RUN.sub(lambda m: '<font name="%s">%s</font>' % (CJK_FONT, m.group(0)), escape(text))

MAX_LISTED_CODEPOINTS = 20  # keeps the note to a few lines on page one

def pdf_font_notices(texts):
    """First-page notes for CJK text this PDF may not show correctly.

    Written in ASCII (code points, not the characters) so the note itself is
    always legible whatever font problem it describes.
    """
    notes = []
    if not CJK_FONT_EMBEDDED and any(_CJK_RUN.search(t) for t in texts):
        notes.append('Note: Chinese/Japanese/Korean text in this PDF uses a font that is not embedded; '
                     'some viewers (e.g. macOS Preview) show wrong characters. '
                     'Use the Word export for exact text.')
    missing = list(dict.fromkeys(c for t in texts for c in missing_glyphs(t)))
    if missing:
        shown = ', '.join('U+%04X' % ord(c) for c in missing[:MAX_LISTED_CODEPOINTS])
        more = len(missing) - MAX_LISTED_CODEPOINTS
        notes.append('Note: use the Word export for exact text. The PDF font cannot draw %d character(s), '
                     'which appear blank below: %s%s.' % (len(missing), shown,
                                                          ' and %d more' % more if more > 0 else ''))
    return notes

def sections(portfolio):
    for title, lines in _sections(portfolio):
        yield clean(title), [clean(line) for line in lines]

def _sections(portfolio):
    meta = portfolio.request_metadata
    yield 'PropShield AI | Climate Due Diligence Appendix', [
        'Portfolio (name as submitted): ' + meta.portfolio_name,
        'Report generated at: ' + datetime.now(timezone.utc).isoformat(timespec='seconds'),
        'Properties: ' + str(meta.total_properties), NOTICE]
    for p in portfolio.properties:
        lines = ['Address: ' + p.address, 'Assessment status: ' + p.status.upper()]
        if p.attestation:
            lines.append('Assessment issued at: %s (server-signed)' % p.attestation.issued_at)
        if p.coordinates:
            lines.append('Coordinates: %.6f, %.6f' % (p.coordinates.lat, p.coordinates.lng))
        lines.append('Building: ' + ', '.join('%s: %s' % (k, fmt(v)) for k, v in p.building_attributes.model_dump().items() if v is not None))
        if p.risk_scores:
            s = p.risk_scores
            lines += ['Risk scorecard (0-100): Flood %g | Wildfire %g | Wind/Hail %g | Composite %g' %
                      (s.flood_score, s.wildfire_score, s.wind_hail_score, s.composite_risk_score),
                      'Insurance friction: ' + s.insurance_friction_tier]
            if s.estimated_premium_multiplier:
                lines.append('Provider-supplied premium scenario (unverified): ' + s.estimated_premium_multiplier)
        else:
            lines.append('Risk scorecard: NOT AVAILABLE. Missing assessment data must not be interpreted as low risk.')
        lines += ['Warning: ' + w for w in p.warnings]
        lines += ['Source - %s: %s' % (k, v) for k, v in p.provenance.items()]
        lines += ['Metric - %s: %s' % (k, fmt(v)) for k, v in p.spatial_metrics.items()]
        yield p.property_id + ' | ' + p.property_name, lines

TIERS = ('HIGH', 'ELEVATED', 'LOW')

MAP_TITLE = 'Map exhibit'
NO_MAP_LAYERS = 'Not available: spatial layers are not loaded on this server.'

def map_exhibit(prop, maps):
    """(png bytes or None, text) for one property; `maps` comes from report_map.build_maps."""
    if maps is None:
        return None, NO_MAP_LAYERS
    png, text = maps.get(prop.property_id, (None, 'Not available.'))
    return png, clean(text)

def _map_png_aspect(png):
    from PIL import Image as PILImage
    with PILImage.open(io.BytesIO(png)) as im:
        return im.height / im.width



SUMMARY_TITLE = 'Summary of properties in this export'

def _known_sum(values):
    """(sum of known amounts, how many were known); None entries are missing, not zero."""
    known = [v for v in values if v is not None]
    return sum(known), len(known)

def _amount_line(label, values, unit, units):
    total, known = _known_sum(values)
    if not values:
        return '%s: none' % label
    if known == 0:
        return '%s: unavailable (no %s has an amount)' % (label, unit)
    text = '%s: USD %s' % (label, format(total, ',.0f'))
    if known < len(values):
        text += ' (sum of known amounts; %d of %d %s have one)' % (known, len(values), units)
    return text

def _capex_cell(prop):
    """CapEx for one property: actual total, 'Not estimated', or a partial sum."""
    actions = prop.capex_mitigation_actions
    if not actions:
        return '0 (none triggered)'
    total, known = _known_sum([a.estimated_capex_usd for a in actions])
    if known == 0:
        return 'Not estimated'
    if known < len(actions):
        return '%s + %d not estimated' % (format(total, ',.0f'), len(actions) - known)
    return format(total, ',.0f')

def summary_lines(portfolio):
    """Roll-up of the properties in this export (multi-property exports only)."""
    props = portfolio.properties
    scored = [p for p in props if p.risk_scores]
    counts = {t: sum(1 for p in scored if p.risk_scores.insurance_friction_tier == t) for t in TIERS}
    high = [p for p in scored if p.risk_scores.insurance_friction_tier == 'HIGH']
    lines = ['Covers only the properties included in this export, each verified as issued by this server. '
             'The portfolio name is as submitted with the export request.',
             'Properties: %d (assessed %d, not assessed %d)' % (len(props), len(scored), len(props) - len(scored)),
             'Insurance friction: HIGH %d | ELEVATED %d | LOW %d' % tuple(counts[t] for t in TIERS),
             _amount_line('Replacement cost, all properties',
                          [p.building_attributes.replacement_cost_usd for p in props], 'property', 'properties'),
             _amount_line('Replacement cost in HIGH friction',
                          [p.building_attributes.replacement_cost_usd for p in high], 'property', 'properties'),
             _amount_line('Estimated mitigation CapEx, triggered actions',
                          [a.estimated_capex_usd for p in scored for a in p.capex_mitigation_actions], 'action', 'actions')]
    if len(scored) < len(props):
        lines.append('Not-assessed properties have no scores; missing data must not be read as low risk.')
    return [clean(l) for l in lines]

def summary_rows(portfolio):
    rows = [['ID', 'Property', 'Friction', 'Composite', 'Flood', 'Wildfire', 'Wind/Hail', 'CapEx (USD)']]
    for p in portfolio.properties:
        s = p.risk_scores
        if s:
            rows.append([p.property_id, p.property_name, s.insurance_friction_tier, '%g' % s.composite_risk_score,
                         '%g' % s.flood_score, '%g' % s.wildfire_score, '%g' % s.wind_hail_score, _capex_cell(p)])
        else:
            rows.append([p.property_id, p.property_name, 'NOT ASSESSED', '-', '-', '-', '-', '-'])
    return [[clean(c) for c in r] for r in rows]

def action_rows(prop):
    rows = [['Hazard / Code', 'Mitigation action', 'CapEx (USD)', 'Underwriting impact']]
    for a in prop.capex_mitigation_actions:
        rows.append([a.hazard + ' / ' + a.code, a.action,
                     ('%s (estimate)' % format(a.estimated_capex_usd, ',.0f')) if a.estimated_capex_usd is not None else 'Not estimated',
                     a.underwriting_impact or 'Requires insurer confirmation'])
    return [[clean(cell) for cell in row] for row in rows]

def docx_report(portfolio, maps=None):
    doc = Document()
    multi = len(portfolio.properties) > 1
    for i, (title, lines) in enumerate(sections(portfolio)):
        if i and multi:
            doc.add_paragraph().add_run().add_break(WD_BREAK.PAGE)
        doc.add_heading(title, 0 if i == 0 else 1)
        for line in lines:
            doc.add_paragraph(line)
        if i == 0 and multi:
            doc.add_heading(SUMMARY_TITLE, 1)
            for line in summary_lines(portfolio):
                doc.add_paragraph(line)
            table = doc.add_table(rows=0, cols=8)
            table.style = 'Light Shading Accent 1'
            for row in summary_rows(portfolio):
                for cell, value in zip(table.add_row().cells, row):
                    cell.text = value
        if i:
            prop = portfolio.properties[i - 1]
            doc.add_heading('CapEx mitigation recommendations', 2)
            if not prop.capex_mitigation_actions:
                doc.add_paragraph('No assessed mitigation actions available.')
            else:
                rows = action_rows(prop)
                table = doc.add_table(rows=0, cols=4)
                table.style = 'Light Shading Accent 1'
                for row in rows:
                    for cell, value in zip(table.add_row().cells, row):
                        cell.text = value
            png, text = map_exhibit(prop, maps)
            doc.add_heading(MAP_TITLE, 2)
            if png:
                doc.add_picture(io.BytesIO(png), width=Inches(6.5))
            doc.add_paragraph(text)
    buffer = io.BytesIO()
    doc.save(buffer)
    return buffer.getvalue()

def pdf_report(portfolio, maps=None):
    buffer = io.BytesIO()
    styles = getSampleStyleSheet()
    def para(value, style='BodyText'):
        return Paragraph(pdf_markup(value), styles[style])
    story = []
    secs = list(sections(portfolio))
    texts = [t for title, lines in secs for t in [title, *lines]]
    texts += [cell for prop in portfolio.properties for row in action_rows(prop) for cell in row]
    multi = len(portfolio.properties) > 1
    if multi:
        texts += summary_lines(portfolio) + [c for r in summary_rows(portfolio) for c in r]
    notes = pdf_font_notices(texts)
    for i, (title, lines) in enumerate(secs):
        if i and multi:
            story.append(PageBreak())
        story.append(para(title, 'Title' if i == 0 else 'Heading1'))
        if i == 0:
            for note in notes:
                story += [para(note), Spacer(1, 6)]
        for line in lines:
            story += [para(line), Spacer(1, 6)]
        if i == 0 and multi:
            story.append(para(SUMMARY_TITLE, 'Heading1'))
            for line in summary_lines(portfolio):
                story += [para(line), Spacer(1, 4)]
            small = styles['BodyText'].clone('Small', fontSize=8, leading=10)
            table = Table([[Paragraph(pdf_markup(c), small) for c in r] for r in summary_rows(portfolio)],
                          colWidths=[0.8*inch, 1.95*inch, 0.95*inch, 0.8*inch, 0.5*inch, 0.6*inch, 0.65*inch, 0.75*inch],
                          repeatRows=1)
            table.setStyle(TableStyle([('BACKGROUND', (0,0), (-1,0), colors.lightgrey),
                                       ('VALIGN', (0,0), (-1,-1), 'TOP'),
                                       ('GRID', (0,0), (-1,-1), 0.4, colors.grey)]))
            story.append(table)
        if i:
            prop = portfolio.properties[i - 1]
            story.append(para('CapEx mitigation recommendations', 'Heading2'))
            if prop.capex_mitigation_actions:
                table = Table([[para(c) for c in r] for r in action_rows(prop)],
                              colWidths=[0.9*inch, 2.5*inch, 0.8*inch, 2.3*inch], repeatRows=1)
                table.setStyle(TableStyle([('BACKGROUND', (0,0), (-1,0), colors.lightgrey),
                                           ('VALIGN', (0,0), (-1,-1), 'TOP'),
                                           ('GRID', (0,0), (-1,-1), 0.4, colors.grey)]))
                story.append(table)
            else:
                story.append(para('No assessed mitigation actions available.'))
            png, text = map_exhibit(prop, maps)
            small = styles['BodyText'].clone('MapNote', fontSize=8, leading=10)
            block = [Spacer(1, 4), para(MAP_TITLE, 'Heading2')]
            if png:
                block.append(PdfImage(io.BytesIO(png), width=6.8*inch, height=6.8*inch*_map_png_aspect(png)))
            block.append(Paragraph(pdf_markup(text), small))
            story.append(KeepTogether(block))
    SimpleDocTemplate(buffer, pagesize=(8.5*inch, 11*inch),
                      leftMargin=0.5*inch, rightMargin=0.5*inch).build(story)
    return buffer.getvalue()
