// 设备接入界面验收（6.0 WP16）。由 tests/devio_ui.py 启动（它起设备替身、建工厂 devio-ui，传 VF_URL / PID / BENCH_PORT / BENCH_CTRL）。
// 接线检查、教学实训台看板是实训版的功能：服务的 GET /api/ext 有 classroom 时测它们，没有时测入口不出现。
// Pinned to zh-CN (browser locale + localStorage vf_lang): the assertions use the Chinese UI texts.
const path = require('path');
const pw = require(path.join(process.env.APPDATA, 'npm', 'node_modules', 'playwright'));
const API = process.env.VF_URL, PID = process.env.PID || 'devio-ui', BPORT = process.env.BENCH_PORT, BCTRL = process.env.BENCH_CTRL;
const OUT = process.env.SHOT_DIR || path.join(require('os').tmpdir(), 'vf-shots', 'devio');
const res = [];
const ok = (name, cond, detail = '') => { res.push([name, !!cond]); console.log((cond ? 'PASS ' : 'FAIL ') + name, cond ? '' : String(detail).slice(0, 400)); };
const api = async (tok, method, url, body) => (await fetch(API + url, { method, headers: { 'Content-Type': 'application/json', 'X-Lang': 'zh-CN', Authorization: 'Bearer ' + tok }, body: body ? JSON.stringify(body) : undefined })).json();
const bench = async (p, body) => (await fetch(`http://127.0.0.1:${BCTRL}${p}`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body || {}) })).json();
async function until(fn, ms = 8000, step = 250) { const t0 = Date.now(); while (Date.now() - t0 < ms) { try { if (await fn()) return true; } catch { /* */ } await new Promise((r) => setTimeout(r, step)); } try { return !!(await fn()); } catch { return false; } }

(async () => {
  require('fs').mkdirSync(OUT, { recursive: true });
  const args = ['--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--ignore-gpu-blocklist'];
  const b = await pw.chromium.launch({ channel: 'chrome', args }).catch(() => pw.chromium.launch({ args }));
  const tok = (await (await fetch(API + '/api/login', { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Lang': 'zh-CN' }, body: JSON.stringify({ username: 'admin', password: 'honey123' }) })).json()).token;
  const ctx = await b.newContext({ locale: 'zh-CN', viewport: { width: 1600, height: 940 }, acceptDownloads: true });
  await ctx.addInitScript((t) => { localStorage.setItem('vf_token', t); localStorage.setItem('vf_lang', 'zh-CN'); }, tok);
  const p = await ctx.newPage();
  const errs = [];
  p.on('pageerror', (e) => errs.push('pageerror: ' + e.message.slice(0, 300)));
  p.on('console', (m) => { if (m.type() === 'error' && !/favicon|404|409|Failed to load resource/.test(m.text())) errs.push('console: ' + m.text().slice(0, 300)); });
  const shot = (n) => p.screenshot({ path: `${OUT}/${n}.png` });
  const wait = (ms) => p.waitForTimeout(ms);
  const pick = async (sel, text) => { await sel.click(); await wait(250); await p.locator('.el-select-dropdown__item:visible', { hasText: text }).first().click(); await wait(200); };
  const PRO = ((await api(tok, 'GET', '/api/ext')).features || []).includes('classroom');
  console.log(PRO ? '(Training Edition active: wiring check and benches are tested)' : '(open-source edition: wiring check and benches must not show)');
  try {
    // ---------------- 1. 设备接入页：新建连接
    const st0 = await api(tok, 'GET', `/api/p/${PID}/devio/status`);
    ok('开始时设备块是替身（连接还不存在）', (st0.blocks || []).some((x) => x.id === 'CELL1' && x.mode !== 'real'), JSON.stringify(st0.blocks));
    await p.goto(API + '/devices', { waitUntil: 'domcontentloaded' });
    await wait(1800);
    ok('"设备接入"页打开', await p.locator('h2', { hasText: '设备接入' }).count() === 1, await p.title());
    ok('左侧菜单有"设备接入"', await p.locator('.el-menu-item', { hasText: '设备接入' }).count() >= 1);
    await p.click('[data-k=conn-new]');
    await wait(800);
    const dlg = p.locator('.conn-dlg');
    ok('新建连接对话框', await dlg.isVisible());
    await dlg.locator('input[data-k=conn-id], [data-k=conn-id] input').first().fill('ui-s7');
    await pick(dlg.locator('[data-k=conn-template]'), 'sort-s7');
    await wait(400);
    ok('选模板后驱动自动是 s7', /s7/.test(await dlg.locator('[data-k=conn-driver]').innerText()), await dlg.locator('[data-k=conn-driver]').innerText());
    ok('驱动参数表单按 schema 生成（有 host / port）', await dlg.locator('.sf-row[data-k=host] input').count() === 1 && await dlg.locator('.sf-row[data-k=port] input').count() === 1);
    await dlg.locator('.sf-row[data-k=host] input').fill('127.0.0.1');
    await dlg.locator('.sf-row[data-k=port] input').fill(String(BPORT));
    await dlg.locator('.sf-row[data-k=port] input').press('Tab');
    await dlg.locator('.cd-l .el-radio', { hasText: '读写' }).click();
    ok('点表来自模板（12 个点）', /12 个点/.test(await dlg.locator('.pt-bar').innerText()), await dlg.locator('.pt-bar').innerText());
    await dlg.locator('[data-k=conn-test]').click();
    ok('试连成功', await until(async () => /连上了/.test(await dlg.locator('[data-k=conn-test-result]').innerText()), 10000),
      await dlg.locator('[data-k=conn-test-result]').innerText().catch(() => ''));
    ok('试连后点表里有读到的值', await dlg.locator('.pt .mono.q-good').count() >= 5, await dlg.locator('.pt .mono.q-good').count());
    await shot('d01_conn_dialog');
    await dlg.locator('[data-k=conn-save]').click();
    await wait(1500);
    const row = p.locator('[data-k=conn-table] .el-table__row', { hasText: 'ui-s7' });
    ok('连接表里有 ui-s7 并且在线', await until(async () => /在线/.test(await row.first().innerText()), 12000), await row.first().innerText().catch(() => ''));
    ok('被工厂 devio-ui 占用', await until(async () => (await row.first().innerText()).includes(PID), 12000), await row.first().innerText().catch(() => ''));
    await row.first().locator('.el-table__expand-icon').click();
    await wait(3500);
    ok('展开行显示点值', await p.locator('.vals .val').count() >= 10, await p.locator('.vals .val').count());
    await shot('d02_conn_table');

    // ---------------- 2. 工作台：角标、实时锁、停写按钮、实体页签
    await p.goto(`${API}/p/${PID}/workbench`, { waitUntil: 'domcontentloaded' });
    await wait(3000);
    await p.locator('[data-tour=wb-view-graph]').click();
    await wait(1500);
    const badge = p.locator('[data-k=dev-badge]');
    ok('流程图上设备块角标 = 实体', await until(async () => (await badge.first().innerText()) === '实体', 15000), await badge.first().innerText().catch(() => 'none'));
    ok('顶栏：实时锁提示', await until(async () => await p.locator('[data-k=wb-lock]').isVisible(), 8000));
    ok('顶栏：设备 1/1 在线', /1\/1/.test(await p.locator('[data-k=wb-dev]').innerText().catch(() => '')), await p.locator('[data-k=wb-dev]').innerText().catch(() => ''));
    ok('顶栏：停写按钮', await p.locator('[data-k=wb-stop-writes]').isVisible());
    ok('实时锁时速度选择置灰', await p.locator('.ed-speed .is-disabled, .ed-speed.is-disabled').count() >= 1);
    await shot('d03_workbench_badge');
    await p.locator('.vue-flow__node[data-id="CELL1"]').click();
    await wait(600);
    const live = p.locator('button[data-panel="live"]');
    if (await live.count()) { await live.first().click(); await wait(1200); }
    ok('实时面板的"实体"页签：模式 = 实体', await until(async () => (await p.locator('[data-k=dev-mode]').first().innerText()) === '实体', 8000),
      await p.locator('[data-k=dev-mode]').first().innerText().catch(() => 'none'));
    ok('实体页签列出点（含 ESTOP）', /ESTOP/.test(await p.locator('.dp .pts').innerText().catch(() => '')));
    await shot('d04_device_tab');

    // ---------------- 3. 本厂设备接入页：许可、一键停写、审计
    await p.goto(`${API}/p/${PID}/devices`, { waitUntil: 'domcontentloaded' });
    await wait(2500);
    ok('本厂设备接入页：设备块 CELL1 实体模式', /CELL1[\s\S]*实体/.test(await p.locator('.el-tab-pane').first().innerText()));
    await p.click('[data-k=permit-open]');
    await wait(600);
    ok('写许可对话框默认选了 ui-s7', /ui-s7/.test(await p.locator('[data-k=permit-conn]').innerText()));
    await p.locator('.el-dialog .el-radio-button', { hasText: '10 分钟' }).click();
    await p.click('[data-k=permit-grant]');
    await wait(2500);
    const used = () => p.locator('.card', { hasText: '在用的连接' }).locator('.el-table__row', { hasText: 'ui-s7' }).first();
    ok('发许可后连接行显示剩余时间', await until(async () => /剩余/.test(await used().innerText()), 6000), await used().innerText().catch(() => ''));
    await shot('d05_permit');
    await p.click('[data-k=stop-all]');
    await wait(2500);
    const st1 = await api(tok, 'GET', `/api/p/${PID}/devio/status`);
    ok('一键停写：许可没了、连接记为已停写', !st1.gate.permits['ui-s7'] && st1.gate.stopped['ui-s7'], JSON.stringify(st1.gate));
    ok('一键停写后界面显示已停写', await until(async () => /已停写/.test(await used().innerText()), 6000), await used().innerText().catch(() => ''));
    await p.locator('.el-tabs__item', { hasText: '写入审计' }).click();
    await wait(2500);
    const aud = await p.locator('.el-tab-pane:visible').innerText();
    ok('审计里有"发许可"和"一键停写"', /发许可/.test(aud) && /一键停写/.test(aud), aud.slice(0, 300));
    await shot('d06_audit');

    // ---------------- 4. 报文
    await p.locator('.el-tabs__item', { hasText: '诊断' }).click();
    await wait(800);
    await pick(p.locator('[data-k=trace-conn]'), 'ui-s7');
    await p.click('[data-k=trace-toggle]');
    ok('开始记录后有 S7 报文', await until(async () => (await p.locator('.tv-t .el-table__row').count()) >= 5, 10000), await p.locator('.tv-t .el-table__row').count());
    await shot('d07_trace');
    await p.click('[data-k=trace-toggle]');

    // ---------------- 5. 接线检查（V1_DETECT 对、S1 接错成 P1_FRONT）——实训版
    await p.locator('.el-tabs__item', { hasText: '概况' }).click();
    await wait(600);
    if (!PRO) {
      ok('开源版：本厂设备页没有"接线检查"', await p.locator('.el-table__row', { hasText: 'CELL1' }).first().locator('button', { hasText: '接线检查' }).count() === 0);
    } else {
    await p.locator('.el-table__row', { hasText: 'CELL1' }).first().locator('button', { hasText: '接线检查' }).click();
    await wait(800);
    await p.locator('.el-dialog__wrapper, .el-overlay').locator('.el-checkbox', { hasText: '也点动输出' }).click().catch(() => {});
    await p.click('[data-k=wiring-start]');
    const prompt = p.locator('[data-k=wiring-prompt]');
    ok('接线检查：提示让 V1_DETECT 动作', await until(async () => /V1_DETECT[\s\S]*动作一次/.test(await prompt.innerText()), 8000), await prompt.innerText().catch(() => ''));
    await bench('/sensor', { name: 'V1_DETECT', value: true });
    await wait(700);
    await bench('/sensor', { name: 'V1_DETECT', value: false });
    ok('接线检查：V1_DETECT ✓，下一个是 S1', await until(async () => /S1[\s\S]*动作一次/.test(await prompt.innerText()), 8000), await prompt.innerText().catch(() => ''));
    await bench('/sensor', { name: 'P1_FRONT', value: true });
    await wait(700);
    await bench('/sensor', { name: 'P1_FRONT', value: false });
    const s1row = () => p.locator('.el-dialog .el-table__row', { hasText: 'S1' }).first();
    ok('接线检查：S1 判错，说实际变的是 P1_FRONT', await until(async () => /✗[\s\S]*P1_FRONT/.test(await s1row().innerText()), 8000), await s1row().innerText().catch(() => ''));
    ok('接线检查：汇总里列出要查的 S1', /要查：S1/.test(await p.locator('[data-k=wiring-summary]').innerText()));
    await shot('d08_wiring');
    await p.locator('.el-dialog button', { hasText: '停止检查' }).click();
    await wait(500);
    }

    // ---------------- 6. 其它页面打开不报错（教学、PLC）
    await p.goto(`${API}/teach`, { waitUntil: 'domcontentloaded' });
    await wait(2500);
    await shot('d09_teach');
    if (PRO) {
      await p.goto(`${API}/teach?tab=benches`, { waitUntil: 'domcontentloaded' });
      ok('教学：实训台看板打开', await until(async () => p.locator('[data-k=bench-board]').isVisible(), 8000));
      ok('教学：看板有汇总行', /\d/.test(await p.locator('[data-k=bench-summary]').innerText().catch(() => '')));
      await shot('d10_benches');
    } else {
      ok('开源版：教学页没有"实训台"页签', await p.locator('[data-k=teach-benches]').count() === 0 && await p.locator('.el-tabs__item#tab-benches').count() === 0);
    }
    ok('页面没有脚本错误', errs.length === 0, errs.join('\n'));
  } catch (e) {
    ok('没有异常', false, e.stack || e);
    await shot('zz_error').catch(() => {});
  } finally {
    await b.close();
  }
  const n = res.filter((r) => r[1]).length;
  console.log(`\n${n}/${res.length} passed  (shots: ${OUT})`);
  process.exit(n === res.length ? 0 : 1);
})();
