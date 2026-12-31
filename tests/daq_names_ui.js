// 7.2.1: OPC UA and MQTT in the data acquisition gateway window, in the browser (zh-CN and en).
//   VF_URL=http://127.0.0.1:<port> node tests/daq_names_ui.js      (a temporary server with VF_DEMO=1, never the live 8800 / 8900)
const path = require('path');
const { chromium } = require(path.join(process.env.APPDATA || '', 'npm/node_modules/playwright'));
const B = process.env.VF_URL || 'http://127.0.0.1:8800';
const OUT = process.env.SHOT_DIR || path.join(__dirname, 'shots_daq_names');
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
  await api('POST', '/api/admin/users', { username: 'nt_' + S, name: 'Teacher D', role: 'teacher', password: 'teach123' }, A);
  const T = await login('nt_' + S, 'teach123');
  const cid = (await api('POST', '/api/teach/classes', { name: 'names ' + S }, T)).id;
  await api('POST', `/api/teach/classes/${cid}/roster`, { csv: `学号,姓名,密码\nnz_${S},Student Z,stu12345\nne_${S},Student E,stu12345\n` }, T);
  await api('POST', '/api/teach/courses/data_acquisition/publish', { class_id: cid, open_all: true }, T);
  const br = await chromium.launch({ headless: true, args: ['--use-angle=swiftshader'] });
  const page = async (lang, tok, errs) => {
    const ctx = await br.newContext({ viewport: { width: 1500, height: 940 }, locale: lang });
    await ctx.addInitScript(([l, t]) => { try { localStorage.setItem('vf_lang', l); localStorage.setItem('vf_token', t); localStorage.setItem('vf_teach_tour', '1'); localStorage.setItem('vf_guide_off', '1'); localStorage.setItem('vf_welcome_off', '1'); sessionStorage.setItem('vf_pw_later', '1'); } catch { /* */ } }, [lang, tok]);
    const pg = await ctx.newPage(); pg.on('pageerror', (e) => errs.push(e.message)); return pg;
  };
  await Promise.all(['zh-CN', 'en'].map(async (lang) => {
    const zh = lang === 'zh-CN', u = (zh ? 'nz_' : 'ne_') + S, errs = [];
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

    // ---- d07: OPC UA. The connection comes first and goes online without a point; then the variables can be browsed
    await enter('d07');
    ok(`${lang}: before the connection the address space is empty`, (await W.locator('[data-k=daq-tree] [data-node]').count()) === 0 && (zh ? /在线以后/ : /once a connection/).test(await W.locator('[data-k=daq-tree]').innerText()));
    await shot('1_opcua');
    await W.locator('[data-k=daq-add-conn]').click();
    ok(`${lang}: OPC UA form: port 4840, login, subscription, no unit ID`, (await F.locator('[data-f=port] input').inputValue()) === '4840' && (await F.locator('[data-f=user], [data-f=password], [data-f=mode]').count()) === 3 && (await F.locator('[data-f=unit], [data-f=baud]').count()) === 0);
    await F.locator('[data-f=host]').fill('192.168.30.11');
    ok(`${lang}: online without a point, ten variables in four folders`, (await st('online')) && (await until(async () => (await W.locator('[data-node]').count()) === 10)) && (await W.locator('[data-folder]').count()) === 5, await W.locator('[data-folder]').count());
    await shot('2_tree');
    await open('fill_speed');
    ok(`${lang}: the tree says which point a click fills in`, /fill_speed/.test(await W.locator('[data-k=daq-tree]').innerText()));
    await W.locator('[data-node$="Setpoints.SpeedSet"]').click();
    ok(`${lang}: the set speed is exactly 120`, await until(async () => (await val('fill_speed')) === 120), await val('fill_speed'));
    await W.locator('[data-k=daq-check]').click();
    ok(`${lang}: check: another variable`, await until(async () => (zh ? /另一个变量/ : /another variable/).test(await W.locator('[data-why=fill_speed]').innerText())), await flat(W.locator('[data-why=fill_speed]')));
    await W.locator('[data-node$="Status.SpeedAct"]').click();
    ok(`${lang}: a click fills in the node ID and marks the variable`, (await G.locator('[data-f=node]').inputValue()) === 'ns=2;s=Filler.Status.SpeedAct' && (await W.locator('[data-node$="Status.SpeedAct"].on').count()) === 1);
    ok(`${lang}: the value matches the display`, await until(async () => { const x = await val('fill_speed'); return x !== 120 && near(x, await lcd('speed'), 1.5); }), [await val('fill_speed'), await lcd('speed')]);
    await shot('3_point');
    await W.locator('[data-folder="Filler/Tank"]').click();
    ok(`${lang}: a folder can be folded`, (await W.locator('[data-node]').count()) === 7);
    await W.locator('[data-folder="Filler/Tank"]').click();
    if (!(await W.locator('[data-k=daq-frames]').count())) await W.locator('[data-k=daq-log]').click();
    await W.locator('[data-frame=rx]').first().click();
    ok(`${lang}: the messages: DataChange with node and value`, /DataChange/.test(await W.locator('[data-k=daq-body]').innerText()) && /Filler\.Status\.SpeedAct = \d/.test(await W.locator('[data-k=daq-body]').innerText()), await flat(W.locator('[data-k=daq-body]')));
    await shot('4_messages');
    let over = await out(); ok(`${lang}: OPC UA: nothing sticks out`, !over.length, over);
    if (!zh) ok('en: OPC UA: no Chinese in the window', !HAN.test(await W.innerText()), (await W.innerText()).split('\n').filter((x) => HAN.test(x)).slice(0, 5));

    // ---- d08: MQTT. One connection to the server for both sensors, topic and field from the message
    await enter('d08');
    await W.locator('[data-k=daq-add-conn]').click();
    await F.locator('[data-f=host]').fill('192.168.30.20'); await F.locator('[data-f=user]').fill('gateway'); await F.locator('[data-f=password]').fill('wrong');
    ok(`${lang}: MQTT, wrong password: offline and says why`, (await st('offline')) && (await until(async () => (zh ? /密码不对/ : /wrong user name or password/).test(await F.innerText()))), await flat(F));
    await F.locator('[data-f=password]').fill('collect-01');
    ok(`${lang}: right password: online, both topics listed, both sensors count as connected`, (await st('online')) && (await until(async () => (await W.locator('[data-topic]').count()) === 2)) && /2\D+2/.test(await W.locator('[data-k=daq-online]').innerText()), await W.locator('[data-k=daq-online]').innerText());
    await open('p1_vib');
    ok(`${lang}: no interval to set: the sensor decides`, (await G.locator('[data-f=period]').count()) === 0 && (await G.locator('[data-f=topic], [data-f=path]').count()) === 2);
    await W.locator('[data-path="d.vib.rms"]').first().click();
    ok(`${lang}: a click in the message fills in topic and field`, (await G.locator('[data-f=topic]').inputValue()) === 'plant1/pump1/vibration' && (await G.locator('[data-f=path]').inputValue()) === 'd.vib.rms');
    ok(`${lang}: the value matches the display`, await until(async () => near(await val('p1_vib'), await lcd('rms'), 0.3)), [await val('p1_vib'), await lcd('rms')]);
    await open('p2_temp');
    ok(`${lang}: second sensor: its own topic is unfolded`, await until(async () => (await W.locator('[data-topic]').first().getAttribute('data-topic')) === 'plant1/pump2/vibration' && (await W.locator('[data-path="d.temp"]').count()) === 1));
    await W.locator('[data-path="d.temp"]').click(); await G.locator('[data-f=scale]').fill('0.1');
    ok(`${lang}: integer in the message, scale 0.1`, await until(async () => near(await val('p2_temp'), await lcd('t'), 1)), [await val('p2_temp'), await lcd('t')]);
    await shot('5_mqtt');
    await G.locator('[data-f=topic]').fill('plant1/Pump2/vibration'); await p.waitForTimeout(500);
    await W.locator('[data-k=daq-check]').click();
    ok(`${lang}: a typo in the topic: connected, no data, the check explains it`, await until(async () => (zh ? /这个主题上没有消息/ : /No messages on this topic/).test(await W.locator('[data-why=p2_temp]').innerText())) && (await W.locator('.conn.online').count()) === 1, await flat(W.locator('[data-why=p2_temp]')));
    await W.locator('[data-frame=rx]').first().click();
    ok(`${lang}: the messages: topic and content of a PUBLISH`, /PUBLISH/.test(await W.locator('[data-k=daq-body]').innerText()) && /"vib"/.test(await W.locator('[data-k=daq-body]').innerText()), await flat(W.locator('[data-k=daq-body]')));
    await shot('6_typo');
    over = await out(); ok(`${lang}: MQTT: nothing sticks out`, !over.length, over);
    if (!zh) ok('en: MQTT: no Chinese in the window', !HAN.test(await W.innerText()), (await W.innerText()).split('\n').filter((x) => HAN.test(x)).slice(0, 5));

    // ---- d09: three protocols, set up from the manuals through the API; graded 100
    const pid = await enter('d09'), at = `/api/p/${pid}/cells/CELL1/daq`, d9 = await api('GET', at, null, P, lang);
    const conns = d9.devices.map((d, i) => ({ id: 'C' + (i + 1), name: d.label, proto: d.proto, host: d.net.ip, port: d.net.port || 502, unit: d.net.unit || 1, user: d.net.user || '', password: d.net.password || '', timeout_ms: 1000 }));
    const want = { imm_state: 'State', imm_shots: 'ShotCount', imm_cycle: 'LastCycleTime', imm_temp1: 'Zone1/TempAct', imm_temp2: 'Zone2/TempAct', water_flow: 'q', water_total: 'total', water_press: 'press', shop_kw: 'kw', shop_kwh: 'kwh' };
    const points = d9.task.points.map((t, i) => {
      const k = d9.devices.findIndex((d) => d.id === t.dev), d = d9.devices[k], base = { id: 'P' + (i + 1), name: t.name, conn: 'C' + (k + 1), unit: t.unit, period_ms: t.period_ms, scale: 1, offset: 0 };
      if (d.space) return { ...base, node: d.space.find((x) => x.path.join('/').endsWith(want[t.name])).node, scale: t.name === 'imm_cycle' ? 0.001 : 1 };
      if (d.fields) { const f = d.fields.find((x) => x.key === want[t.name]); return { ...base, topic: d.topic, path: f.path, scale: f.scale || 1 }; }
      const r = d.regs.find((x) => x.key === want[t.name]);
      return { ...base, area: r.area, addr: /^0x/.test(r.addr) ? parseInt(r.addr, 16) : Number(r.addr), dtype: r.dtype, order: r.order, scale: r.scale, offset: r.offset };
    });
    await api('PUT', at + '/work', { conns, points }, P, lang);
    ok(`${lang}: three protocols at once: all online, all points good`, await until(async () => (await W.locator('.conn.online').count()) === 3 && (await W.locator('tr[data-point] .q.good').count()) === 10, 25000), await flat(W.locator('.conns')));
    await W.locator('[data-k=daq-check]').click();
    ok(`${lang}: everything right`, await until(async () => (await W.locator('.res.ok').count()) === 1, 20000), await flat(W.locator('[data-k=daq-result]')));
    await shot('7_three');
    await p.locator('[data-k=submit-score]').click();
    ok(`${lang}: submitted: 100 points`, await until(async () => (await api('GET', '/api/teach/my/courses', null, P)).courses.find((c) => c.course === 'data_acquisition').chapters.flatMap((c) => c.lessons).find((l) => l.id === 'd09').best === 100, 30000));
    await p.locator('[data-float=daq-float] .fw-h button').last().click(); await p.waitForTimeout(1500); await shot('8_scene');
    await p.evaluate(() => window.dispatchEvent(new CustomEvent('vf:open-panel', { detail: { id: 'daq' } })));
    await p.waitForSelector('[data-k=daq-panel]', { timeout: 15000 }); await p.waitForTimeout(600);
    over = await out();
    await W.locator('[data-tab=daq-devices]').click(); await p.waitForTimeout(400); over.push(...await out()); await shot('9_side_tree');
    await W.locator('[data-dev=D2]').click(); await p.waitForTimeout(400); over.push(...await out()); await shot('10_side_topics');
    ok(`${lang}: narrow: nothing sticks out`, !over.length, over);
    ok(`${lang}: no page errors`, !errs.length, errs);
    await p.context().close();
  }));
  await br.close();
  const bad = res.filter((r) => !r[1]);
  console.log(`\n${res.length - bad.length}/${res.length} passed` + (bad.length ? '; failed: ' + bad.map((r) => r[0]).join(', ') : ''));
  process.exit(bad.length ? 1 : 0);
})().catch((e) => { console.error('ERROR', e); process.exit(1); });
