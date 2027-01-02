// 7.2.4: acquisition tasks made by teachers: the form in the course editor, trial run, preview, publishing to a class, solved by a
// student. Once in Chinese and once in English. Only against a temporary server.
//   VF_URL=http://127.0.0.1:9131 node tests/daq_own_ui.js
const path = require('path');
const { chromium } = require(path.join(process.env.APPDATA || '', 'npm/node_modules/playwright'));
const B = process.env.VF_URL || 'http://127.0.0.1:8800';
const OUT = process.env.SHOT_DIR || path.join(__dirname, 'shots_daq_own');
require('fs').mkdirSync(OUT, { recursive: true });
const res = [];
const ok = (n, c, d = '') => { res.push([n, !!c]); console.log((c ? 'PASS ' : 'FAIL ') + n, String(typeof d === 'string' ? d : JSON.stringify(d)).slice(0, 400)); };
const api = async (m, u, b, t, lang = 'zh-CN') => {
  const r = await fetch(B + u, { method: m, headers: { 'Content-Type': 'application/json', 'X-Lang': lang, ...(t ? { Authorization: 'Bearer ' + t } : {}) }, body: b ? JSON.stringify(b) : undefined });
  if (!r.ok) throw new Error(`${m} ${u} ${r.status} ${await r.text()}`);
  return r.json();
};
const login = async (u, p) => (await api('POST', '/api/login', { username: u, password: p })).token;
const HAN = /[一-龥]/;
const I = (k) => `input[data-k="${k}"], [data-k="${k}"] input`;
const until = async (f, ms = 15000) => { const t = Date.now(); for (;;) { const v = await f().catch(() => null); if (v || Date.now() - t > ms) return v; await new Promise((r) => setTimeout(r, 250)); } };

(async () => {
  const S = Date.now().toString(36);
  const A = await login('admin', 'honey123');
  await api('POST', '/api/admin/users', { username: 'ot_' + S, name: 'Teacher O', role: 'teacher', password: 'teach123' }, A);
  const T = await login('ot_' + S, 'teach123');
  const cid = (await api('POST', '/api/teach/classes', { name: 'own ' + S }, T)).id;
  await api('POST', `/api/teach/classes/${cid}/roster`, { csv: `学号,姓名,密码\noz_${S},Student Z,stu12345\noe_${S},Student E,stu12345\n` }, T);
  const br = await chromium.launch({ headless: true, args: ['--use-angle=swiftshader'] });
  const page = async (lang, tok, errs) => {
    const ctx = await br.newContext({ viewport: { width: 1500, height: 1040 }, locale: lang });
    await ctx.addInitScript(([l, t]) => { try { localStorage.setItem('vf_lang', l); localStorage.setItem('vf_token', t); localStorage.setItem('vf_teach_tour', '1'); localStorage.setItem('vf_guide_off', '1'); localStorage.setItem('vf_welcome_off', '1'); sessionStorage.setItem('vf_pw_later', '1'); } catch { /* */ } }, [lang, tok]);
    const pg = await ctx.newPage(); pg.on('pageerror', (e) => errs.push(e.message)); return pg;
  };
  await Promise.all(['zh-CN', 'en'].map(async (lang) => {
    const zh = lang === 'zh-CN', errs = [];
    // ---- teacher: a lesson in the course editor
    const p = await page(lang, T, errs);
    const shot = (n) => p.screenshot({ path: `${OUT}/${lang}_${n}.png` });
    await p.goto(B + '/courses', { waitUntil: 'networkidle' }); await p.waitForTimeout(1200);
    await p.locator('[data-k="new-course"]').click(); await p.waitForTimeout(500);
    const name = `O ${lang} ${S}`;
    await p.locator('.el-message-box input').fill(name);
    await p.locator('.el-message-box__btns button').last().click();
    await p.waitForSelector('[data-k="course-editor"]', { timeout: 20000 }); await p.waitForTimeout(1200);
    await p.locator('[data-k="add-lesson-0"]').click(); await p.waitForTimeout(400);
    await p.locator('.el-dropdown-menu__item[data-tpl="daq"]:visible').click(); await p.waitForTimeout(700);
    await p.locator(I('ce-l-title')).fill(zh ? '空压站没有数据' : 'No data from the air station');
    await p.locator('.ltabs .el-tabs__item').nth(1).click(); await p.waitForTimeout(500);
    const O = p.locator('[data-k=own-task]'), R = O.locator('[data-k=own-result]');
    const flat = async (l) => (await l.innerText()).replace(/\s+/g, ' ');
    const pick = async (box, text) => { await box.click(); await p.waitForTimeout(400); await p.locator('.el-select-dropdown__item:visible', { hasText: text }).first().click(); await p.waitForTimeout(300); };
    const ready = (re, ms = 8000) => until(async () => (re.test(await flat(R)) ? flat(R) : null), ms);
    await p.locator('[data-k="ce-daq-own"]').click(); await O.waitFor({ timeout: 10000 }); await p.waitForTimeout(900);
    ok(`${lang}: a task of one's own starts as a copy of the ready-made one`, (await O.locator('.dev').count()) === 1 && (await O.locator('.pts tr:not(.off)[data-sig]').count()) >= 3 && !!(await ready(zh ? /可以用了/ : /^Ready/)), await flat(R).catch(() => ''));
    await shot('1_copy');
    // the first device becomes a power meter on RS-485, then a wireless sensor is added
    await pick(O.locator('.dev').nth(0).locator('[data-f=type]'), zh ? '三相电力仪表' : 'Three-phase power meter');
    ok(`${lang}: another device type: its own signals, nothing chosen yet, and it says so`, (await O.locator('.dev').nth(0).locator('.pts tr:not(.off)[data-sig]').count()) === 0 && !!(await ready(zh ? /还没有要采的点/ : /Nothing to collect/)), await flat(R));
    await pick(O.locator('.dev').nth(0).locator('[data-f=link]'), 'RTU');
    const box = (d, i) => O.locator('.dev').nth(d).locator('.pts tbody tr').nth(i).locator('.ck .el-checkbox');
    for (const i of [0, 4, 5]) await box(0, i).click();
    await O.locator('[data-k=own-add-dev]').click(); await p.waitForTimeout(300);
    await pick(O.locator('.dev').nth(1).locator('[data-f=type]'), zh ? '无线振动传感器' : 'Wireless vibration sensor');
    await O.locator('.dev').nth(1).locator('[data-k=own-all]').click();
    ok(`${lang}: two devices, eight points`, !!(await ready(zh ? /2 台设备，8 个点/ : /Devices: 2, points: 8/)), await flat(R));
    const names = await O.locator('.pts .mono input').evaluateAll((es) => es.map((e) => e.value));
    ok(`${lang}: the points have names already, all different`, names.length === 8 && new Set(names).size === 8 && names.every((x) => /^[a-z0-9_]+$/.test(x)), names);
    const nm = O.locator('.dev').nth(0).locator('.pts .mono input').nth(1);
    await nm.fill(names[0]); await nm.press('Enter');
    ok(`${lang}: a name used twice is reported`, !!(await ready(zh ? /点名重复/ : /used twice/)), await flat(R));
    await nm.fill('main_power'); await nm.press('Enter');
    // set up already, with faults
    await O.locator('[data-k=own-given]').click(); await p.waitForTimeout(300);
    ok(`${lang}: everything set up and nothing to do: reported`, !!(await ready(zh ? /没有事可做/ : /nothing to do/)), await flat(R));
    await O.locator('[data-k=own-add-fault]').click(); await p.waitForTimeout(300);
    await pick(O.locator('[data-fault="0"] [data-f=kind]'), zh ? '波特率' : 'Baud rate');
    await O.locator('[data-k=own-add-fault]').click(); await p.waitForTimeout(300);
    await pick(O.locator('[data-fault="1"] .w1').nth(0), names[3]);
    const kinds = await (async () => { await O.locator('[data-fault="1"] [data-f=kind]').click(); await p.waitForTimeout(400); const x = await p.locator('.el-select-dropdown__item:visible').allInnerTexts(); await p.keyboard.press('Escape'); return x; })();
    ok(`${lang}: only faults that fit the point are offered`, kinds.length === 1 && (zh ? /倍率/ : /Scale/).test(kinds[0]), kinds);
    ok(`${lang}: it says how many points do not work at the start`, !!(await ready(zh ? /有 4 个点不正常/ : /^Ready.* do not work when students open it: 4/)), await flat(R));
    await O.locator('[data-k=own-upload]').click();
    ok(`${lang}: the grading criteria follow the task`, !!(await until(async () => (await p.locator('.rubric .el-checkbox').count()) >= 4)), await p.locator('.rubric').innerText().catch(() => ''));
    await O.locator('[data-k=own-upload]').click(); await p.waitForTimeout(900);
    const t0 = await p.locator('.ce-form').innerText();
    ok(`${lang}: form in one language`, zh ? /学生打开时/.test(t0) : !HAN.test(t0), t0.match(HAN) ? t0.split('\n').filter((x) => HAN.test(x)) : '');
    await shot('2_form'); await R.scrollIntoViewIfNeeded(); await p.waitForTimeout(300); await shot('3_form_end');
    const over = await O.evaluate((el) => [...el.querySelectorAll('*')].filter((e) => e.scrollWidth > e.clientWidth + 2 && getComputedStyle(e).overflowX === 'visible' && e.clientWidth > 0 && !e.closest('svg') && e.offsetParent).slice(0, 6).map((e) => e.className + ' ' + e.scrollWidth + '>' + e.clientWidth));
    ok(`${lang}: nothing sticks out of the form`, !over.length, over);
    await p.locator('[data-k="ce-save"]').click(); await p.waitForTimeout(1500);
    const d = (await api('GET', '/api/teach/authoring', null, T)).find((c) => c.name === name);
    let full = await api('GET', `/api/teach/authoring/${d.id}`, null, T, lang);
    const L = full.course.chapters[0].lessons[0];
    ok(`${lang}: saved with the lesson`, L.kind === 'cell' && /^daq_u_[0-9a-f]{16}$/.test(L.scene) && L.daq.points.length === 8 && L.daq.faults.length === 2 && !full.errors, { scene: L.scene, issues: full.issues });
    await p.locator('[data-k="ck-baseline"]').waitFor({ timeout: 40000 }).catch(() => null); await p.waitForTimeout(500);
    const tb = await flat(p.locator('[data-k="ck-baseline"]')).catch(() => '');
    ok(`${lang}: trial run: the start 0, the reference 100`, /\b0\b/.test(tb) && /100/.test(tb) && (zh || !HAN.test(tb)), tb);
    await p.locator('[data-k="ce-checks"]').scrollIntoViewIfNeeded().catch(() => null); await shot('4_checks');
    // the form again after a reload
    await p.goto(`${B}/courses`, { waitUntil: 'networkidle' }); await p.waitForTimeout(1200);
    const mineCard = p.locator(`[data-k=my-courses] [data-course="${d.id}"]`);
    await mineCard.locator('[data-k=edit-course]').click(); await p.waitForSelector('[data-k="course-editor"]', { timeout: 20000 }); await p.waitForTimeout(800);
    await p.locator('.tn.ls').first().click(); await p.waitForTimeout(300); await p.locator('.ltabs .el-tabs__item').nth(1).click(); await O.waitFor(); await p.waitForTimeout(900);
    const again = await O.locator('.pts .mono input').evaluateAll((es) => es.map((e) => e.value));
    ok(`${lang}: opened again: the same devices, points and faults`, (await O.locator('.dev').count()) === 2 && again.length === 8 && again[1] === 'main_power' && (await O.locator('.flt').count()) === 2, again);
    // ---- a student solves it
    await api('POST', `/api/teach/authoring/${d.id}/publish`, {}, T, lang);
    await api('POST', `/api/teach/courses/${d.id}/publish`, { class_id: cid, open_all: true }, T, lang);
    const u = (zh ? 'oz_' : 'oe_') + S, P = await login(u, 'stu12345'), e2 = [];
    const mine = async () => (await api('GET', '/api/teach/my/courses', null, P, lang)).courses.find((c) => c.course === d.id).chapters[0].lessons[0];
    const les = await mine();
    await api('POST', `/api/teach/assignments/${les.aid}/sandbox`, {}, P);
    const q = await page(lang, P, e2);
    const got = [];                                                      // everything the page of the student loads
    q.on('response', async (r) => { if (/json/.test(r.headers()['content-type'] || '') && !/cells.catalog/.test(r.url())) { const x = await r.text().catch(() => ''); if (/"(found|broken|faults)":\s*[[{]\s*["{]/.test(x)) got.push(r.url().replace(B, '') + ' ' + x.match(/.{40}"(found|broken|faults)":\s*[[{]\s*["{].{60}/)?.[0]); } });
    await q.goto(`${B}/p/sb-${u}-${les.aid}/workbench`);
    await q.waitForSelector('[data-k=daq-panel]', { timeout: 40000 }); await q.waitForTimeout(3500);
    const W = q.locator('[data-k=daq-panel]');
    const brief = await flat(q.locator('[data-k=lesson-detail]'));
    ok(`${lang}: the student reads devices, points and what to do`, /main_power/.test(brief) && /COM1/.test(brief) && (zh ? /先看哪些点不正常/ : /which points/i).test(brief) && (zh || !HAN.test(brief.replace(/Student E/g, ''))), brief.slice(0, 500));
    await q.screenshot({ path: `${OUT}/${lang}_5_student.png` });
    ok(`${lang}: gateway: two connections and eight points are there`, (await W.locator('.conn[data-conn]').count()) === 2 && (await W.locator('tr[data-point]').count()) === 8, await W.locator('tr[data-point]').count());
    const V = await api('GET', `/api/p/sb-${u}-${les.aid}/cells/CELL1/daq`, null, P, lang).catch((e) => ({ err: String(e) }));
    ok(`${lang}: the gateway state has no answers either`, !V.err && !/"found"|"broken"/.test(JSON.stringify(V)), V.err || Object.keys(V));
    ok(`${lang}: the meter does not answer`, await until(() => W.locator('.conn[data-conn=C1].offline').count(), 20000));
    await W.locator('[data-dev=D1]').click(); await q.waitForTimeout(300);
    await W.locator('[data-site=baud] .el-select').click(); await q.waitForTimeout(400);
    await q.locator('.el-select-dropdown__item:visible', { hasText: /^9600$/ }).first().click();
    ok(`${lang}: baud rate set at the device: it answers`, await until(() => W.locator('.conn[data-conn=C1].online').count(), 20000));
    await W.locator(`tr[data-point="${names[3]}"]`).click(); await q.waitForTimeout(400);
    const sc = W.locator('[data-form^=P] [data-f=scale]'), box2 = (await sc.locator('input').count()) ? sc.locator('input') : sc;
    await box2.fill(String(Number(await box2.inputValue()) / 10)); await box2.press('Enter'); await q.waitForTimeout(1500);
    await W.locator('[data-k=daq-check]').click();
    ok(`${lang}: check: everything repaired`, await until(() => W.locator('.res.ok').count()), await flat(W.locator('[data-k=daq-result]')));
    await q.screenshot({ path: `${OUT}/${lang}_6_repaired.png` });
    await q.locator('[data-k=submit-score]').click();
    ok(`${lang}: submitted: 100 points`, await until(async () => (await mine()).best === 100, 40000), await mine());
    ok(`${lang}: the answers are in nothing the page of the student loads`, !got.length, got);
    await q.context().close();
    ok(`${lang}: no page errors`, !errs.length && !e2.length, [errs, e2]);
    await p.context().close();
  }));
  await br.close();
  const bad = res.filter((r) => !r[1]);
  console.log(`\n${res.length - bad.length}/${res.length} passed` + (bad.length ? '; failed: ' + bad.map((r) => r[0]).join(', ') : ''));
  process.exit(bad.length ? 1 : 0);
})().catch((e) => { console.error('ERROR', e); process.exit(1); });
