// 7.2: the built-in course "Industrial Data Acquisition" and the gateway window, in the browser (zh-CN and en).
//   VF_URL=http://127.0.0.1:<port> node tests/daq_course_ui.js      (a temporary server with VF_DEMO=1, never the live 8800 / 8900)
const path = require('path');
const { chromium } = require(path.join(process.env.APPDATA || '', 'npm/node_modules/playwright'));
const B = process.env.VF_URL || 'http://127.0.0.1:8800';
const OUT = process.env.SHOT_DIR || path.join(__dirname, 'shots_daq_course');
require('fs').mkdirSync(OUT, { recursive: true });
const res = [];
const ok = (n, c, d = '') => { res.push([n, !!c]); console.log((c ? 'PASS ' : 'FAIL ') + n, String(typeof d === 'string' ? d : JSON.stringify(d)).slice(0, 300)); };
const api = async (m, u, b, t, lang = 'zh-CN') => {
  const r = await fetch(B + u, { method: m, headers: { 'Content-Type': 'application/json', 'X-Lang': lang, ...(t ? { Authorization: 'Bearer ' + t } : {}) }, body: b ? JSON.stringify(b) : undefined });
  if (!r.ok) throw new Error(`${m} ${u} ${r.status} ${await r.text()}`);
  return r.json();
};
const login = async (u, p) => (await api('POST', '/api/login', { username: u, password: p })).token;
const HAN = /[一-龥]/;
const until = async (f, ms = 15000) => { const t = Date.now(); for (;;) { const v = await f().catch(() => null); if (v || Date.now() - t > ms) return v; await new Promise((r) => setTimeout(r, 250)); } };

(async () => {
  const S = Date.now().toString(36);
  const A = await login('admin', 'honey123');
  await api('POST', '/api/admin/users', { username: 'dt_' + S, name: 'Teacher D', role: 'teacher', password: 'teach123' }, A);
  const T = await login('dt_' + S, 'teach123');
  const cid = (await api('POST', '/api/teach/classes', { name: 'daq ' + S }, T)).id;
  await api('POST', `/api/teach/classes/${cid}/roster`, { csv: `学号,姓名,密码\ndz_${S},Student Z,stu12345\nde_${S},Student E,stu12345\n` }, T);
  await api('POST', '/api/teach/courses/data_acquisition/publish', { class_id: cid, open_all: true }, T);
  const br = await chromium.launch({ headless: true, args: ['--use-angle=swiftshader'] });
  const page = async (lang, tok, errs) => {
    const ctx = await br.newContext({ viewport: { width: 1500, height: 940 }, locale: lang });
    await ctx.addInitScript(([l, t]) => { try { localStorage.setItem('vf_lang', l); localStorage.setItem('vf_token', t); localStorage.setItem('vf_teach_tour', '1'); localStorage.setItem('vf_guide_off', '1'); localStorage.setItem('vf_welcome_off', '1'); sessionStorage.setItem('vf_pw_later', '1'); } catch { /* */ } }, [lang, tok]);
    const pg = await ctx.newPage(); pg.on('pageerror', (e) => errs.push(e.message)); return pg;
  };
  await Promise.all(['zh-CN', 'en'].map(async (lang) => {
    const zh = lang === 'zh-CN', u = (zh ? 'dz_' : 'de_') + S, errs = [];
    const P = await login(u, 'stu12345');
    const p = await page(lang, P, errs);
    const shot = (n) => p.screenshot({ path: `${OUT}/${lang}_${n}.png` });
    await p.goto(B + '/courses', { waitUntil: 'networkidle' });
    const card = p.locator('.course-card[data-course="data_acquisition"]');
    await card.waitFor({ timeout: 30000 }); await p.waitForTimeout(800);
    const kinds = await card.locator('.cc-kinds').innerText();
    ok(`${lang}: course card: data acquisition and quiz, its own cover`, (zh ? /数据采集/ : /Data acquisition/).test(kinds) && !/PLC/.test(kinds) && (await card.locator('.cc-cover img').evaluate((e) => e.naturalWidth > 100 && /course-daq/.test(e.currentSrc))), kinds);
    await shot('1_card');
    const les = (await api('GET', '/api/teach/my/courses', null, P, lang)).courses.find((c) => c.course === 'data_acquisition').chapters.flatMap((c) => c.lessons);
    ok(`${lang}: 22 lessons, 15 of them labs`, les.length === 22 && les.filter((l) => l.bench === 'daq').length === 15, les.map((l) => l.id + ':' + (l.bench || l.kind)).join(' '));
    await card.locator('.cc-more').click(); await p.waitForTimeout(1200);
    await shot('2_course');
    // ---- lesson d01: one compressor, everything through the window
    const d1 = les.find((l) => l.id === 'd01'), pid = `sb-${u}-${d1.aid}`;
    await api('POST', `/api/teach/assignments/${d1.aid}/sandbox`, {}, P);
    await p.goto(`${B}/p/${pid}/workbench`);
    await p.waitForSelector('[data-k=lesson-detail]', { timeout: 40000 }); await p.waitForSelector('[data-k=daq-panel]', { timeout: 40000 }); await p.waitForTimeout(2500);
    ok(`${lang}: the gateway window opens by itself, no operator panel`, (await p.locator('[data-k=daq-panel]').count()) === 1 && (await p.locator('[data-k=cell-console], .cell-console').count()) === 0);
    const W = p.locator('[data-k=daq-panel]');
    const text = (await W.innerText()).replace(/\s+/g, ' ');
    ok(`${lang}: the window lists the task's points, the device and its manual`, (await W.locator('tr[data-point]').count()) === 3 && /192\.168\.10\.21/.test(text) && (zh ? /空压机/.test(text) : !HAN.test(text)), text.slice(0, 300));
    ok(`${lang}: next step points to the window`, (zh ? /数据采集网关/ : /gateway/).test(await p.locator('[data-k=lesson-detail]').innerText()));
    await shot('3_lesson');
    await W.locator('[data-k=daq-add-conn]').click();
    const F = W.locator('[data-form^=C]');
    await F.locator('[data-f=host]').fill('192.168.10.99');
    const st = (s) => until(() => W.locator(`.conn.${s}`).count());
    // the wrong address first: a point is needed before anything is sent
    const names = await W.locator('tr[data-point]').evaluateAll((a) => a.map((x) => x.dataset.point));
    await W.locator(`[data-add="${names[0]}"]`).click();
    ok(`${lang}: wrong address: the connection goes offline and says why`, (await st('offline')) && (zh ? /没有 192\.168\.10\.99/ : /no address 192\.168\.10\.99/).test(await W.innerText()));
    await shot('4_offline');
    await W.locator('.conn[data-conn]').click(); await F.locator('[data-f=host]').fill('192.168.10.21');
    ok(`${lang}: right address: online`, await st('online'));
    // point 1: discharge pressure, holding register 0, uint16, x 0.001
    await W.locator(`tr[data-point="${names[0]}"]`).click(); await p.waitForTimeout(400);
    let G = W.locator('[data-form^=P]');
    const v = () => W.locator(`tr[data-point="${names[0]}"] .val b`).innerText().then(Number);
    const raw = await until(async () => (await v()) > 100 && v());
    ok(`${lang}: without the scale the raw number is shown`, raw > 500 && raw < 800, raw);
    await G.locator('[data-f=scale]').fill('0.001');
    const val = await until(async () => { const x = await v(); return x < 1 && x; });
    const lcd = Number(await W.locator('[data-reading=p] b').innerText());
    ok(`${lang}: with the scale it matches the display of the compressor`, Math.abs(val - lcd) < 0.03, [val, lcd]);
    ok(`${lang}: the form explains where the value comes from`, /× 0\.001 = 0\./.test(await G.locator('[data-k=daq-how]').innerText()), await G.locator('[data-k=daq-how]').innerText());
    await shot('5_point');
    // check: one right, the others missing
    await W.locator('[data-k=daq-check]').click(); await W.locator('[data-k=daq-result]').waitFor({ timeout: 15000 });
    ok(`${lang}: check: one of three right`, /1\s*\/\s*3|1 of 3/.test(await W.locator('[data-k=daq-result]').innerText()) && (await W.locator(`[data-why="${names[0]}"].y`).count()) === 1, (await W.locator('[data-k=daq-result]').innerText()).replace(/\s+/g, ' '));
    // the messages: a request taken apart
    if (!(await W.locator('[data-k=daq-frames]').count())) await W.locator('[data-k=daq-log]').click();
    await W.locator('[data-k=daq-hold]').click();
    const held = await W.locator('[data-k=daq-frames]').innerText(); await p.waitForTimeout(1600);
    ok(`${lang}: "Hold" keeps the messages on the page`, (await W.locator('[data-frame]').count()) > 2 && held === await W.locator('[data-k=daq-frames]').innerText());
    await W.locator('[data-frame=tx]').first().click();
    ok(`${lang}: a request taken apart: function 3, address 0`, (zh ? /读保持寄存器/ : /Read holding registers/).test(await W.locator('[data-k=daq-parts]').innerText()), (await W.locator('[data-k=daq-parts]').innerText()).replace(/\s+/g, ' '));
    await shot('6_frames');
    // the reference configuration through the API: the open window takes it over and the lesson gives 100
    const full = await api('GET', `/api/p/${pid}/cells/CELL1/daq`, null, P, lang);
    const mk = (i, x) => ({ id: 'P' + i, conn: 'C1', period_ms: 1000, area: 'HR', dtype: 'uint16', order: 'ABCD', bit: 0, scale: 1, offset: 0, ...x });
    const by = Object.fromEntries(full.devices[0].regs.map((r) => [r.key, r]));
    const pts = full.task.points.map((t, i) => { const r = Object.values(by).find((x) => x.label === t.label) || by[['p', 't', 'run'][i]]; return mk(i + 1, { name: t.name, area: r.area, addr: Number(r.addr), dtype: r.dtype, scale: r.scale, offset: r.offset, unit: t.unit, period_ms: t.period_ms }); });
    await api('PUT', `/api/p/${pid}/cells/CELL1/daq/work`, { conns: full.work.conns, points: pts }, P, lang);
    ok(`${lang}: the open window takes over what was changed elsewhere`, await until(async () => (await W.locator('tr[data-point].todo').count()) === 0));
    await W.locator('[data-k=daq-check]').click();
    ok(`${lang}: everything right`, await until(async () => (await W.locator('.res.ok').count()) === 1), (await W.locator('[data-k=daq-result]').innerText()).replace(/\s+/g, ' '));
    await shot('7_done');
    await p.locator('[data-k=submit-score]').click();
    ok(`${lang}: submitted: 100 points`, await until(async () => (await api('GET', '/api/teach/my/courses', null, P)).courses.find((c) => c.course === 'data_acquisition').chapters.flatMap((c) => c.lessons).find((l) => l.id === 'd01').best === 100, 30000));
    await p.waitForTimeout(1200); await shot('8_score');
    // ---- lesson d06: five devices, the most crowded window
    const d6 = les.find((l) => l.id === 'd06');
    await api('POST', `/api/teach/assignments/${d6.aid}/sandbox`, {}, P);
    await p.goto(`${B}/p/sb-${u}-${d6.aid}/workbench`);
    await p.waitForSelector('[data-k=daq-panel]', { timeout: 40000 }); await p.waitForTimeout(2500);
    ok(`${lang}: five devices to choose from`, (await W.locator('[data-dev]').count()) === 5 && (await W.locator('tr[data-point]').count()) === 12);
    await W.locator('[data-dev=D3]').click(); await p.waitForTimeout(500);
    ok(`${lang}: serial device: serial settings in the manual`, /COM1/.test(await W.locator('[data-k=daq-net]').innerText()) && /19200/.test(await W.locator('[data-k=daq-net]').innerText()));
    await shot('9_station');
    const out = () => W.evaluate((el) => [...el.querySelectorAll('*')].filter((e) => e.scrollWidth > e.clientWidth + 2 && getComputedStyle(e).overflowX === 'visible' && e.clientWidth > 0 && !e.closest('svg') && e.offsetParent).slice(0, 6).map((e) => e.className + ' ' + e.scrollWidth + '>' + e.clientWidth));
    const over = await out(); ok(`${lang}: nothing sticks out`, !over.length, over);
    if (!zh) ok('en: no Chinese in the window', !HAN.test(await W.innerText()), (await W.innerText()).split('\n').filter((x) => HAN.test(x)).slice(0, 5));
    // a serial connection: the form shows the serial settings, two devices on one wire
    const s6 = `/api/p/sb-${u}-${d6.aid}/cells/CELL1/daq`, w6 = await api('GET', s6, null, P, lang), rs = w6.devices.filter((d) => d.net.com);
    await api('PUT', s6 + '/work', { conns: w6.devices.map((d, i) => ({ id: 'C' + (i + 1), name: d.label, proto: d.net.com ? 'modbus_rtu' : 'modbus_tcp', host: d.net.ip || '', port: 502, com: d.net.com || '', baud: d.net.baud || 9600, parity: d.net.parity || 'N', stop: d.net.stop || 1, unit: d.net.unit || 1, timeout_ms: 1000 })),
      points: w6.task.points.map((t, i) => { const k = w6.devices.findIndex((d) => d.id === t.dev), r = w6.devices[k].regs[0]; return { id: 'P' + (i + 1), name: t.name, conn: 'C' + (k + 1), area: r.area, addr: 0, dtype: 'uint16', order: 'ABCD', bit: 0, scale: 1, offset: 0, unit: t.unit, period_ms: t.period_ms }; }) }, P, lang);
    ok(`${lang}: all five devices answer`, await until(async () => (await W.locator('.conn.online').count()) === 5, 20000), await W.locator('.conns').innerText());
    ok(`${lang}: the counter at the top says the same`, await until(async () => /5\D+5/.test(await W.locator('[data-k=daq-online]').innerText())), await W.locator('[data-k=daq-online]').innerText());
    await W.locator('.conn[data-conn=C3]').click(); await p.waitForTimeout(500);
    ok(`${lang}: serial form: port, baud rate, parity, station`, (await W.locator('[data-form=C3] [data-f]').count()) === 8 && rs.length === 3);
    await W.locator('[data-k=daq-check]').click(); await W.locator('[data-k=daq-result]').waitFor({ timeout: 15000 });
    await shot('10_serial');
    // ---- the scene behind the window, then the same panel in the narrow sidebar
    await p.locator('[data-float=daq-float] .fw-h button').last().click(); await p.waitForTimeout(1500);
    await shot('11_scene');
    const act = await p.locator('.ed-act button[data-panel]').evaluateAll((x) => x.map((e) => e.dataset.panel));
    ok(`${lang}: the activity bar offers the gateway window and no PLC panels`, act.includes('daq-float') && !act.some((x) => /^plc|^cell-editor|breakpoints/.test(x)), act);
    await p.locator('.ed-act button[data-panel=daq-float]').click();
    ok(`${lang}: it opens the window again`, await until(async () => (await p.locator('[data-float=daq-float] [data-k=daq-panel]').count()) === 1));
    await p.locator('[data-float=daq-float] .fw-h button').last().click();
    await p.evaluate(() => window.dispatchEvent(new CustomEvent('vf:open-panel', { detail: { id: 'daq' } })));
    await p.waitForSelector('[data-k=daq-panel]', { timeout: 15000 }); await p.waitForTimeout(800); await shot('12_side');
    const right = await W.evaluate((el) => el.getBoundingClientRect().right), chk = await W.locator('[data-k=daq-check]').boundingBox();
    ok(`${lang}: narrow: four tabs, the check button is inside`, (await W.locator('[role=tab][data-tab]').count()) === 4 && chk.x + chk.width <= right && !(await out()).length, [right, chk, await out()]);
    ok(`${lang}: no "no PLC" alarm in a cell without a PLC`, !(await api('GET', `/api/teach/assignments/${d6.aid}/live`, null, P, lang)).alarm && /5 \/ 5/.test(await p.locator('[data-k=metrics-daq]').innerText()));
    await W.locator('[data-tab=daq-devices]').click(); await p.waitForTimeout(400); await shot('13_side_dev');
    await W.locator('[data-tab=daq-frames]').click(); await p.waitForTimeout(400); await shot('14_side_frames');
    await W.locator('[data-tab=daq-regs]').click(); await p.waitForTimeout(400); await shot('15_side_regs');
    const o2 = await out(); ok(`${lang}: narrow: nothing sticks out of the register viewer`, !o2.length, o2);
    ok(`${lang}: no page errors`, !errs.length, errs);
    await p.context().close();
  }));
  await br.close();
  const bad = res.filter((r) => !r[1]);
  console.log(`\n${res.length - bad.length}/${res.length} passed` + (bad.length ? '; failed: ' + bad.map((r) => r[0]).join(', ') : ''));
  process.exit(bad.length ? 1 : 0);
})().catch((e) => { console.error('ERROR', e); process.exit(1); });
