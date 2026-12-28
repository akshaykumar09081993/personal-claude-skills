---
name: otto-pick-sheet
description: >-
  Build a printable per-day PICK SHEET of Bimbo Canada OTTO orders — one printable A4 page grid with
  products (Code + name) down the rows and stores across the columns, each cell the Final Order (F.O.)
  to pick for that product at that store on the chosen day. Use whenever the user asks for a pick
  sheet / pick list / picking sheet / "what to pull for <date>" / a load-out sheet for a delivery day.
  Products that are 0 at every store are dropped; stores can be excluded (e.g. the Sun/Mon Costco
  accounts). Needs the order data JSON first — for ONE day use this skill's FAST `scripts/fetch_day.js`
  (scrapes only the week containing that date, with login retries); the `otto-scraper` `dl_orders.js`
  (all weeks) is the slow fallback. Outputs **PDF** (`pick_sheet_pdf.py`, no Excel needed) or xlsx.
  macOS; requires node+playwright for the pull, python3 + reportlab (PDF) / openpyxl (xlsx).
---

# otto-pick-sheet — printable per-day pick sheet from OTTO orders

Turns captured OTTO order data into a clean, printable **pick sheet** for one delivery day: rows =
products (**Code** + Product name), columns = stores, cells = the **Final Order (F.O.)** quantity to
pick. All-zero products are removed so the sheet only lists what actually needs picking.

## Prereq — get the order data (FAST path)

The pick sheet reads a JSON file of orders (`otto-orders.json`). For a **single day**, use this skill's
`scripts/fetch_day.js` — it scrapes **only the one week that contains your date** for every store (not
all ~12 weeks), and retries OTTO's intermittent blank-render login + week-select stalls automatically.
This is ~1/12th the work of a full scrape (minutes, not ~40 min):

```bash
NODE_PATH=~/Documents/claude/node_modules \
  OTTO_DATE=Dec-29 OTTO_OUT=./otto-orders.json \
  node scripts/fetch_day.js
# creds: env OTTO_USERNAME/OTTO_PASSWORD, else ~/.config/otto/credentials.json
# OTTO_CUSTOMERS=60453599,60454025,60454695,60454730  # optional: only these store ids
```

- **Resumes**: re-running skips stores already captured for that week, so if OTTO stalls on one store
  (it does — big Angular grids randomly blank-render), just run it again and it finishes the rest.
- Run it in the **background** and poll the log; a 7-store pull is ~4–6 min. Don't kill it with `pkill`
  — the node process can detach from the harness wrapper and keep writing the file (clobbering any
  manual edits). Let it finish, or check `pgrep -fl fetch_day` first.
- If you pass `OTTO_CUSTOMERS`, it still needs ~45s at the start to find which week holds the date.

**Slow fallback — whole window** (only when you need many different days): `otto-scraper`'s
`scripts/dl_orders.js` captures all customers × all ~12 weeks. The JSON then covers every day in the
window, so changing `--date` afterward is a pure local transform with no re-scrape.

```bash
NODE_PATH=~/Documents/claude/node_modules OTTO_USERNAME=.. OTTO_PASSWORD=.. \
  OTTO_OUT=./otto-orders.json node <otto-scraper>/scripts/dl_orders.js
```

## Build the pick sheet

**PDF (default, print-ready, no Excel/LibreOffice needed)** — use `pick_sheet_pdf.py` (reportlab):

```bash
python3 scripts/pick_sheet_pdf.py --date Dec-29 \
  --data otto-orders.json \
  --out PickSheet_Dec-29.pdf \
  --exclude 1193808,1193811 \      # leave out columns (e.g. DL/holding accounts, SUN/MON Costco)
  --drop-empty-stores              # drop columns that are 0 all day
```

**xlsx** — same flags, via `pick_sheet.py` (openpyxl), if the user wants an editable spreadsheet:

```bash
python3 scripts/pick_sheet.py --date Oct-1 \
  --data otto-orders.json --out PickSheet_Oct-1.xlsx \
  --exclude 1193808,1193811 --group costco
```

Both scripts take the **same flags** (`--date --data --out --exclude --group --drop-empty-stores`) and
identical product/store logic. Users almost always want the **PDF** — do NOT round-trip xlsx→PDF through
Excel/LibreOffice (Excel AppleScript `save as PDF` frequently times out / blocks on first launch);
render the PDF directly with `pick_sheet_pdf.py`.

| Flag | Meaning |
|---|---|
| `--date` | Day to pick, matched against the day-label prefix (e.g. `Oct-1`, `Sep-27`). The right week is found automatically. |
| `--data` | Orders JSON from `dl_orders.js` (default `otto-orders.json`). |
| `--out`  | Output `.xlsx` (default `PickSheet_<date>.xlsx`). |
| `--exclude` | Comma-separated **customer ids** to leave out of the columns. |
| `--group` | `none` (default) = one sheet. `costco` = a **"Costco"** sheet (stores with COSTCO in the name) + an **"Other stores"** sheet for the rest; each sheet drops products that are 0 across *its own* stores. |
| `--drop-empty-stores` | Drop any store **column** whose total is 0 for the whole day (e.g. the DST holding account). |

Store columns are ordered by location (first appearance), and within a location **DL comes before GR**
(so DL/deli sits left of the grocery column for the same store).

### What you get
- One worksheet per group (see `--group`), each **A4 landscape, fit-to-one-page-wide, header row repeats on every printed page**,
  gridlines on, narrow margins, footer with page numbers — ready to **File ▸ Print** as-is.
- **Black-&-white-print friendly**: no bright colors — light-grey header/TOTAL bands, **crisp Arial**,
  order quantities in **bold black** (slightly larger) so they stand out, zeros in faint grey so the
  real picks pop, thin grey gridlines.
- Columns: `Code | Product | <store…> | Total`; a bold **TOTAL** row sums each store column.
- **Code = the Bimbo article code** (2nd part of the sku, always present). The product name's leading
  material number is stripped from the description (handles both `1290542 NAME` and glued `197085NAME`).
- **Rows sorted by Code number** (ascending); dropped when the product is 0 at every included store that day.
- Store columns ordered by location with **DL before GR**; only stores with data that day appear
  (minus `--exclude`, and minus all-zero stores when `--drop-empty-stores`).

## Route 1702 store ids (saves a lookup)
| id | store | notes |
|---|---|---|
| 1054103 | Sparklinx Group | route **holding account** — usually all-zero, exclude it |
| 60453599 | GR Herring Cove Sobeys | grocery |
| 60453602 | DL Herring Cove Sobeys | deli |
| 60453666 | DL SOBEYS 881 HALIFAX | deli |
| 60454025 | GR SOBEYS 881 HALIFAX | grocery (this is the sale store, "GR SOBEYS 881") |
| 60454695 | Mumford Walmart | |
| 60454730 | Chain lake Walmart | |

For a **"GR + Walmarts only"** sheet (common request): `--exclude 1054103,60453602,60453666`.

## Gotchas
- `--date` must match how the grid labels the day (`Mmm-D`, e.g. `Dec-29` / `Oct-1`, not `December 29`).
  Run without a valid date and the script lists nothing — check the labels in the JSON (`records[].days`).
- OTTO's SPA **randomly blank-renders** during a scrape and can drop the last store(s) of a run
  (`fetch_day.js` logs `week select failed` / `no products`). It resumes — just run `fetch_day.js`
  again and it fills the gaps. Verify coverage before building: every wanted store id should have a
  record whose `days` contains your date.
- A store with orders of 0 for the whole day still shows as a column (all zeros) — add its id to
  `--exclude`, or use `--drop-empty-stores`.
- Find customer ids in the JSON (`customers[].id`), the table above, or the scraper log.
