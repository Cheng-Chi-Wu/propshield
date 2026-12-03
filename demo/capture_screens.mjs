// Capture screenshots of the running PropShield workstation, step by step.
//
// Drives the locally installed Google Chrome (headless) over the Chrome
// DevTools Protocol using only Node's built-in fetch/WebSocket — no npm
// packages. Requires the API on :8000 and the frontend on :3000 (see TESTING.md).
//
//   node demo/capture_screens.mjs                 # -> demo/screenshots/*.png
//   node demo/capture_screens.mjs --csv demo/real_portfolio.csv --out /tmp/shots
//
// Exit code 0 = every step reached its expected state; otherwise the failing
// step is printed and the process exits 1 (screenshots taken so far remain).

import { spawn } from 'node:child_process';
import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const here = dirname(fileURLToPath(import.meta.url));
const arg = (name, fallback) => {
  const i = process.argv.indexOf(name);
  return i > 0 ? process.argv[i + 1] : fallback;
};
const APP = arg('--app', 'http://127.0.0.1:3000');
const API = arg('--api', 'http://127.0.0.1:8000');
const CSV = resolve(arg('--csv', join(here, 'la_portfolio.csv')));
const OUT = resolve(arg('--out', join(here, 'screenshots')));
const CHROME = arg('--chrome', '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome');
const PORT = 9333;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function preflight() {
  for (const [name, url] of [['API', `${API}/health`], ['frontend', APP]]) {
    try {
      const res = await fetch(url);
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
    } catch (err) {
      throw new Error(`${name} not reachable at ${url} (${err.message}). Start it first — see TESTING.md.`);
    }
  }
}

async function launchChrome(profile) {
  const proc = spawn(CHROME, [
    '--headless=new', '--hide-scrollbars', '--no-first-run', '--no-default-browser-check',
    `--remote-debugging-port=${PORT}`, `--user-data-dir=${profile}`, '--window-size=1440,900',
    'about:blank',
  ], { stdio: 'ignore' });
  for (let i = 0; i < 50; i++) {
    try {
      const targets = await (await fetch(`http://127.0.0.1:${PORT}/json/list`)).json();
      const page = targets.find((t) => t.type === 'page');
      if (page) return { proc, wsUrl: page.webSocketDebuggerUrl };
    } catch {}
    await sleep(200);
  }
  proc.kill();
  throw new Error(`Chrome did not start (${CHROME}). Pass --chrome <path> if it is installed elsewhere.`);
}

function connect(wsUrl) {
  const ws = new WebSocket(wsUrl);
  let next = 1;
  const pending = new Map();
  ws.onmessage = (ev) => {
    const msg = JSON.parse(ev.data);
    if (msg.id && pending.has(msg.id)) {
      const { ok, fail } = pending.get(msg.id);
      pending.delete(msg.id);
      msg.error ? fail(new Error(msg.error.message)) : ok(msg.result);
    }
  };
  const send = (method, params = {}) =>
    new Promise((ok, fail) => {
      const id = next++;
      pending.set(id, { ok, fail });
      ws.send(JSON.stringify({ id, method, params }));
    });
  return new Promise((ok, fail) => {
    ws.onopen = () => ok({ send, close: () => ws.close() });
    ws.onerror = () => fail(new Error('CDP websocket failed'));
  });
}

async function main() {
  await preflight();
  mkdirSync(OUT, { recursive: true });
  const profile = mkdtempSync(join(tmpdir(), 'propshield-chrome-'));
  const { proc, wsUrl } = await launchChrome(profile);
  const cdp = await connect(wsUrl);
  const evaluate = async (expression) => {
    const r = await cdp.send('Runtime.evaluate', { expression, awaitPromise: true, returnByValue: true });
    if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception?.description || 'page script error');
    return r.result.value;
  };
  const waitFor = async (expression, what, ms = 20000) => {
    const end = Date.now() + ms;
    while (Date.now() < end) {
      if (await evaluate(expression)) return;
      await sleep(250);
    }
    throw new Error(`timed out waiting for: ${what}`);
  };
  const text = (s) => `document.body.innerText.includes(${JSON.stringify(s)})`;
  const click = (selector, contains) =>
    evaluate(`(() => {
      const el = [...document.querySelectorAll(${JSON.stringify(selector)})]
        .find((e) => (e.innerText + ' ' + (e.getAttribute('aria-label') || '')).includes(${JSON.stringify(contains)}));
      if (!el || el.disabled) return false; el.click(); return true;
    })()`);
  const shots = [];
  const shot = async (name, note) => {
    await sleep(2500); // map tiles and FEMA/CAL FIRE overlays
    const { data } = await cdp.send('Page.captureScreenshot', { format: 'png' });
    const file = join(OUT, `${name}.png`);
    writeFileSync(file, Buffer.from(data, 'base64'));
    shots.push(file);
    console.log(`  saved ${file}  — ${note}`);
  };
  // Keyboard helpers (real key events through CDP, so :focus-visible and focus-within apply).
  const key = async (k, shift = false) => {
    const codes = { Tab: 9, Enter: 13, Escape: 27 };
    const base = { key: k, code: k, windowsVirtualKeyCode: codes[k], modifiers: shift ? 8 : 0 };
    await cdp.send('Input.dispatchKeyEvent', { type: 'keyDown', ...base, ...(k === 'Enter' ? { text: '\r' } : {}) });
    await cdp.send('Input.dispatchKeyEvent', { type: 'keyUp', ...base });
    await sleep(80);
  };
  const active = `(() => { const a = document.activeElement; return a ? (a.getAttribute('aria-label') || a.innerText || a.type || a.tagName).trim() : ''; })()`;
  // Tab from the top of the page until `test` (a JS expression on `a` = activeElement) holds.
  const tabTo = async (test, what, max = 80) => {
    await evaluate(`document.activeElement && document.activeElement.blur(); window.scrollTo(0, 0); true`);
    for (let i = 0; i < max; i++) {
      await key('Tab');
      if (await evaluate(`(() => { const a = document.activeElement; return !!a && !!(${test}); })()`)) return;
    }
    throw new Error(`Tab never reached ${what}`);
  };
  const step = async (label, fn) => {
    process.stdout.write(`${label}\n`);
    await fn();
  };

  try {
    await cdp.send('Page.enable');
    await cdp.send('Emulation.setDeviceMetricsOverride', { width: 1440, height: 900, deviceScaleFactor: 1, mobile: false });
    await cdp.send('Page.navigate', { url: APP });
    await waitFor(`document.readyState === 'complete' && !!document.querySelector('input[type=file]')`, 'page load');
    // Start in Chinese (the app remembers the language in localStorage).
    await evaluate(`localStorage.setItem('propshield.lang', 'zh'); true`);
    await cdp.send('Page.reload');
    await waitFor(text('上傳物業清單'), 'Chinese UI');

    await step('1. Home page with built-in demo data', async () => {
      await waitFor(text('內建示範資料'), 'demo-data banner');
      await shot('01-home-demo-zh', 'demo banner, exposure bar, map, scorecard');
    });

    await step('1b. Keyboard pass in demo mode', async () => {
      await tabTo(`a.type === 'file'`, 'the upload control');
      const ring = await evaluate(`getComputedStyle(document.activeElement.closest('label')).outlineStyle`);
      if (ring === 'none') throw new Error('upload area shows no focus outline');
      if (!(await evaluate(text('上傳 CSV 後才能下載報告')))) throw new Error('demo export instruction not visible');
      const enabled = await evaluate(`[...document.querySelectorAll('header button')].filter((b) => ['PDF', 'Word'].includes(b.innerText.trim()) && !b.disabled).length`);
      if (enabled !== 0) throw new Error('portfolio export should be disabled in demo mode');
      await tabTo(`a.getAttribute('aria-controls') === 'map-layer-panel'`, 'the Layers toggle');
      const before = await evaluate(`document.activeElement.getAttribute('aria-expanded')`);
      await key('Enter');
      const after = await evaluate(`document.activeElement.getAttribute('aria-expanded')`);
      if (before === after) throw new Error('Enter did not toggle the layer panel');
      await key('Enter'); // restore
      await tabTo(`a.getAttribute('aria-pressed') === 'true' && a.closest('section[aria-label]')`, 'the selected exposure segment');
      if (!(await evaluate(`!!document.querySelector('[role=tooltip]')`))) throw new Error('no tooltip on the focused segment');
      if ((await evaluate(`getComputedStyle(document.activeElement).outlineStyle`)) === 'none') throw new Error('selected segment has no focus outline');
      // Pointer over another segment and away again: the focused segment's tooltip must come back.
      const focusedName = await evaluate(`document.activeElement.getAttribute('aria-label').split(',')[0]`);
      const other = await evaluate(`(() => { const b = [...document.querySelectorAll('section[aria-label] button[aria-pressed=false]')][0].getBoundingClientRect(); return [b.x + b.width / 2, b.y + b.height / 2]; })()`);
      await cdp.send('Input.dispatchMouseEvent', { type: 'mouseMoved', x: other[0], y: other[1] });
      await sleep(150);
      await cdp.send('Input.dispatchMouseEvent', { type: 'mouseMoved', x: 5, y: 890 });
      await sleep(150);
      const tipText = await evaluate(`document.querySelector('[role=tooltip]')?.innerText || ''`);
      if (!tipText.includes(focusedName)) throw new Error(`tooltip after hover elsewhere shows "${tipText}", expected ${focusedName}`);
      await key('Escape');
      if (await evaluate(`!!document.querySelector('[role=tooltip]')`)) throw new Error('Escape did not hide the tooltip');
      if (!(await evaluate(`document.activeElement.getAttribute('aria-pressed') === 'true'`))) throw new Error('Escape moved focus off the segment');
      // Hover-only tooltip (focus elsewhere): Escape must close it too.
      await evaluate(`document.activeElement.blur(); true`);
      await cdp.send('Input.dispatchMouseEvent', { type: 'mouseMoved', x: other[0], y: other[1] });
      await sleep(150);
      if (!(await evaluate(`!!document.querySelector('[role=tooltip]')`))) throw new Error('no tooltip on hover');
      await key('Escape');
      if (await evaluate(`!!document.querySelector('[role=tooltip]')`)) throw new Error('Escape did not hide the hover tooltip');
      await cdp.send('Input.dispatchMouseEvent', { type: 'mouseMoved', x: 5, y: 890 });
      await tabTo(`a.tagName === 'BUTTON' && a.innerText.includes('預覽此物業附錄')`, 'the appendix button');
      await key('Enter');
      await waitFor(`!!document.querySelector('[role=dialog]')`, 'appendix dialog', 5000);
      for (let i = 0; i < 8; i++) {
        await key('Tab', i % 3 === 0);
        if (!(await evaluate(`document.querySelector('[role=dialog]').contains(document.activeElement)`)))
          throw new Error(`focus left the dialog after ${i % 3 === 0 ? 'Shift+Tab' : 'Tab'}: ${await evaluate(active)}`);
      }
      await key('Escape');
      await waitFor(`!document.querySelector('[role=dialog]')`, 'dialog closed', 5000);
      if (!(await evaluate(`document.activeElement.innerText.includes('預覽此物業附錄')`))) throw new Error(`focus not returned to the opener: ${await evaluate(active)}`);
      console.log('  upload outline, disabled demo export, Layers toggle, segment tooltip, dialog focus trap: ok');
    });

    await step(`2. Upload ${CSV}`, async () => {
      const csv = readFileSync(CSV, 'utf8');
      const rows = csv.trim().split(/\r?\n/).length - 1;
      await evaluate(`(() => {
        const input = document.querySelector('input[type=file]');
        const dt = new DataTransfer();
        dt.items.add(new File([${JSON.stringify(csv)}], 'portfolio.csv', { type: 'text/csv' }));
        input.files = dt.files;
        input.dispatchEvent(new Event('change', { bubbles: true }));
        return true;
      })()`);
      await waitFor(`/${rows} 筆中顯示 ${rows} 筆/.test(document.body.innerText) && !${text('內建示範資料')}`,
        `${rows} uploaded properties listed`, 120000);
      await shot('02-uploaded-portfolio-zh', 'engine results for every CSV row, map fitted to them');
    });

    await step('3. Select a high-friction property', async () => {
      if (!(await click('li button', '高阻力'))) throw new Error('no high-friction property in the list');
      await shot('03-high-friction-selected-zh', 'scorecard, score bars with 45/75 ticks, CapEx actions');
      // The map scale bar reads in miles at county view and in feet at building scale.
      const scale = `document.querySelector('.maplibregl-ctrl-scale')?.textContent || ''`;
      await waitFor(`!!document.querySelector('button[aria-label="放大到選取的物業"]:not([disabled])')`, 'zoom button enabled');
      // Keyboard: the buffer hint zooms in and hands focus to the zoom button before it disappears.
      await waitFor(text('放大到街區尺度才看得到 100 英尺緩衝圈'), 'buffer hint at county zoom');
      await tabTo(`a.tagName === 'BUTTON' && a.innerText.includes('放大到街區尺度')`, 'the buffer hint');
      await key('Enter');
      await waitFor(`/\\bft\\b/.test(${scale})`, 'map zoomed to building scale (scale bar in ft)');
      await waitFor(`!${text('放大到街區尺度才看得到 100 英尺緩衝圈')}`, 'hint hidden at building scale', 8000);
      if ((await evaluate(active)) !== '放大到選取的物業') throw new Error(`focus after the hint: ${await evaluate(active)}`);
      await key('Tab');
      if (await evaluate(`document.activeElement === document.body`)) throw new Error('next Tab after the hint lost focus');
      await sleep(1000); // let flyTo settle
      await shot('03b-zoomed-to-property-zh', `building scale (scale bar ${await evaluate(scale)}); check the 100 ft buffer ring by eye`);
    });

    await step('4. Select a property that could not be assessed (if any)', async () => {
      if (await click('li button', '待評估')) await shot('04-not-assessed-selected-zh', 'warning text, no scores');
      else console.log('  (no unassessed property in this CSV; skipped)');
    });

    await step('5. Switch to English', async () => {
      if (!(await click('header button', 'English'))) throw new Error('language toggle not found');
      await waitFor(text('Upload property list'), 'English UI');
      await click('li button', 'High friction');
      await shot('05-english', 'same portfolio, English UI');
    });

    await step('6. Open the due-diligence appendix preview', async () => {
      // Keyboard, with an uploaded (exportable) assessment: open, Tab / Shift+Tab stay inside, Escape returns focus.
      await tabTo(`a.tagName === 'BUTTON' && a.innerText.includes("Preview this property's appendix")`, 'the appendix button');
      await key('Enter');
      await waitFor(text('Export PDF'), 'appendix modal');
      const live = await evaluate(`[...document.querySelectorAll('[role=dialog] button')].filter((b) => !b.disabled).length`);
      if (live < 4) throw new Error(`expected close, print and two enabled export buttons, found ${live}`);
      for (let i = 0; i < 10; i++) {
        await key('Tab', i % 4 === 3);
        if (!(await evaluate(`document.querySelector('[role=dialog]').contains(document.activeElement)`)))
          throw new Error(`focus left the live dialog: ${await evaluate(active)}`);
      }
      // Reverse wrap: Shift+Tab from the first control (Close) must land on the last enabled button.
      await evaluate(`document.querySelector('[role=dialog] button').focus(); true`);
      await key('Tab', true);
      if (!(await evaluate(`(() => { const b = [...document.querySelectorAll('[role=dialog] button')].filter((x) => !x.disabled); return document.activeElement === b[b.length - 1]; })()`)))
        throw new Error(`Shift+Tab from Close did not wrap to the last button: ${await evaluate(active)}`);
      await evaluate(`document.querySelector('[role=dialog] button').focus(); true`);
      await shot('06-dd-appendix-modal-en', 'memo with Export PDF / Export Word / Print');
    });

    await step('7. Whole-portfolio report buttons in the header', async () => {
      await key('Escape');
      await waitFor(`!document.querySelector('[role=dialog]')`, 'appendix closed', 5000);
      if (!(await evaluate(`document.activeElement.innerText.includes("Preview this property's appendix")`)))
        throw new Error(`focus not returned to the opener after upload: ${await evaluate(active)}`);
      await waitFor(`/Portfolio report \\(\\d+ properties/.test(document.body.innerText)`, 'portfolio report control');
      const enabled = await evaluate(`[...document.querySelectorAll('header button')].filter((b) => ['PDF', 'Word'].includes(b.innerText.trim()) && !b.disabled).length`);
      if (enabled !== 2) throw new Error(`expected 2 enabled portfolio report buttons, found ${enabled}`);
      await tabTo(`a.closest('header') && a.innerText.trim() === 'PDF'`, 'the header PDF button');
      await key('Tab');
      if ((await evaluate(active)) !== 'Word') throw new Error(`Tab after PDF reached: ${await evaluate(active)}`);
      await evaluate(`document.activeElement.blur(); true`);
      await shot('07-portfolio-report-header-en', 'header: portfolio report for all properties, PDF / Word');
    });

    await step('8. Narrow window (1024x768), layer panel opened', async () => {
      await cdp.send('Emulation.setDeviceMetricsOverride', { width: 1024, height: 768, deviceScaleFactor: 1, mobile: false });
      await sleep(800);
      // (Step 1b toggled the panel, so the user's choice, not the width default, applies here.)
      const checkNarrow = async (lang) => {
        const toggle = `document.querySelector('[aria-controls=map-layer-panel]')`;
        if ((await evaluate(`${toggle}.getAttribute('aria-expanded')`)) !== 'true') await evaluate(`${toggle}.click(); true`);
        await sleep(300);
        if ((await evaluate(`${toggle}.getAttribute('aria-expanded')`)) !== 'true') throw new Error(`${lang}: layer panel did not open`);
        const overlap = await evaluate(`(() => {
          const panel = ${toggle}.parentElement.getBoundingClientRect();
          const zoom = document.querySelector('.maplibregl-ctrl-top-right').getBoundingClientRect();
          const locate = document.querySelector('button[aria-label="Zoom to selected property"], button[aria-label="放大到選取的物業"]').getBoundingClientRect();
          const scale = document.querySelector('.maplibregl-ctrl-scale').getBoundingClientRect();
          const hit = (a, b) => a.left < b.right && b.left < a.right && a.top < b.bottom && b.top < a.bottom;
          return hit(panel, zoom) || hit(panel, locate) || hit(panel, scale);
        })()`);
        if (overlap) throw new Error(`${lang}: layer panel overlaps the zoom controls or the scale bar at 1024 px`);
      };
      await checkNarrow('en');
      await shot('10-narrow-1024-en', '1024 px: map keeps its controls clear, layer panel open');
      await click('header button', '切換為中文');
      await waitFor(text('上傳物業清單'), 'Chinese UI');
      await checkNarrow('zh');
      await click('header button', 'English');
      await waitFor(text('Upload property list'), 'English UI');
      await cdp.send('Emulation.setDeviceMetricsOverride', { width: 1440, height: 900, deviceScaleFactor: 1, mobile: false });
    });

    console.log(`\nDone: ${shots.length} screenshots in ${OUT}`);
  } finally {
    cdp.close();
    proc.kill();
    await sleep(300);
    rmSync(profile, { recursive: true, force: true });
  }
}

main().catch((err) => {
  console.error(`\nFAILED: ${err.message}`);
  process.exit(1);
});
