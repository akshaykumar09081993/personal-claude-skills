#!/usr/bin/env node
/*
 * fetch_day.js — FAST data pull for a pick sheet: scrape ONLY the single week that contains a given
 * day, for every customer on the route (or a subset), with login + week-select RETRIES. Writes the
 * same otto-orders.json shape as otto-scraper's dl_orders.js, so pick_sheet.py / pick_sheet_pdf.py
 * read it unchanged — but in ~1/12th the time (one week, not the whole rolling window).
 *
 *   NODE_PATH=~/Documents/claude/node_modules OTTO_USERNAME=.. OTTO_PASSWORD=.. \
 *   OTTO_DATE=Dec-29 OTTO_OUT=./otto-orders.json node fetch_day.js
 *
 * Credentials: env OTTO_USERNAME/OTTO_PASSWORD, else ~/.config/otto/credentials.json (see otto.js).
 * OTTO_DATE   : day prefix as the grid labels it, "Mmm-D" (e.g. Dec-29, Oct-1). REQUIRED.
 * OTTO_OUT    : output JSON (default ./otto-orders.json). Re-runs RESUME (skip customers already done
 *               for the target week), so a store that failed on a stall is picked up on a re-run.
 * OTTO_CUSTOMERS: optional comma-separated customer ids to limit to (e.g. only GR + Walmart stores).
 *
 * Why this is fast: dl_orders.js collects all ~12 weeks × every store (84 full product grids). A pick
 * sheet needs ONE day, which lives in ONE week. We find that week once (cheap: read the day header,
 * don't walk the grid) and then collect just that week per store.
 */
const path = require('path');
const otto = require(path.join(__dirname, '..', '..', 'otto-scraper', 'scripts', 'otto'));
const fs = require('fs');

const OUT = process.env.OTTO_OUT || './otto-orders.json';
const DATE = (process.env.OTTO_DATE || '').trim();
const ONLY = new Set((process.env.OTTO_CUSTOMERS || '').split(',').map(s => s.trim()).filter(Boolean));
const log = (...a) => console.error(new Date().toISOString().slice(11, 19), ...a);
if (!DATE) { log('ERROR: set OTTO_DATE, e.g. OTTO_DATE=Dec-29'); process.exit(2); }

/** connect() but retry OTTO's intermittent blank-render / login failure a few times. */
async function connectWithRetry(label, tries = 4) {
  for (let i = 1; i <= tries; i++) {
    try { return await otto.connect(); }
    catch (e) { log(`  connect ${i}/${tries} failed${label ? ' for ' + label : ''}: ${e.message}`); await new Promise(r => setTimeout(r, 4000)); }
  }
  return null;
}

/** Find the week label whose 7 days include DATE — reads the day header only (no full grid walk). */
async function findWeek(page, has, weeks) {
  for (const wk of weeks) {
    if (!(await otto.selectWeek(page, wk))) continue;
    for (let a = 0; a < 3; a++) {
      await page.waitForTimeout(1000);
      const g = await otto.readGridPage(page);
      if (g && g.days && g.days.length) {
        if (g.days.some(d => d.split(' ')[0] === DATE)) { log(`  ${DATE} is in week ${wk} (${g.days.join(', ')})`); return wk; }
        break;
      }
    }
  }
  return null;
}

async function grabWeek(cust, wk) {
  const conn = await connectWithRetry(cust.name);
  if (!conn) { log('  !! giving up on', cust.name, '(login kept failing)'); return null; }
  const { browser, page, has } = conn;
  try {
    if (!(await otto.waitOrderingHub(page, has))) { log('  hub not ready', cust.name); return null; }
    if (!(await otto.selectCustomer(page, cust.id))) { log('  !! not selectable', cust.name); return null; }
    for (let i = 0; i < 12; i++) { await page.waitForTimeout(1600); if (await has('S.O.') || await has('F.O.')) break; }
    await otto.setPageSize(page, 35);
    let g = null;
    for (let a = 0; a < 3 && !g; a++) {            // retry the SPA's week-select stall
      if (!(await otto.selectWeek(page, wk))) { log('  week select retry', a + 1, cust.name); await otto.clearOverlays(page); continue; }
      const gg = await otto.collectOrderGrid(page, wk);
      if (gg.products && gg.products.length) g = gg;
    }
    if (!g) { log('  no products', cust.name); return null; }
    const colSums = [0, 0, 0, 0, 0, 0, 0];
    for (const p of g.products) p.fo.forEach((v, i) => colSums[i] += v);
    const gd = g.grandDays && g.grandDays.length ? g.grandDays : colSums.map(() => null);
    const mism = colSums.map((s, i) => ({ day: g.days[i], colSum: s, grandTotal: gd[i] }))
      .filter(x => x.grandTotal !== null && x.colSum !== x.grandTotal);
    log(`  ${cust.name}: ${g.products.length} products, ${mism.length === 0 ? 'OK' : 'MISMATCH ' + JSON.stringify(mism)}`);
    return { customerId: cust.id, customerName: cust.name, week: g.week, days: g.days,
      products: g.products, grandDays: g.grandDays, verify: { colSums, ok: mism.length === 0, mismatches: mism } };
  } catch (e) { log('  ERROR', cust.name, e.message); return null; }
  finally { await browser.close().catch(() => {}); }
}

(async () => {
  const data = { route: null, capturedAt: new Date().toISOString(), customers: [], weeks: [], records: [] };
  if (fs.existsSync(OUT)) {
    try { const p = JSON.parse(fs.readFileSync(OUT, 'utf8'));
      Object.assign(data, { route: p.route || null, customers: p.customers || [], weeks: p.weeks || [], records: p.records || [] });
    } catch { log('existing OUT unreadable, starting fresh'); }
  }
  const save = () => fs.writeFileSync(OUT, JSON.stringify(data, null, 2));

  // bootstrap: enumerate route/customers/weeks AND find the target week (one session)
  let targetWeek = null;
  { const conn = await connectWithRetry('bootstrap');
    if (!conn) { log('FATAL: could not log in'); process.exit(1); }
    const { browser, page, has } = conn;
    try {
      if (!(await otto.waitOrderingHub(page, has))) { log('FATAL: hub not ready'); process.exit(1); }
      data.route = (await page.locator('mat-select').nth(0).innerText().catch(() => '')).trim();
      data.customers = await otto.listCustomers(page);
      data.weeks = await otto.listWeeks(page);
      log('route', data.route, '| customers', data.customers.length, '| weeks', data.weeks.join(','));
      // select any customer with data so the grid renders, then probe weeks for DATE
      for (const c of data.customers) { if (await otto.selectCustomer(page, c.id)) break; }
      for (let i = 0; i < 12; i++) { await page.waitForTimeout(1500); if (await has('F.O.')) break; }
      await otto.setPageSize(page, 5);
      targetWeek = await findWeek(page, has, data.weeks);
    } finally { await browser.close().catch(() => {}); } }
  if (!targetWeek) { log(`FATAL: no week in the window contains "${DATE}" — check the date (Mmm-D) or refresh the window`); process.exit(1); }
  save();

  const done = new Set(data.records.filter(r => String(r.week) === String(targetWeek)).map(r => r.customerId));
  const todo = data.customers.filter(c => (!ONLY.size || ONLY.has(c.id)) && !done.has(c.id));
  log('target week', targetWeek, '|', todo.length, 'customers to pull:', todo.map(c => c.name).join(' | ') || '(none — all cached)');

  for (const cust of todo) {
    const rec = await grabWeek(cust, targetWeek);
    if (rec) {
      data.records = data.records.filter(r => !(r.customerId === rec.customerId && String(r.week) === String(rec.week)));
      data.records.push(rec); save();
    }
  }
  log('DONE. records:', data.records.length);
})();
