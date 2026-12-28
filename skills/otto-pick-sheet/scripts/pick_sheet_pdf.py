#!/usr/bin/env python3
"""pick_sheet_pdf.py — build a per-day PICK SHEET as a PRINT-READY PDF (no Excel/LibreOffice needed).

Same inputs/semantics as pick_sheet.py (rows=products Code+Product, columns=stores, cells=Final Order
for the day; all-zero products dropped; --exclude / --drop-empty-stores / --group costco). Renders a
landscape A4 PDF with reportlab so the result is directly printable without opening a spreadsheet app.

Usage:
    python3 pick_sheet_pdf.py --date Dec-29 [--data otto-orders.json] [--out PickSheet.pdf]
                              [--exclude 1054103,60453602] [--group costco] [--drop-empty-stores]
Requires: reportlab
"""
import json, sys, argparse, re
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.units import mm
from reportlab.lib import colors
from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer, PageBreak
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.pdfbase.pdfmetrics import stringWidth

ap = argparse.ArgumentParser()
ap.add_argument('--date', required=True, help='day prefix, e.g. Dec-29')
ap.add_argument('--data', default='otto-orders.json')
ap.add_argument('--out', default=None)
ap.add_argument('--exclude', default='', help='comma-separated customer ids to leave out')
ap.add_argument('--group', default='none', choices=['none', 'costco'])
ap.add_argument('--drop-empty-stores', action='store_true')
args = ap.parse_args()

data = json.load(open(args.data))
records = data.get('records', [])
exclude = {x.strip() for x in args.exclude.split(',') if x.strip()}
DATE = args.date.strip()
OUT = args.out or f'PickSheet_{DATE}.pdf'

def day_index(days):
    for i, d in enumerate(days):
        if d and d.split()[0] == DATE:
            return i
    return -1

def codes(pr):
    name = pr.get('name', '') or ''
    m = re.match(r'^(\d+)\s*(.*)$', name)
    material, desc = (m.group(1), m.group(2)) if m else ('', name)
    sku = pr.get('sku', '') or ''
    upc, bimbo = ([s.strip() for s in sku.split(' - ', 1)] if ' - ' in sku else [sku.strip(), ''])
    code = pr.get('bimboCode') or bimbo or pr.get('code') or material
    return code, (pr.get('description') or desc)

store_order = [c for c in data.get('customers', []) if c['id'] not in exclude]

products = {}
full_day_label = None
stores_with_data = []
for rec in records:
    if rec['customerId'] in exclude:
        continue
    di = day_index(rec['days'])
    if di < 0:
        continue
    if rec['customerId'] not in stores_with_data:
        stores_with_data.append(rec['customerId'])
    full_day_label = rec['days'][di]
    for pr in rec['products']:
        code, desc = codes(pr)
        key = code or desc
        qty = pr['fo'][di] if di < len(pr['fo']) else 0
        p = products.setdefault(key, {'code': code, 'desc': desc, 'vals': {}})
        p['vals'][rec['customerId']] = p['vals'].get(rec['customerId'], 0) + (qty or 0)

if full_day_label is None:
    sys.exit(f'No records contain day "{DATE}". Check the date or the data file.')

cols_all = [c for c in store_order if c['id'] in stores_with_data]
if args.drop_empty_stores:
    cols_all = [c for c in cols_all
                if sum(p['vals'].get(c['id'], 0) for p in products.values()) > 0]

def _locnum(name):
    k = re.sub(r'^\s*(DL|GR)\b', '', name, flags=re.I)
    k = re.sub(r'\bDELI\b', '', k, flags=re.I)
    k = re.sub(r"[^a-z0-9]+", " ", k.lower()).strip()
    return k or name.lower()
def _typerank(name):
    u = name.upper().lstrip()
    return 0 if u.startswith('DL') else 1 if u.startswith('GR') else 2
_loc_order = {}
for c in cols_all:
    k = _locnum(c['name'])
    if k not in _loc_order: _loc_order[k] = len(_loc_order)
cols_all.sort(key=lambda c: (_loc_order[_locnum(c['name'])], _typerank(c['name'])))

styles = getSampleStyleSheet()
title_style = ParagraphStyle('t', parent=styles['Title'], fontName='Helvetica-Bold', fontSize=13, spaceAfter=4)
hdr_style = ParagraphStyle('h', fontName='Helvetica-Bold', fontSize=7.5, leading=8.5, alignment=1, textColor=colors.black)
prod_style = ParagraphStyle('p', fontName='Helvetica', fontSize=7.5, leading=8.5)

def story_for(title, cols_stores):
    rows = []
    for p in products.values():
        total = sum(p['vals'].get(c['id'], 0) for c in cols_stores)
        if total > 0:
            rows.append((p, total))
    def _code_key(p):
        c = (p['code'] or '').strip()
        return (0, int(c), '') if c.isdigit() else (1, 0, c)
    rows.sort(key=lambda x: _code_key(x[0]))
    if not rows:
        return []

    # Product names render on a SINGLE line (no wrapping): plain strings, with the Product-column font
    # auto-shrunk just enough that the longest name fits the column width at the chosen widths.
    nstores = len(cols_stores)
    avail = landscape(A4)[0] - 16 * mm
    code_w, tot_w, min_store_w, pad = 13 * mm, 13 * mm, 15 * mm, 5
    max_prod_w = avail - code_w - tot_w - nstores * min_store_w   # cap so stores still fit the page
    names = [p['desc'] or '' for p, _ in rows]
    wpp = max((stringWidth(n, 'Helvetica', 1) for n in names), default=1)   # longest name width per 1pt
    prod_fs = 8.0
    while prod_fs > 5.5 and wpp * prod_fs > (max_prod_w - pad):
        prod_fs -= 0.25
    prod_w = min(max_prod_w, wpp * prod_fs + pad)
    store_w = max(min_store_w, (avail - code_w - prod_w - tot_w) / max(nstores, 1))
    col_widths = [code_w, prod_w] + [store_w] * nstores + [tot_w]

    header = ['Code', 'Product'] + [Paragraph(c['name'], hdr_style) for c in cols_stores] + ['Total']
    tbl = [header]
    store_totals = [0] * len(cols_stores)
    for p, total in rows:
        line = [p['code'], p['desc']]                     # Product = plain string -> one line, no wrap
        for k, c in enumerate(cols_stores):
            v = p['vals'].get(c['id'], 0); store_totals[k] += v
            line.append(str(v) if v else '')
        line.append(str(total))
        tbl.append(line)
    tbl.append(['', 'TOTAL'] + [str(t) for t in store_totals] + [str(sum(store_totals))])

    t = Table(tbl, colWidths=col_widths, repeatRows=1)
    st = [
        ('FONT', (0, 0), (-1, 0), 'Helvetica-Bold', 7.5),
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#D9D9D9')),
        ('BACKGROUND', (0, -1), (-1, -1), colors.HexColor('#D9D9D9')),
        ('FONT', (0, -1), (-1, -1), 'Helvetica-Bold', 8),
        ('FONT', (0, 1), (0, -2), 'Helvetica', min(prod_fs, 7.5)),   # Code
        ('FONT', (1, 1), (1, -2), 'Helvetica', prod_fs),             # Product (auto-fit, one line)
        ('FONT', (2, 1), (-1, -2), 'Helvetica-Bold', 8.5),          # quantities bold
        ('ALIGN', (2, 0), (-1, -1), 'CENTER'),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('GRID', (0, 0), (-1, -1), 0.4, colors.HexColor('#808080')),
        ('ROWBACKGROUNDS', (0, 1), (-1, -2), [colors.white, colors.HexColor('#F5F5F5')]),
        ('TOPPADDING', (0, 0), (-1, -1), 1.5),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 1.5),
    ]
    t.setStyle(TableStyle(st))
    return [Paragraph(f'PICK SHEET — {full_day_label} — {title}   (Route {data.get("route","")})', title_style),
            Spacer(1, 2 * mm), t]

doc = SimpleDocTemplate(OUT, pagesize=landscape(A4),
                        leftMargin=8 * mm, rightMargin=8 * mm, topMargin=8 * mm, bottomMargin=8 * mm,
                        title=f'Pick Sheet {DATE}')
story = []
summary = []
if args.group == 'costco':
    costco = [c for c in cols_all if 'COSTCO' in c['name'].upper()]
    other = [c for c in cols_all if 'COSTCO' not in c['name'].upper()]
    for title, stores in [('Costco', costco), ('Other stores', other)]:
        s = story_for(title, stores)
        if s:
            if story: story.append(PageBreak())
            story += s; summary.append((title, stores))
else:
    s = story_for(f'Pick {DATE}', cols_all)
    story += s; summary.append((f'Pick {DATE}', cols_all))

doc.build(story)
print('wrote', OUT, '| day:', full_day_label)
for title, stores in summary:
    print(f'  [{title}] {len(stores)} stores: ' + ', '.join(c['name'] for c in stores))
