// 7.2.3: troubleshooting in the data acquisition gateway window: a ready configuration, faults in it and at the devices (zh-CN and en).
//   VF_URL=http://127.0.0.1:<port> node tests/daq_faults_ui.js      (a temporary server with VF_DEMO=1, never the live 8800 / 8900)
const path = require('path');
const { chromium } = require(path.join(process.env.APPDATA || '', 'npm/node_modules/playwright'));
const B = process.env.VF_URL || 'http://127.0.0.1:8800';
const OUT = process.env.SHOT_DIR || path.join(__dirname, 'shots_daq_faults');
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
  await api('POST', '/api/admin/users', { username: 'ft_' + S, name: 'Teacher D', role: 'teacher', password: 'teach123' }, A);
  const T = await login('ft_' + S, 'teach123');
  const cid = (await api('POST', '/api/teach/classes', { name: 'faults ' + S }, T)).id;
  await api('POST', `/api/teach/classes/${cid}/roster`, { csv: `学号,姓名,密码\nfz_${S},Student Z,stu12345\nfe_${S},Student E,stu12345\n` }, T);
  await api('POST', '/api/teach/courses/data_acquisition/publish', { class_id: cid, open_all: true }, T);
  const br = await chromium.launch({ headless: true, args: ['--use-angle=swiftshader'] });
  const page = async (lang, tok, errs) => {
    const ctx = await br.newContext({ viewport: { width: 1500, height: 940 }, locale: lang });
    await ctx.addInitScript(([l, t]) => { try { localStorage.setItem('vf_lang', l); localStorage.setItem('vf_token', t); localStorage.setItem('vf_teach_tour', '1'); localStorage.setItem('vf_guide_off', '1'); localStorage.setItem('vf_welcome_off', '1'); sessionStorage.setItem('vf_pw_later', '1'); } catch { /* */ } }, [lang, tok]);
    const pg = await ctx.newPage(); pg.on('pageerror', (e) => errs.push(e.message)); return pg;
  };
  await Promise.all(['zh-CN', 'en'].map(async (lang) => {
    const zh = lang === 'zh-CN', u = (zh ? 'fz_' : 'fe_') + S, errs = [];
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

    const site = (k) => W.locator(`[data-k=daq-site] [data-site=${k}]`), dev = async (d) => { await W.locator(`[data-dev=${d}]`).click(); await p.waitForTimeout(250); };
    const conn = async (id) => { if (!(await W.locator(`[data-form=${id}]`).count())) await W.locator(`.conn[data-conn=${id}]`).click(); await W.locator(`[data-form=${id}]`).waitFor(); return W.locator(`[data-form=${id}]`); };
    const check = async () => { await W.locator('[data-k=daq-check]').click(); await p.waitForTimeout(1200); return flat(W.locator('[data-k=daq-result]')); };
    const cst = (id, s) => until(() => W.locator(`.conn[data-conn=${id}].${s}`).count(), 20000);
    const best = (id) => until(async () => (await api('GET', '/api/teach/my/courses', null, P)).courses.find((c) => c.course === 'data_acquisition').chapters.flatMap((c) => c.lessons).find((l) => l.id === id).best === 100, 40000);

    // ---- d13: a serial bus somebody worked on yesterday
    await enter('d13');
    ok(`${lang}: the connections and points are already there`, (await W.locator('.conn[data-conn]').count()) === 5 && (await W.locator('tr[data-point]:not(.todo)').count()) === 9);
    await cst('C1', 'offline'); await shot('1_bus');
    const texts = await flat(W);
    ok(`${lang}: one connection garbled, others without an answer`, (zh ? /校验不对/ : /garbled/).test(texts) && (zh ? /没有应答/ : /No answer/).test(texts), texts.slice(0, 300));
    const r0 = await check();
    ok(`${lang}: check at the start: nothing repaired, it names symptoms only`, /^0\s*\/\s*100/.test(r0) && !(zh ? /站号|电源/ : /station number|power/i).test((await W.locator('[data-why]').allInnerTexts()).join(' ')), r0);
    if (!zh) ok('en: the check result names the connections in English', !HAN.test(await flat(W)), (await flat(W)).match(/.{20}[\u4e00-\u9fff].{30}/g));
    let F1 = await conn('C1'); await W.locator('[data-k=daq-scan]').click();
    ok(`${lang}: scan: number 2 answers twice, 4 is fine, 1 and 3 are missing`, await until(async () => (await W.locator('[data-k=daq-scanned] .st1').count()) === 2 && (await W.locator('[data-k=daq-scanned] .st1.mixed').innerText()).includes('2')), await flat(W.locator('[data-k=daq-scanned]')));
    await shot('2_scan');
    await dev('D1');
    ok(`${lang}: no power: the display is dark`, (await W.locator('[data-k=daq-face].off').count()) === 1 && (await W.locator('[data-reading=t] b').innerText()) === '');
    ok(`${lang}: work on site: power, station number, baud rate, module`, (await W.locator('[data-k=daq-site] [data-site]').count()) === 4);
    await site('power').locator('.el-switch').click();
    ok(`${lang}: power on: display and connection come back`, (await cst('C1', 'online')) && (await until(async () => (await W.locator('[data-reading=t] b').innerText()) !== '')));
    ok(`${lang}: no old error left on the connection that is back`, !(zh ? /没有应答/ : /No answer/).test(await flat(W.locator('.conn[data-conn=C1]'))), await flat(W.locator('.conn[data-conn=C1]')));
    await dev('D3');
    ok(`${lang}: the replaced controller still has number 2, the plan says 3`, (await site('unit').locator('input').inputValue()) === '2' && /3/.test(await W.locator('[data-k=daq-net]').innerText()));
    await shot('3_site');
    await site('unit').locator('.el-input-number__increase').click();
    ok(`${lang}: number 3 set: both cold stores answer`, (await cst('C2', 'online')) && (await cst('C3', 'online')));
    ok(`${lang}: the meter is still slow`, (zh ? /采得太慢|多久/ : /Too slow|hardly/).test(await (async () => { await check(); return flat(W.locator('[data-why=cs_kw]')); })()), await flat(W.locator('[data-why=cs_kw]')));
    await conn('C5'); await W.locator('[data-k=daq-del]').click();
    if (await W.locator('tr[data-point=old_flow]').count()) { await W.locator('tr[data-point=old_flow]').click(); await W.locator('[data-k=daq-del-point], [data-form^=P] .st').first().click(); }
    await p.waitForTimeout(800); await check();
    ok(`${lang}: everything repaired`, await until(async () => (await W.locator('.res.ok').count()) === 1), await flat(W.locator('[data-k=daq-result]')));
    await shot('4_done'); await p.locator('[data-k=submit-score]').click();
    ok(`${lang}: submitted: 100 points`, await best('d13'));

    // ---- d14: values that are wrong
    await enter('d14');
    ok(`${lang}: four devices online, no alarm`, (await until(async () => (await W.locator('.conn.online').count()) === 4)) && (await W.locator('tr.msg').count()) === 0);
    ok(`${lang}: the cold store shows more than 6500 degrees`, await until(async () => (await val('cold3_temp')) > 6500), await val('cold3_temp'));
    await dev('D2'); const q0 = await val('rw_flow'); const l0 = await lcd('q');
    ok(`${lang}: the flow meter: the display moves, the value does not`, (await until(async () => Math.abs((await lcd('q')) - l0) > 0.3)) && (await val('rw_flow')) === q0, [q0, await val('rw_flow'), l0, await lcd('q')]);
    await shot('5_wrong');
    await site('module').locator('button').click();
    ok(`${lang}: module restarted: the value follows again`, (await until(async () => near(await val('rw_flow'), await lcd('q'), 2))) && (await site('module').locator('.ok').count()) === 1, [await val('rw_flow'), await lcd('q')]);
    await check();
    ok(`${lang}: check: collected value and display next to each other`, /337|338/.test(await W.locator('[data-why=ac3_hours]').innerText()) && /689\d/.test(await W.locator('[data-why=ac3_hours]').innerText()), await flat(W.locator('[data-why=ac3_hours]')));

    // ---- d15: MQTT and OPC UA
    await enter('d15');
    ok(`${lang}: the server cuts the gateway off and says why`, await until(async () => (await cst('C1', 'offline')) && /gateway-01/.test(await flat(W)), 20000));
    if (!(await W.locator('[data-k=daq-frames]').count())) await W.locator('[data-k=daq-log]').click();
    ok(`${lang}: DISCONNECT in the messages`, await until(async () => /DISCONNECT/.test(await W.locator('[data-k=daq-frames]').innerText()) && /142/.test(await W.locator('[data-k=daq-frames]').innerText())));
    await shot('6_taken');
    const FM = await conn('C1'); await FM.locator('[data-f=client]').fill('gateway-02');
    ok(`${lang}: its own client ID: online and staying there`, (await cst('C1', 'online')) && (await p.waitForTimeout(6000), await W.locator('.conn[data-conn=C1].online').count()) === 1);
    ok(`${lang}: values from two days ago are marked as old`, await until(async () => (zh ? /2 天前/ : /2 days ago/).test(await W.locator('tr[data-point=tower_total]').innerText())), await flat(W.locator('tr[data-point=tower_total]')));
    ok(`${lang}: fan 2: hours old`, (zh ? /15 小时前/ : /15 h ago/).test(await W.locator('tr[data-point=fan2_temp]').innerText()), await flat(W.locator('tr[data-point=fan2_temp]')));
    await shot('7_old');
    await dev('D2'); await site('battery').locator('button').click();
    ok(`${lang}: new battery: a fresh value`, await until(async () => !/前|ago/.test(await W.locator('tr[data-point=fan2_temp]').innerText()) && near(await val('fan2_temp'), await lcd('t'), 1)), await flat(W.locator('tr[data-point=fan2_temp]')));
    const FU = await conn('C2'); await FU.locator('[data-f=password]').fill('Imm-2028');
    ok(`${lang}: the new password: the moulding machine is online`, await cst('C2', 'online'));
    const o1 = await out(); ok(`${lang}: nothing sticks out`, !o1.length, o1);
    if (!zh) ok('en: no Chinese in the window', !HAN.test(await W.innerText()), (await W.innerText()).split('\n').filter((x) => HAN.test(x)).slice(0, 5));
    await shot('8_end');
    ok(`${lang}: no page errors`, !errs.length, errs);
    await p.context().close();
  }));
  await br.close();
  const bad = res.filter((r) => !r[1]);
  console.log(`\n${res.length - bad.length}/${res.length} passed` + (bad.length ? '; failed: ' + bad.map((r) => r[0]).join(', ') : ''));
  process.exit(bad.length ? 1 : 0);
})().catch((e) => { console.error('ERROR', e); process.exit(1); });
