// 7.2.2: the register viewer of the gateway window and devices without a register map, in the browser (zh-CN and en).
//   VF_URL=http://127.0.0.1:<port> node tests/daq_regs_ui.js      (a temporary server with VF_DEMO=1, never the live 8800 / 8900)
const path = require('path');
const { chromium } = require(path.join(process.env.APPDATA || '', 'npm/node_modules/playwright'));
const B = process.env.VF_URL || 'http://127.0.0.1:8800';
const OUT = process.env.SHOT_DIR || path.join(__dirname, 'shots_daq_regs');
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
  await api('POST', '/api/admin/users', { username: 'gt_' + S, name: 'Teacher D', role: 'teacher', password: 'teach123' }, A);
  const T = await login('gt_' + S, 'teach123');
  const cid = (await api('POST', '/api/teach/classes', { name: 'regs ' + S }, T)).id;
  await api('POST', `/api/teach/classes/${cid}/roster`, { csv: `学号,姓名,密码\ngz_${S},Student Z,stu12345\nge_${S},Student E,stu12345\n` }, T);
  await api('POST', '/api/teach/courses/data_acquisition/publish', { class_id: cid, open_all: true }, T);
  const br = await chromium.launch({ headless: true, args: ['--use-angle=swiftshader'] });
  const page = async (lang, tok, errs) => {
    const ctx = await br.newContext({ viewport: { width: 1500, height: 940 }, locale: lang });
    await ctx.addInitScript(([l, t]) => { try { localStorage.setItem('vf_lang', l); localStorage.setItem('vf_token', t); localStorage.setItem('vf_teach_tour', '1'); localStorage.setItem('vf_guide_off', '1'); localStorage.setItem('vf_welcome_off', '1'); sessionStorage.setItem('vf_pw_later', '1'); } catch { /* */ } }, [lang, tok]);
    const pg = await ctx.newPage(); pg.on('pageerror', (e) => errs.push(e.message)); return pg;
  };
  await Promise.all(['zh-CN', 'en'].map(async (lang) => {
    const zh = lang === 'zh-CN', u = (zh ? 'gz_' : 'ge_') + S, errs = [];
    const P = await login(u, 'stu12345');
    const p = await page(lang, P, errs);
    const shot = (n) => p.screenshot({ path: `${OUT}/${lang}_${n}.png` });
    const les = (await api('GET', '/api/teach/my/courses', null, P, lang)).courses.find((c) => c.course === 'data_acquisition').chapters.flatMap((c) => c.lessons);
    const W = p.locator('[data-k=daq-panel]');
    const enter = async (id) => {
      const l = les.find((x) => x.id === id), pid = `sb-${u}-${l.aid}`;
      await api('POST', `/api/teach/assignments/${l.aid}/sandbox`, {}, P);
      await p.goto(`${B}/p/${pid}/workbench`);
      await p.waitForSelector('[data-k=daq-panel]', { timeout: 40000 }); await p.waitForTimeout(2000);
      return pid;
    };
    const st = (s) => until(() => W.locator(`.conn.${s}`).count());
    const F = W.locator('[data-form^=C]'), G = W.locator('[data-form^=P]');
    const val = (n) => W.locator(`tr[data-point="${n}"] .val b`).innerText().then((x) => (x === '—' ? null : Number(x)));
    const lcd = (k) => W.locator(`[data-reading=${k}] b`).innerText().then(Number);
    const open = async (n) => { if (!(await G.count()) || !(await W.locator(`tr[data-point="${n}"].on`).count())) { const add = W.locator(`[data-add="${n}"]`); await ((await add.count()) ? add : W.locator(`tr[data-point="${n}"]`)).click(); await G.waitFor(); } };
    const near = (a, b, d) => a !== null && Math.abs(a - b) <= d;
    const out = () => W.evaluate((el) => [...el.querySelectorAll('*')].filter((e) => e.scrollWidth > e.clientWidth + 2 && getComputedStyle(e).overflowX === 'visible' && e.clientWidth > 0 && !e.closest('svg') && e.offsetParent).slice(0, 6).map((e) => e.className + ' ' + e.scrollWidth + '>' + e.clientWidth));
    const flat = async (l) => (await l.innerText()).replace(/\s+/g, ' ');

    const V = W.locator('[data-k=daq-regs]'), row = (a) => V.locator(`tr[data-addr="${a}"]`), cell = (a, t) => row(a).locator(`[data-t=${t}]`);
    const num = (l) => l.innerText().then(Number);
    const check = async () => { await W.locator('[data-k=daq-check]').click(); await p.waitForTimeout(900); return flat(W.locator('[data-k=daq-result]')); };
    const connect = async (host, unit) => { await W.locator('[data-k=daq-add-conn]').click(); await F.locator('[data-f=host]').fill(host); if (unit) { await F.locator('[data-f=unit] input').fill(String(unit)); await F.locator('[data-f=unit] input').press('Tab'); } };

    // ---- d10: 24 registers without a description
    const p10 = await enter('d10');
    ok(`${lang}: the register viewer is open, it wants a connection first`, (await V.count()) === 1 && (zh ? /先建一个/ : /connection first/).test(await V.innerText()) && await W.locator('[data-k=daq-look]').isDisabled());
    ok(`${lang}: all that is known is the range`, /0 – 23/.test(await W.locator('[data-k=daq-ranges]').innerText()) && (await W.locator('.regs').count()) === 1, await flat(W.locator('[data-k=daq-ranges]')));
    await shot('1_unknown');
    await connect('192.168.40.11');
    ok(`${lang}: the range of the device is filled in`, await until(async () => (await V.locator('[data-f=qty] input').inputValue()) === '24' && (await V.locator('[data-f=addr] input, input[data-f=addr]').first().inputValue()) === '0'));
    await W.locator('[data-k=daq-look]').click();
    ok(`${lang}: 24 registers without a single point`, (await until(async () => (await V.locator('tr[data-addr]').count()) === 24)) && (await W.locator('tr[data-point]:not(.todo)').count()) === 0, await V.locator('tr[data-addr]').count());
    ok(`${lang}: the set temperature is there, ten times as large`, (await num(cell(4, 'uint16'))) === 600 && /0258/.test(await row(4).innerText()), await flat(row(4)));
    await shot('2_read');
    await W.locator('[data-k=daq-remember]').click();
    await W.locator('[data-op=sp_up]').click(); await W.locator('[data-op=sp_up]').click();
    ok(`${lang}: set +2 °C: register 4 follows and says what it was`, await until(async () => (await num(cell(4, 'uint16'))) === 620 && (zh ? /原来 600/ : /was 600/).test(await row(4).innerText())), await flat(row(4)));
    await W.locator('[data-k=daq-only]').click();
    const left = await V.locator('tr[data-addr]').evaluateAll((a) => a.map((x) => +x.dataset.addr));
    ok(`${lang}: only what has changed: the set value and the measured ones, not version, station or limits`, left.includes(4) && left.length > 3 && left.length < 13 && ![0, 1, 2, 3].some((a) => left.includes(a)), left);
    await shot('3_changed');
    await W.locator('[data-k=daq-only]').click();
    ok(`${lang}: a click needs an open point`, (zh ? /打开一个点/ : /[Oo]pen a point/).test(await V.locator('.tip').innerText()), await V.locator('.tip').innerText());
    await open('hw_set'); await cell(4, 'int16').click();
    ok(`${lang}: a click fills in area, address and type`, (await G.locator('[data-f=addr] input, input[data-f=addr]').first().inputValue()) === '4' && (await cell(4, 'int16').evaluate((e) => e.classList.contains('on'))) && await until(async () => (await val('hw_set')) === 620), await val('hw_set'));
    await G.locator('[data-f=scale]').fill('0.1');
    ok(`${lang}: with the scale it is the set temperature`, await until(async () => (await val('hw_set')) === 62 && (await lcd('sp')) === 62), [await val('hw_set'), await lcd('sp')]);
    // supply temperature: the register next to it first
    await open('hw_supply'); await cell(8, 'int16').click(); await G.locator('[data-f=scale]').fill('0.1');
    await check();
    ok(`${lang}: the wrong register: operate the device`, await until(async () => (zh ? /会不会跟着变/ : /see whether it follows/).test(await W.locator('[data-why=hw_supply]').innerText())), await flat(W.locator('[data-why=hw_supply]')));
    await cell(7, 'int16').click();
    ok(`${lang}: the right one keeps the scale and matches the panel`, await until(async () => near(await val('hw_supply'), await lcd('ts'), 0.4)), [await val('hw_supply'), await lcd('ts')]);
    for (const [n, a, t, k] of [['hw_return', 8, 'int16', '0.1'], ['hw_press', 9, 'uint16', '0.001'], ['hw_freq', 10, 'uint16', '0.01'], ['hw_state', 13, 'uint16', '1']]) { await open(n); await cell(a, t).click(); await G.locator('[data-f=scale]').fill(k); await p.waitForTimeout(250); }
    await check(); ok(`${lang}: all six points right`, await until(async () => (await W.locator('.res.ok').count()) === 1), await flat(W.locator('[data-k=daq-result]')));
    await shot('4_done');
    await W.locator('[data-k=daq-look]').click();
    ok(`${lang}: stop: nothing is read any more, the numbers stay`, await until(async () => (await api('GET', `/api/p/${p10}/cells/CELL1/daq`, null, P, lang)).state.look === null) && (await V.locator('tr[data-addr]').count()) === 24);
    // a range the device does not have
    await V.locator('[data-f=addr] input, input[data-f=addr]').first().fill('10'); await W.locator('[data-k=daq-look]').click();
    ok(`${lang}: a range that is too long: the reason, the connection stays online`, await until(async () => /02/.test(await V.locator('[data-k=daq-look-err]').innerText())) && (await W.locator('.conn.online').count()) === 1, await V.innerText().then((x) => x.slice(0, 200)));
    await W.locator('[data-k=daq-log]').click(); await p.waitForTimeout(500);
    ok(`${lang}: the messages are one click away`, (await W.locator('[data-k=daq-frames]').count()) === 1 && (await V.count()) === 0);
    await p.locator('[data-k=submit-score]').click();
    const best = (id) => until(async () => (await api('GET', '/api/teach/my/courses', null, P)).courses.find((c) => c.course === 'data_acquisition').chapters.flatMap((c) => c.lessons).find((l) => l.id === id).best === 100, 40000);
    ok(`${lang}: submitted: 100 points`, await best('d10'));

    // ---- d11: 32-bit values and a status word
    await enter('d11'); await connect('192.168.40.12', 2);
    ok(`${lang}: input registers from 100`, await until(async () => (await V.locator('[data-f=addr] input, input[data-f=addr]').first().inputValue()) === '100') && (zh ? /输入寄存器/ : /[Ii]nput reg/).test(await V.locator('[data-f=area]').innerText()), await V.locator('[data-f=area]').innerText());
    await W.locator('[data-k=daq-look]').click(); await until(async () => (await V.locator('tr[data-addr]').count()) === 24);
    const f0 = await num(cell(102, 'float32'));
    await V.locator('[data-f=order]').click(); await p.locator('.el-select-dropdown__item:visible', { hasText: 'CDAB' }).click();
    ok(`${lang}: another byte order: the weight makes sense`, !(Math.abs(f0 - (await lcd('w'))) < 3) && await until(async () => near(await num(cell(102, 'float32')), await lcd('w'), 3)), [f0, await num(cell(102, 'float32')), await lcd('w')]);
    await open('mx_weight'); await cell(102, 'float32').click();
    ok(`${lang}: a click takes the byte order along`, await until(async () => near(await val('mx_weight'), await lcd('w'), 3)) && /CDAB/.test(await G.innerText()), await val('mx_weight'));
    await W.locator('[data-k=daq-remember]').click(); await W.locator('[data-op=valve_open]').click();
    ok(`${lang}: the valve is opened: bit 5 of the status word changes`, await until(async () => (await row(100).locator('.ch').count()) === 1 && (await row(100).locator('[data-bit="5"].ch').count()) === 1), await row(100).locator('.ch').count());
    await shot('5_bits');
    await open('mx_valve'); await row(100).locator('[data-bit="5"]').click();
    ok(`${lang}: a click on the bit fills it in`, await until(async () => (await W.locator('tr[data-point=mx_valve] .val b').innerText()) === '1' || /ON|1/.test(await W.locator('tr[data-point=mx_valve] .val').innerText())) && (await row(100).locator('[data-bit="5"].on').count()) === 1, await flat(W.locator('tr[data-point=mx_valve]')));
    for (const [n, f] of [['mx_run', () => row(100).locator('[data-bit="3"]').click()], ['mx_total', async () => { await cell(106, 'uint32').click(); await G.locator('[data-f=scale]').fill('0.1'); }], ['mx_temp', async () => { await cell(108, 'int16').click(); await G.locator('[data-f=scale]').fill('0.1'); }], ['mx_speed', async () => { await cell(110, 'int16').click(); await G.locator('[data-f=scale]').fill('0.1'); }]]) { await open(n); await f(); await p.waitForTimeout(250); }
    await check(); ok(`${lang}: the mixing tank: all six points right`, await until(async () => (await W.locator('.res.ok').count()) === 1), await flat(W.locator('[data-k=daq-result]')));
    const o1 = await out(); ok(`${lang}: nothing sticks out`, !o1.length, o1);
    if (!zh) ok('en: no Chinese in the window', !HAN.test(await W.innerText()), (await W.innerText()).split('\n').filter((x) => HAN.test(x)).slice(0, 5));

    // ---- d12: the manual of an older version
    await enter('d12'); await connect('192.168.40.13');
    ok(`${lang}: the old manual is shown as such`, /V1\.2/.test(await W.locator('.dev h4, h4').allInnerTexts().then((x) => x.join(' '))) && (await W.locator('[data-k=daq-ranges]').count()) === 0);
    ok(`${lang}: the viewer starts with the registers the device has`, await until(async () => (await V.locator('[data-f=qty] input').inputValue()) === '16'));
    await W.locator('[data-k=daq-look]').click(); await until(async () => (await V.locator('tr[data-addr]').count()) === 16);
    ok(`${lang}: the outlet temperature is two registers further on`, near(await num(cell(2, 'int16')) / 10, await lcd('tout'), 0.4), [await num(cell(2, 'int16')), await lcd('tout')]);
    await shot('6_old');
    // the narrow sidebar
    await p.locator('[data-float=daq-float] .fw-h button').last().click();
    await p.evaluate(() => window.dispatchEvent(new CustomEvent('vf:open-panel', { detail: { id: 'daq' } })));
    await p.waitForSelector('[data-k=daq-panel]', { timeout: 15000 }); await W.locator('[data-tab=daq-regs]').click(); await p.waitForTimeout(600);
    if (!(await V.locator('tr[data-addr]').count())) await W.locator('[data-k=daq-look]').click();
    ok(`${lang}: the viewer in the narrow sidebar`, await until(async () => (await V.locator('tr[data-addr]').count()) > 5));
    const o3 = await out(); ok(`${lang}: narrow: nothing sticks out`, !o3.length, o3);
    await shot('7_side');
    await p.evaluate(() => window.dispatchEvent(new CustomEvent('vf:close-panel'))); await shot('8_scene');
    ok(`${lang}: no page errors`, !errs.length, errs);
    await p.context().close();
  }));
  await br.close();
  const bad = res.filter((r) => !r[1]);
  console.log(`\n${res.length - bad.length}/${res.length} passed` + (bad.length ? '; failed: ' + bad.map((r) => r[0]).join(', ') : ''));
  process.exit(bad.length ? 1 : 0);
})().catch((e) => { console.error('ERROR', e); process.exit(1); });
