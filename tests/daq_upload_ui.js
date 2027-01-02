// 7.2.4: upload to a platform in the data acquisition training: login, topic and time stamp, an outage with and without a cache, the
// final exercise. Two students at the same time, one in Chinese and one in English. Only against a temporary server.
//   VF_URL=http://127.0.0.1:9131 node tests/daq_upload_ui.js
const path = require('path');
const { chromium } = require(path.join(process.env.APPDATA || '', 'npm/node_modules/playwright'));
const B = process.env.VF_URL || 'http://127.0.0.1:8800';
const OUT = process.env.SHOT_DIR || path.join(__dirname, 'shots_daq_upload');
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
  await api('POST', '/api/admin/users', { username: 'ut_' + S, name: 'Teacher D', role: 'teacher', password: 'teach123' }, A);
  const T = await login('ut_' + S, 'teach123');
  const cid = (await api('POST', '/api/teach/classes', { name: 'upload ' + S }, T)).id;
  await api('POST', `/api/teach/classes/${cid}/roster`, { csv: `学号,姓名,密码\nuz_${S},Student Z,stu12345\nue_${S},Student E,stu12345\n` }, T);
  await api('POST', '/api/teach/courses/data_acquisition/publish', { class_id: cid, open_all: true }, T);
  const br = await chromium.launch({ headless: true, args: ['--use-angle=swiftshader'] });
  const page = async (lang, tok, errs) => {
    const ctx = await br.newContext({ viewport: { width: 1500, height: 940 }, locale: lang });
    await ctx.addInitScript(([l, t]) => { try { localStorage.setItem('vf_lang', l); localStorage.setItem('vf_token', t); localStorage.setItem('vf_teach_tour', '1'); localStorage.setItem('vf_guide_off', '1'); localStorage.setItem('vf_welcome_off', '1'); sessionStorage.setItem('vf_pw_later', '1'); } catch { /* */ } }, [lang, tok]);
    const pg = await ctx.newPage(); pg.on('pageerror', (e) => errs.push(e.message)); return pg;
  };
  await Promise.all(['zh-CN', 'en'].map(async (lang) => {
    const zh = lang === 'zh-CN', u = (zh ? 'uz_' : 'ue_') + S, errs = [];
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

    const conn = async (id) => { if (!(await W.locator(`[data-form=${id}]`).count())) await W.locator(`.conn[data-conn=${id}]`).click(); await W.locator(`[data-form=${id}]`).waitFor(); return W.locator(`[data-form=${id}]`); };
    const check = async () => { await W.locator('[data-k=daq-check]').click(); await p.waitForTimeout(1500); return flat(W.locator('[data-k=daq-result]')); };
    const cst = (id, s, ms = 20000) => until(() => W.locator(`.conn[data-conn=${id}].${s}`).count(), ms);
    const best = (id) => until(async () => (await api('GET', '/api/teach/my/courses', null, P)).courses.find((c) => c.course === 'data_acquisition').chapters.flatMap((c) => c.lessons).find((l) => l.id === id).best === 100, 40000);
    const put = async (f, v) => { await W.locator(`[data-form=UP] [data-f=${f}]`).fill(String(v)); await p.keyboard.press('Tab'); };       // fill replaces what is there
    const num = async (f, v) => { await W.locator(`[data-form=UP] [data-f=${f}] input`).fill(String(v)); await p.keyboard.press('Tab'); };
    const sel = async (f, text) => { await W.locator(`[data-form=UP] [data-f=${f}]`).click(); await p.locator('.el-select-dropdown__item:visible', { hasText: text }).click(); };
    const got = async () => Number((await W.locator('[data-k=daq-plat-n]').innerText()).match(/\d+/)[0]);
    const cell = (n, i) => W.locator(`[data-plat=${n}] td`).nth(i).innerText();
    const access = async () => { const a = await W.locator('[data-k=daq-platform] dt').allInnerTexts(), b = await W.locator('[data-k=daq-platform] dd').allInnerTexts(); return Object.fromEntries(a.map((k, i) => [k, b[i]])); };

    // ---- d16: login, topic, time stamp
    await enter('d16');
    ok(`${lang}: points are given, the platform view is open, nothing has arrived`, (await until(async () => (await W.locator('tr[data-point] .q.good').count()) === 5)) && (await W.locator('[data-k=daq-plat]').count()) === 1 && (await got()) === 0);
    ok(`${lang}: upload not set up yet`, (await W.locator('.conn[data-conn=UP].idle').count()) === 1 && (zh ? /还没有设置/ : /Not set up yet/).test(await W.locator('.conn[data-conn=UP]').innerText()));
    const r0 = await check();
    ok(`${lang}: check at the start: 0, the server address is missing`, /^0\s*\/\s*100/.test(r0) && (zh ? /还没有填平台的服务器地址/ : /server address of the platform is missing/).test(r0), r0);
    await shot('1_start');
    await conn('UP');
    ok(`${lang}: the form opens together with the access data`, await until(async () => (await W.locator('[data-k=daq-platform]').count()) === 1));
    const a = Object.values(await access());                     // address, port, client ID, user, password, topic
    ok(`${lang}: six access parameters`, a.length === 6 && a[0] === '10.20.0.15' && a[5] === 'v1/gw-air-01/telemetry', a);
    await put('host', a[0]); await num('port', a[1]); await put('client', 'gateway-01'); await put('user', a[3]); await put('password', a[4]); await put('topic', a[5]);
    ok(`${lang}: another client ID: refused, with the reason`, (await cst('UP', 'offline')) && await until(async () => (zh ? /不认识这个客户端 ID/ : /does not know this client ID/).test(await W.locator('[data-form=UP] .ferr').innerText())), await flat(W.locator('[data-form=UP]')));
    await put('client', a[2]);
    ok(`${lang}: the right one: online`, await cst('UP', 'online'));
    await num('every', 2);
    ok(`${lang}: seconds: the data is filed under 1970, the curve stays empty`, (await until(async () => (await got()) >= 2)) && (await until(async () => /1970-01-21/.test(await cell('ac1_pressure', 2)))) && (await W.locator('[data-k=daq-plat-chart] circle').count()) === 0, [await got(), await cell('ac1_pressure', 2)]);
    await shot('2_1970');
    const r1 = await check(); ok(`${lang}: the check says so as well`, /1970-01-21/.test(r1), r1);
    await sel('ts', zh ? /毫秒/ : /Milliseconds/); await num('every', 5); await num('cache', 100);
    ok(`${lang}: milliseconds: today, and dots on the curve`, (await until(async () => /^\d\d:\d\d:\d\d$/.test(await cell('ac1_pressure', 2)))) && (await until(async () => (await W.locator('[data-k=daq-plat-chart] circle').count()) >= 3, 25000)), [await cell('ac1_pressure', 2), await W.locator('[data-k=daq-plat-chart] circle').count()]);
    ok(`${lang}: the platform has the value of the gateway`, await until(async () => Math.abs(Number.parseFloat(await cell('acs_kwh', 1)) - (await val('acs_kwh'))) < 1), [await cell('acs_kwh', 1), await val('acs_kwh')]);
    await put('topic', 'v1/gw-air-01/data'); const n0 = await got();
    ok(`${lang}: wrong topic: still online, and messages nobody reads`, (await until(async () => (await W.locator('[data-k=daq-plat-other]').count()) === 1, 12000)) && (await W.locator('.conn[data-conn=UP].online').count()) === 1 && (await got()) <= n0 + 1);
    await put('topic', a[5]); await W.locator('[data-plat=acs_kw]').click(); await p.waitForTimeout(6000);
    const r2 = await check(); ok(`${lang}: d16: 100`, /^100\s*\/\s*100/.test(r2), r2);
    if (!zh) ok('en: no Chinese in the window', !HAN.test(await W.innerText()), (await W.innerText()).split('\n').filter((x) => HAN.test(x)).slice(0, 5));
    const o1 = await out(); ok(`${lang}: nothing sticks out`, !o1.length, o1);
    await shot('3_d16'); await p.locator('[data-k=submit-score]').click();
    ok(`${lang}: submitted: 100 points`, await best('d16'));

    // ---- d17: an outage, first with the settings found, then with the right ones
    await enter('d17');
    ok(`${lang}: upload is running`, (await cst('UP', 'online')) && await until(async () => (await got()) >= 4));
    const off = W.locator('[data-k=daq-wan]');
    await off.click();
    ok(`${lang}: the gateway notices the outage only after a while`, (await W.locator('.conn[data-conn=UP].online').count()) === 1 && (await cst('UP', 'offline', 15000)));
    await p.waitForTimeout(2500); await off.click();
    ok(`${lang}: back online, and the curve has a gap`, (await cst('UP', 'online', 12000)) && await until(async () => (await W.locator('[data-hole]').count()) === 1), await W.locator('[data-hole]').count());
    await shot('4_gap');
    await conn('UP'); await sel('qos', /^1/); await sel('ts', zh ? /毫秒/ : /Milliseconds/); await num('cache', 6000); await num('every', 5);
    ok(`${lang}: still online`, await cst('UP', 'online')); await p.waitForTimeout(6000);
    const n1 = await W.locator('[data-hole]').count();
    await off.click(); await cst('UP', 'offline', 15000);
    ok(`${lang}: messages pile up in the cache`, await until(async () => /[1-9]\d* ?(条|in cache)|缓存 [1-9]/.test(await W.locator('.conn[data-conn=UP]').innerText()), 15000), await W.locator('.conn[data-conn=UP]').innerText());
    await p.waitForTimeout(5000); await shot('5_cut'); await off.click();
    ok(`${lang}: sent after the outage, in their place on the time axis`, (await cst('UP', 'online', 12000)) && (await until(async () => (await W.locator('circle.late').count()) >= 3)) && await until(async () => (await W.locator('[data-hole]').count()) <= n1), [await W.locator('circle.late').count(), await W.locator('[data-hole]').count(), n1]);
    await p.waitForTimeout(1500); await shot('6_filled');
    const r3 = await check(); ok(`${lang}: d17: 100`, /^100\s*\/\s*100/.test(r3), r3);
    await W.locator('[data-k=daq-log]').click(); await W.locator('[data-k=daq-frames] .el-select').click(); await p.locator('.el-select-dropdown__item:visible').last().click();
    ok(`${lang}: the messages to the platform`, await until(async () => { const x = await W.locator('[data-frame]').allInnerTexts(); return x.length && x.every((y) => /PUBLISH|CONN|!/.test(y)); }));
    await p.locator('[data-k=submit-score]').click(); ok(`${lang}: d17 submitted: 100 points`, await best('d17'));

    // ---- d18: the final exercise as it is found
    await enter('d18');
    ok(`${lang}: three connections, four points still to set up, the upload refused`, (await W.locator('.conn[data-conn^=C]').count()) === 3 && (await W.locator('tr.todo').count()) === 4 && (await cst('UP', 'offline')));
    const r4 = await check(); ok(`${lang}: d18: 0 at the start`, /^0\s*\/\s*100/.test(r4), r4);
    ok(`${lang}: work on site is offered`, (await W.locator('[data-dev=D2]').click(), await W.locator('[data-k=daq-site]').count()) === 1);
    if (!zh) ok('en: no Chinese in the final exercise', !HAN.test(await W.innerText()), (await W.innerText()).split('\n').filter((x) => HAN.test(x)).slice(0, 5));
    const o2 = await out(); ok(`${lang}: nothing sticks out in the final exercise`, !o2.length, o2);
    await shot('7_final');
    await p.locator('[data-float=daq-float] .fw-h button').last().click(); await p.waitForTimeout(500);
    await p.evaluate(() => window.dispatchEvent(new CustomEvent('vf:open-panel', { detail: { id: 'daq' } })));
    await p.waitForSelector('[data-k=daq-panel]', { timeout: 15000 }); await p.waitForTimeout(800);
    await W.locator('[data-tab=daq-plat]').click(); await p.waitForTimeout(600); const o3 = await out();
    ok(`${lang}: narrow: five tabs, nothing sticks out`, (await W.locator('[role=tab][data-tab]').count()) === 5 && !o3.length, o3); await shot('8_side');
    ok(`${lang}: no page errors`, !errs.length, errs);
    await p.context().close();
  }));
  await br.close();
  const bad = res.filter((r) => !r[1]);
  console.log(`\n${res.length - bad.length}/${res.length} passed` + (bad.length ? '; failed: ' + bad.map((r) => r[0]).join(', ') : ''));
  process.exit(bad.length ? 1 : 0);
})().catch((e) => { console.error('ERROR', e); process.exit(1); });
