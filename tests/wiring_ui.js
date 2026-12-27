// Wiring lesson in the browser (a circuit without a PLC): enter, wire on the drawing, next-step help, submit, score.
//   VF_URL=http://127.0.0.1:<port> node tests/wiring_ui.js      (a temporary server with VF_DEMO=1, never the live 8800 / 8900)
const path = require('path');
const { chromium } = require(path.join(process.env.APPDATA || '', 'npm/node_modules/playwright'));
const B = process.env.VF_URL || 'http://127.0.0.1:8800';
const OUT = process.env.SHOT_DIR || path.join(__dirname, 'shots_wiring');
require('fs').mkdirSync(OUT, { recursive: true });
const res = [];
const ok = (n, c, d = '') => { res.push([n, !!c]); console.log((c ? 'PASS ' : 'FAIL ') + n, String(typeof d === 'string' ? d : JSON.stringify(d)).slice(0, 260)); };
const api = async (m, u, b, t) => {
  const r = await fetch(B + u, { method: m, headers: { 'Content-Type': 'application/json', ...(t ? { Authorization: 'Bearer ' + t } : {}) }, body: b ? JSON.stringify(b) : undefined });
  if (!r.ok) throw new Error(`${m} ${u} ${r.status} ${await r.text()}`);
  return r.json();
};
const login = async (u, p) => (await api('POST', '/api/login', { username: u, password: p })).token;

(async () => {
  const S = Date.now().toString(36);
  const A = await login('admin', 'honey123');
  await api('POST', '/api/admin/users', { username: 'wt_' + S, name: 'Teacher W', role: 'teacher', password: 'teach123' }, A);
  const T = await login('wt_' + S, 'teach123');
  const cid = (await api('POST', '/api/teach/classes', { name: 'wiring ' + S }, T)).id;
  await api('POST', `/api/teach/classes/${cid}/roster`, { csv: `学号,姓名,密码\nws_${S},学生 W,stu12345\n` }, T);
  const aid = (await api('POST', '/api/teach/assignments', { class_id: cid, scene: 'circuit_start_stop__ctrl', title: '起保停控制电路接线', due: '2030-01-01 18:00' }, T)).id;
  const br = await chromium.launch({ headless: true, args: ['--use-angle=swiftshader'] });
  for (const lang of ['zh-CN', 'en']) {                                 // the teacher picks a wiring task in the publish wizard
    const zh = lang === 'zh-CN';
    const ctx = await br.newContext({ viewport: { width: 1500, height: 900 }, locale: lang });
    await ctx.addInitScript((l) => { try { localStorage.setItem('vf_lang', l); } catch { /* */ } }, lang);
    const pg = await ctx.newPage(); const errs = []; pg.on('pageerror', (e) => errs.push(e.message));
    await pg.goto(B + '/login');
    await pg.locator('input').first().fill('wt_' + S);
    await pg.locator('input[type=password]').fill('teach123');
    await pg.keyboard.press('Enter');
    await pg.waitForTimeout(2500);
    await pg.goto(B + '/teach');
    await pg.locator('.tp-tabs > .el-tabs__header .el-tabs__item', { hasText: zh ? '单个作业' : 'Individual Assignments' }).click();
    const W = pg.locator('.publish-wizard:visible');
    await W.locator('[data-scene]').first().waitFor({ timeout: 40000 });
    const ids = await W.locator('[data-scene]').evaluateAll((l) => l.map((x) => x.dataset.scene));
    const w0 = ids.findIndex((x) => x.startsWith('circuit_'));
    ok(`wizard ${lang}: wiring tasks are a group of their own after the PLC scenes`, await W.locator('[data-k=pw-wiring]').count() === 1 && w0 > 10 && ids.slice(w0).length >= 11 && ids.slice(w0).every((x) => /^circuit_.+__/.test(x)), ids.slice(w0));
    const it = W.locator('[data-scene=circuit_fwd_rev__ctrl]');
    await it.scrollIntoViewIfNeeded(); await it.click();
    await W.locator('.pw-scene:visible .right .vp-md').first().waitFor({ timeout: 20000 });
    await pg.waitForTimeout(800);
    await pg.screenshot({ path: `${OUT}/${lang}_0_wizard.png` });
    const right = (await W.locator('.pw-scene:visible .right').innerText()).replace(/\s+/g, ' ');
    ok(`wizard ${lang}: the preview has the task and its rules, no I/O table and no hints tab`, (zh ? /接线/.test(right) && !/I\/O/.test(right) : /connections/.test(right) && !/I\/O|Hints/.test(right) && !/[一-龥]/.test(right)), right.slice(0, 260));
    await W.locator('[data-k=pw-next]').click();
    await W.locator('.el-select:visible').first().click();
    await pg.locator('.el-select-dropdown__item:visible', { hasText: 'wiring ' + S }).first().click();
    await W.locator('[data-k=pw-next]').click(); await pg.waitForTimeout(400);
    ok(`wizard ${lang}: no failure settings for a wiring task`, !(new RegExp(zh ? '故障' : 'ailures')).test(await W.locator('.pw-pane:visible').innerText()));
    await W.locator('[data-k=pw-next]').click(); await pg.waitForTimeout(400);
    await pg.screenshot({ path: `${OUT}/${lang}_0_confirm.png` });
    const last = await W.locator('.pw-pane:visible').innerText();
    ok(`wizard ${lang}: the last page talks about wiring, not about a program`, zh ? /沙箱接线/.test(last) && !/写程序/.test(last) : /wire the circuit/.test(last) && !/program/i.test(last), last.slice(-160));
    const n0 = (await api('GET', `/api/teach/assignments?class_id=${cid}`, null, T)).length;
    await W.locator('[data-k=pw-publish]').click(); await pg.waitForTimeout(2500);
    const as = await api('GET', `/api/teach/assignments?class_id=${cid}`, null, T);
    ok(`wizard ${lang}: published`, as.length === n0 + 1 && as.some((x) => x.scene === 'circuit_fwd_rev__ctrl') && !errs.length, [n0, as.length, errs]);
    await ctx.close();
  }
  for (const lang of ['zh-CN', 'en']) {
    const zh = lang === 'zh-CN';
    const ctx = await br.newContext({ viewport: { width: 1500, height: 900 }, locale: lang });
    await ctx.addInitScript((l) => { try { localStorage.setItem('vf_lang', l); } catch { /* */ } }, lang);
    const pg = await ctx.newPage();
    const errs = [];
    pg.on('pageerror', (e) => errs.push(e.message));
    await pg.goto(B + '/login');
    await pg.locator('input').first().fill('ws_' + S);
    await pg.locator('input[type=password]').fill('stu12345');
    await pg.keyboard.press('Enter');
    await pg.waitForTimeout(2500);
    const P = `sb-ws_${S}-${aid}`;
    const tok = await login('ws_' + S, 'stu12345');
    if (zh) await api('POST', `/api/teach/assignments/${aid}/sandbox`, {}, tok);
    else await api('POST', `/api/teach/assignments/${aid}/sandbox/reset`, { clear_program: true }, tok);
    await pg.goto(`${B}/p/${P}/workbench`);
    await pg.waitForSelector('[data-k=lesson-detail]', { timeout: 40000 });
    await pg.waitForSelector('[data-k=circuit-sheet]', { timeout: 40000 });
    await pg.waitForTimeout(4000);
    const later = pg.locator('.el-dialog:visible button', { hasText: zh ? '以后' : 'Later' });
    if (await later.count()) await later.first().click();
    const det = pg.locator('[data-k=lesson-detail]');
    const txt = async () => (await det.innerText()).replace(/\s+/g, ' ');
    let t = await txt();
    await pg.screenshot({ path: `${OUT}/${lang}_1_start.png` });
    ok(`${lang}: the lesson has a task text and is marked as wiring, no PLC wording`, (zh ? /接线/.test(t) && /检查接线/.test(t) : /Wiring/.test(t) && /Check wiring/.test(t)) && !/PLC/.test(t), t.slice(0, 260));
    const sub = pg.locator('[data-k=submit-score]');
    ok(`${lang}: nothing wired: submit is off`, await sub.isDisabled());
    await sub.locator('xpath=..').hover();
    await pg.waitForTimeout(700);
    const tip = await pg.locator('.el-popper:visible').allInnerTexts();
    ok(`${lang}: ... and the tip talks about wiring`, tip.some((x) => (zh ? x.includes('还没有接线') : x.includes('Nothing wired yet'))), tip);
    await det.locator('.el-tabs__item', { hasText: zh ? '评分' : 'Grading' }).first().click();
    await pg.waitForTimeout(500);
    t = await txt();
    await pg.screenshot({ path: `${OUT}/${lang}_2_rules.png` });
    ok(`${lang}: grading tab: connections 60 points and the power-on tests`, /60/.test(t) && (zh ? /接线和原理图一致/.test(t) && /通电试车/.test(t) : /Wiring matches the diagram/.test(t) && /Power-on test/.test(t)), t.slice(-330));
    // wire on the drawing: mode "wire", click two terminals
    const cell = (await api('GET', `/api/teach/assignments/${aid}/live`, null, tok)).bid;
    const C = `/api/p/${P}/cells/${cell}/circuit`;
    const missing = async () => (await api('POST', C + '/check', { tests: false }, tok)).missing;
    let m = await missing();
    const n0 = m.length;
    ok(`${lang}: the circuit window is open on the sheet to wire, in wiring mode`, await pg.locator('.sheets button.on[data-sheet=ctrl]').count() === 1 && await pg.locator('.modes button.on[data-mode=wire]').count() === 1);
    const term = (x) => pg.locator(`[data-k=circuit-sheet] [data-term="${x}"]`).first();
    for (let i = 0; i < 2; i++) {
      for (const x of m[0]) { await term(x).click({ force: true }); await pg.waitForTimeout(350); }
      await pg.waitForTimeout(900);
      m = await missing();
    }
    ok(`${lang}: two wires made by clicking terminals`, m.length === n0 - 2, `${n0} -> ${m.length}`);
    await pg.waitForTimeout(3500);
    ok(`${lang}: submit is on now`, await sub.isEnabled());
    await pg.locator('[data-k=hint-next]').click();
    await pg.waitForTimeout(1500);
    t = await txt();
    await pg.screenshot({ path: `${OUT}/${lang}_3_hint.png` });
    ok(`${lang}: "show next step" names a missing connection`, t.includes(m[0][0]) && t.includes(m[0][1]), t.slice(0, 260));
    for (let i = 0; i < 12 && (m = await missing()).length; i++) await api('POST', C + '/wires', { from: m[0][0], to: m[0][1] }, tok);
    await sub.click();
    await pg.waitForTimeout(5000);
    t = await txt();
    await pg.screenshot({ path: `${OUT}/${lang}_4_score.png` });
    ok(`${lang}: all connected: 100 points on the grades tab`, /100 ?\/ ?100/.test(t) && (zh ? /接对 7 \/ 7 处/.test(t) : /7 of 7 connections right/.test(t) && !/[一-龥]/.test(t)), t.slice(-330));
    ok(`${lang}: no page errors`, !errs.length, errs);
    await ctx.close();
  }
  await br.close();
  const bad = res.filter((r) => !r[1]);
  console.log(`\n${res.length - bad.length}/${res.length} passed` + (bad.length ? '; failed: ' + bad.map((r) => r[0]).join(', ') : ''));
  process.exit(bad.length ? 1 : 0);
})().catch((e) => { console.error('ERROR', e); process.exit(1); });
