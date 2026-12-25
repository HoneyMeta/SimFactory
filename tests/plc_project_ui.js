// 7.0 PLC project workbench in the browser (needs a running server: VF_URL=http://127.0.0.1:8800 node tests/plc_project_ui.js):
//   a multi-block project (OB1 + FB + instance DB + global DB, Siemens style) opens in the project view; tree, block interface,
//   FB instance monitor, new LAD FC from the instruction tree, compile, download preview + download, device configuration,
//   watch table, diagnostic buffer, classic / project view switch, English texts. Screenshots in SHOT_DIR.
const fs = require('fs');
const path = require('path');
const { chromium } = require(path.join(process.env.APPDATA, 'npm', 'node_modules', 'playwright'));
const BASE = process.env.VF_URL || 'http://127.0.0.1:8820';
const OUT = process.env.SHOT_DIR || path.join(require('os').tmpdir(), 'vf-shots', 'plc_project');
const res = [];
const ok = (name, cond, detail = '') => { res.push([name, !!cond]); console.log((cond ? 'PASS ' : 'FAIL ') + name, String(detail).slice(0, 300)); };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function call(m, p, b, tok, lang = 'zh-CN') {
  const r = await fetch(BASE + p, { method: m, headers: { 'Content-Type': 'application/json', 'X-Lang': lang, ...(tok ? { Authorization: 'Bearer ' + tok } : {}) },
    body: b === undefined ? undefined : JSON.stringify(b) });
  const j = await r.json().catch(() => null);
  if (!r.ok) throw new Error(`${m} ${p} ${r.status} ${JSON.stringify(j)}`);
  return j;
}

const MOTOR = { name: 'Motor', kind: 'FB', number: 1, lang: 'SCL', vars: [
  { name: 'Start', type: 'Bool', section: 'VAR_INPUT' }, { name: 'Stop', type: 'Bool', section: 'VAR_INPUT' },
  { name: 'Run', type: 'Bool', section: 'VAR_OUTPUT' }, { name: 'Starts', type: 'Int', section: 'VAR' }, { name: 'T1', type: 'TON', section: 'VAR' }],
  source: 'IF #Start AND NOT #Stop THEN\n  #Run := TRUE;\n  #Starts := #Starts + 1;\nEND_IF;\nIF #Stop THEN\n  #Run := FALSE;\nEND_IF;\n#T1(IN := #Run, PT := T#100ms);' };
const PROJECT = { format: 'vf-plc-project', version: 1, dialect: 'siemens', device: null, udts: [], watch: [], force: [],
  tags: [{ name: 'StartCmd', type: 'Bool', addr: '%M0.0' }, { name: 'StopCmd', type: 'Bool', addr: '%M0.1' }, { name: 'Running', type: 'Bool', addr: '%M0.2' }],
  blocks: [{ name: 'Main', kind: 'OB', number: 1, lang: 'SCL', vars: [],
    source: '"Motor1_DB"(Start := "StartCmd", Stop := "StopCmd", Run => "Running");\n"Data".count := "Data".count + 1;' }, MOTOR],
  dbs: [{ name: 'Motor1_DB', number: 1, kind: 'instance', of: 'Motor' },
    { name: 'Data', number: 2, kind: 'global', vars: [{ name: 'count', type: 'Int', init: 0 }, { name: 'level', type: 'Real' }] }] };

(async () => {
  fs.mkdirSync(OUT, { recursive: true });
  const A = (await call('POST', '/api/login', { username: 'admin', password: 'honey123' })).token;
  const plants = await call('GET', '/api/plants', undefined, A);
  const list = Array.isArray(plants) ? plants : plants.plants || plants.items || [];
  let PID = '', BID = '';
  for (const p of list) {
    const id = p.id || p.pid;
    const c = await call('GET', `/api/p/${id}/plc/cells`, undefined, A).catch(() => null);
    const cells = c?.plcs || c?.cells || [];
    if (cells.length) { PID = id; BID = cells[0].id; break; }
  }
  if (!PID) { PID = list[0].id || list[0].pid; BID = '_sandbox'; }
  console.log('plant', PID, 'plc', BID);
  const C = `/api/p/${PID}/cells/${BID}`;
  await call('PUT', C + '/plc/external', { mode: 'internal' }, A).catch(() => undefined);
  await call('PUT', C + '/project', { project: PROJECT }, A);
  const dl = await call('POST', C + '/project/download', { project: PROJECT, run: true }, A);
  ok('API: multi-block project downloads and runs', dl.ok, JSON.stringify(dl.errors || []));
  const prog = await call('GET', C + '/program', undefined, A);
  ok('API: GET /program says the project is no longer 6.0-shaped', prog.legacy === false, prog.legacy);
  await call('POST', `/api/p/${PID}/ctl`, { action: 'play' }, A).catch(() => undefined);

  const browser = await chromium.launch({ executablePath: 'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe', args: ['--use-angle=swiftshader', '--enable-unsafe-swiftshader'] });
  const errs = [];
  async function open(lang) {
    const ctx = await browser.newContext({ viewport: { width: 1680, height: 1000 }, locale: lang });
    await ctx.addInitScript(([tk, lg]) => { localStorage.setItem('vf_token', tk); localStorage.setItem('vf_lang', lg); sessionStorage.setItem('vf_pw_later', '1'); localStorage.setItem('vf_plc_tip', '1'); }, [A, lang]);
    const page = await ctx.newPage();
    page.on('pageerror', (e) => errs.push(lang + ' pageerror ' + String(e).slice(0, 300)));
    page.on('console', (m) => { if (m.type() === 'error' && !/favicon|404/.test(m.text())) errs.push(lang + ' console ' + m.text().slice(0, 300)); });
    await page.goto(`${BASE}/p/${PID}/workbench`, { waitUntil: 'domcontentloaded', timeout: 60000 });
    await sleep(9000);
    const btn = page.locator('.ed-left [data-act=open-editor]').first();
    for (let i = 0; i < 4; i++) {
      await page.evaluate(() => window.dispatchEvent(new CustomEvent('vf:open-panel', { detail: { id: 'plc-editor' } })));
      if (await btn.waitFor({ timeout: 10000 }).then(() => true).catch(() => false)) break;
    }
    await btn.click({ timeout: 15000 }).catch((e) => console.log('no open-editor', String(e).slice(0, 120)));
    await page.locator('[data-k=project-workbench]').first().waitFor({ timeout: 20000 }).catch(() => undefined);
    await sleep(1500);
    await page.screenshot({ path: path.join(OUT, 'pj00_open_' + lang + '.png') });
    console.log('opened', lang, JSON.stringify(await page.evaluate(() => ({ pw: document.querySelectorAll('.pw-bar').length, pv: document.querySelectorAll('[data-act=project-view]').length,
      pj: document.querySelectorAll('[data-k=project-workbench]').length, lde: document.querySelectorAll('.lde').length, cm: document.querySelectorAll('.cm-content').length }))));
    return { ctx, page };
  }
  const shot = async (page, n) => { await page.screenshot({ path: path.join(OUT, n + '.png') }); console.log('shot', n); };

  // ---------------------------------------------------------------- Chinese walk-through
  const { page } = await open('zh-CN');
  const PW = page.locator('[data-k=project-workbench]').first();
  ok('Project view opens by itself for a multi-block project', await PW.isVisible().catch(() => false));
  const nodes = await page.locator('[data-k=project-tree] [data-node]').evaluateAll((els) => els.map((e) => e.getAttribute('data-node')));
  ok('Tree lists OB1, FB, both DBs, tags, device, watch, force, diagnostics',
    ['blk:Main', 'blk:Motor', 'db:Motor1_DB', 'db:Data', 'tags', 'dev', 'watch:0', 'force', 'diag'].every((k) => nodes.includes(k)), nodes.join(' '));
  ok('Toolbar shows RUN state and "same as PLC"', /运行/.test(await page.locator('[data-k=project-workbench] [data-state]').first().innerText({ timeout: 3000 }).catch(() => ''))
    && /一致/.test(await page.locator('[data-k=pj-same]').first().innerText().catch(() => '')), await page.locator('[data-k=pj-same]').first().innerText().catch(() => '-'));
  await shot(page, 'pj01_main');

  // FB with its interface and instance monitor
  await page.locator('[data-node="blk:Motor"]').click();
  await sleep(1500);
  ok('FB tab opens with the interface sections', await page.locator('[data-tab="blk:Motor"]').isVisible() && (await PW.innerText()).includes('Starts'));
  await page.locator('[data-k=fb-instance]').first().click();
  const opt = page.locator('.el-select-dropdown__item', { hasText: 'Motor1_DB' }).first();
  const hasOpt = await opt.waitFor({ state: 'visible', timeout: 6000 }).then(() => true).catch(() => false);
  ok('FB instance list comes from the running PLC', hasOpt);
  if (hasOpt) await opt.click();
  await sleep(1500);
  await shot(page, 'pj02_fb_instance');

  // Global DB with online values
  await page.locator('[data-node="db:Data"]').click();
  await sleep(1500);
  const dbTxt = await page.locator('.pj-center').first().innerText();
  const dbIn = await page.locator('.pj-center input').evaluateAll((els) => els.map((e) => e.value));
  ok('Global DB shows its members with monitor values', dbIn.includes('count') && /监视值/.test(dbTxt) && /\n\d+\n|\t\d+\t/.test(dbTxt), dbIn.join(','));
  ok('DB view stays inside its pane (toolbar still visible)', await page.locator('[data-act=pj-compile]').isVisible());
  await shot(page, 'pj03_db');

  // New LAD FC from the add-block dialog, then the instruction tree
  await page.locator('[data-act=add-block]').click();
  await sleep(400);
  await page.locator('.el-dropdown-menu__item:visible', { hasText: '函数 FC' }).first().click();
  await sleep(500);
  const dlg = page.locator('.el-dialog:visible').first();
  await dlg.locator('input.el-input__inner').first().fill('Calc');
  await page.locator('[data-act=add-block-ok]').click();
  await sleep(1000);
  ok('New FC "Calc" opens as a ladder block', await page.locator('[data-tab="blk:Calc"]').isVisible().catch(() => false) && await page.locator('.pj-center .lde').count() === 1);
  await page.locator('[data-k=instr-tree] [data-instr=NO]').click();
  await sleep(300);
  const opIn = page.locator('.pj-center .opedit input');
  if (await opIn.count()) { await opIn.fill('StartCmd'); await opIn.press('Enter'); }
  await page.locator('[data-k=instr-tree] [data-instr=COIL]').click();
  await sleep(300);
  if (await opIn.count()) { await opIn.fill('Running'); await opIn.press('Enter'); }
  await sleep(300);
  const els = await page.locator('.pj-center .lde g.el').count();
  ok('Instruction tree inserts a contact and a coil', els >= 2, els);
  await shot(page, 'pj04_new_fc');

  // Compile and download (preview with compare)
  await page.locator('[data-act=pj-compile]').click();
  await sleep(2000);
  const foot = await page.locator('[data-k=pj-foot]').innerText();
  ok('Compile reports the whole project', /编译通过|编译成功|错误/.test(foot), foot);
  await page.locator('[data-act=pj-download]').click();
  await page.locator('[data-k=dl-status]').first().waitFor({ timeout: 15000 }).catch(() => undefined);
  await sleep(800);
  const dlTxt = await page.locator('.el-dialog:visible').first().innerText().catch(() => '');
  ok('Download preview compares blocks online / offline', /Calc/.test(dlTxt) && /仅离线|不同/.test(dlTxt), dlTxt.slice(0, 300));
  await shot(page, 'pj05_download_preview');
  await page.locator('[data-act=dl-go]').click();
  await sleep(3000);
  ok('After download the project is the same as the PLC', /一致/.test(await page.locator('[data-k=pj-same]').first().innerText().catch(() => '')));

  // Device configuration
  await page.locator('[data-node=dev]').click();
  await sleep(800);
  if (await page.locator('[data-act=hw-create]').count()) await page.locator('[data-act=hw-create]').click();
  await sleep(1500);
  ok('Device configuration shows the rack and address table', await page.locator('[data-k=hw-rack]').isVisible().catch(() => false));
  ok('CPU shows its catalogue name (rack and tree)', /1214C/.test(await page.locator('[data-k=hw-rack]').innerText().catch(() => '')) && /1214C/.test(await page.locator('[data-k=project-tree] .pt-h').innerText().catch(() => '')));
  await shot(page, 'pj06_device');

  // Watch table
  await page.locator('[data-node="watch:0"]').click();
  await sleep(600);
  await page.locator('[data-act=wf-add]').click();
  await sleep(300);
  const wIn = page.locator('[data-k=watch-table] tbody tr').first().locator('input.pj-in').first();
  await wIn.fill('"Data".count'); await wIn.press('Tab');
  let live = '';
  for (let i = 0; i < 16 && !/^-?\d+$/.test(live.trim()); i++) { await sleep(500); live = await page.locator('[data-k=watch-table] tbody tr').first().locator('td.live').innerText().catch(() => ''); }
  ok('Watch table shows a live DB value', /^-?\d+$/.test(live.trim()), live);
  await shot(page, 'pj07_watch');

  // Diagnostic buffer
  await page.locator('[data-node=diag]').click();
  await sleep(1200);
  const drows = await page.locator('.pj-center table tbody tr').count();
  ok('Diagnostic buffer lists CPU events', drows >= 1, drows);
  await shot(page, 'pj08_diag');

  // Classic / project switch
  await page.locator('[data-act=classic-view]').click();
  await sleep(1500);
  ok('Simple view shows OB1 with a "project view" button', await page.locator('[data-act=project-view]').isVisible().catch(() => false));
  await page.locator('[data-act=project-view]').click();
  await sleep(1500);
  ok('Back in the project view', await PW.isVisible().catch(() => false));

  // ---------------------------------------------------------------- Classic ladder still works (6.0 program on the practice PLC)
  await call('PUT', `/api/p/${PID}/cells/_sandbox/program`, { id: 'main', name: 'Main', lang: 'LD', vars: [],
    source: { rungs: [{ comment: '', elements: [{ t: 'NO', var: 'X1' }, { t: 'COIL', var: 'Y1' }] }] } }, A).catch((e) => console.log('sandbox put', String(e).slice(0, 200)));
  await page.locator('[data-k=project-workbench] .cellsel').first().click();
  await sleep(500);
  await page.locator('.el-select-dropdown__item:visible').last().click();
  await sleep(2500);
  ok('Practice PLC with a 6.0 ladder program opens in the simple view', await page.locator('[data-act=project-view]').isVisible().catch(() => false)
    && await page.locator('.pw .lde').count() === 1);
  const n0 = await page.locator('.pw .lde .rung').first().locator('g.el').count();
  await page.locator('.pw .lde .rung').first().locator('.rh').click();
  await page.keyboard.press('c');
  const op = page.locator('.pw .lde .opedit input');
  if (await op.count()) { await op.fill('X2'); await op.press('Enter'); }
  await sleep(300);
  const n1 = await page.locator('.pw .lde .rung').first().locator('g.el').count();
  ok('Simple view: keyboard adds a contact to the ladder', n1 === n0 + 1, `${n0} -> ${n1}`);
  ok('Simple view: no project-only "more" menu in the ladder toolbar', await page.locator('.pw .lde-tools [data-tool=more]').count() === 0);
  await shot(page, 'pj10_classic_ld');

  // ---------------------------------------------------------------- English
  const en = await open('en');
  const enPW = en.page.locator('[data-k=project-workbench]').first();
  ok('English: project view opens', await enPW.isVisible().catch(() => false));
  await en.page.locator('[data-node="blk:Motor"]').click().catch(() => undefined);
  await sleep(1200);
  const cjk = await enPW.evaluate((root) => {
    const out = [];
    const w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    while (w.nextNode()) {
      const n = w.currentNode;
      if (n.parentElement?.closest('.pt-h, .cellsel, .cm-content, .el-select__selected-item, [data-node^="watch:"], [data-tab^="watch:"]')) continue;   // user data (names saved in the project)
      if (/[\u4e00-\u9fff]/.test(n.textContent)) out.push(n.textContent.trim().slice(0, 40));
    }
    return out;
  });
  ok('English: no Chinese UI text in the project view', !cjk.length, cjk.join(' | '));
  await shot(en.page, 'pj09_english');

  ok('No page errors', !errs.length, errs.join('\n'));
  await browser.close();
  const n = res.filter((r) => r[1]).length;
  console.log(`\n${n}/${res.length} passed`);
  process.exit(n === res.length ? 0 : 1);
})().catch((e) => { console.error(e); process.exit(2); });
