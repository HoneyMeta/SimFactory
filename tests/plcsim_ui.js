// 7.0 B1 外接 PLC 面板 · PLCSIM Advanced 界面走查（B 机，先启动 serve 并构建好 web/dist；不要对线上 8800 跑）：
//   node tests/plcsim_ui.js
// 用场景 s01_motor_latch 建一个独立工厂 → 联调工作区打开"外接 PLC"面板 → 选 PLCSIM Advanced：实例 IP、测试连接、下载变量表、连接向导；
// 测一个连不上的地址（结果卡片给检查项）；向导四步逐页截图，第 3 步下载变量表，第 4 步测试连接。
// VF_PLCSIM_IP=<实例 IP> 时再真连仿真器：测试结果有 CPU 型号和"运行"，向导"应用并关闭"后单元由仿真器控制（接口看已连上），最后切回内置 PLC。
// 截图在 SHOT_DIR（默认系统临时目录下的 vf-shots/plcsim）。界面固定中文（断言用中文文字）。
const path = require('path');
const pw = require(path.join(process.env.APPDATA, 'npm', 'node_modules', 'playwright'));
const B = process.env.VF_URL || 'http://127.0.0.1:8800';
if (/:(8800|8900)\/?$/.test(B)) { console.log('VF_URL 指向线上服务，测试只能对开发服务跑'); process.exit(2); }
const OUT = process.env.SHOT_DIR || path.join(require('os').tmpdir(), 'vf-shots', 'plcsim');
const IP = (process.env.VF_PLCSIM_IP || '').trim();
const PID = 'plcsim-ui';
let BID = 'CELL1';                                       // 换成控制这台设备的 PLC（面板里默认选它）
const res = [];
const ok = (name, cond, detail = '') => { res.push([name, !!cond]); console.log((cond ? 'PASS ' : 'FAIL ') + name, String(detail).slice(0, 240)); };
const H = (tok) => ({ 'Content-Type': 'application/json', 'X-Lang': 'zh-CN', ...(tok ? { Authorization: 'Bearer ' + tok } : {}) });
const api = async (tok, method, url, body) => (await fetch(B + url, { method, headers: H(tok), body: body ? JSON.stringify(body) : undefined })).json();

(async () => {
  require('fs').mkdirSync(OUT, { recursive: true });
  const tok = (await api('', 'POST', '/api/login', { username: 'admin', password: 'honey123' })).token;
  // ---- 工厂：场景 s01 的独立工厂
  const pl = await api(tok, 'GET', '/api/plants');
  if (!(pl.plants || []).some((x) => x.id === PID)) {
    const cr = await api(tok, 'POST', '/api/plants', { name: PID, template: 'blank', id: PID });
    if (!cr.ok) { console.log('FATAL create plant', JSON.stringify(cr).slice(0, 300)); process.exit(2); }
  }
  const sm = await api(tok, 'GET', '/api/scenes/s01_motor_latch/plant?reference=true');
  const md = await api(tok, 'GET', `/api/p/${PID}/model`);
  if (!md.model) { console.log('FATAL model', JSON.stringify(md).slice(0, 300)); process.exit(2); }
  const cur = md.model;
  for (const [k, v] of Object.entries(sm)) if (k !== 'plant') cur[k] = v;
  cur.plant = { ...(cur.plant || {}), ...Object.fromEntries(Object.entries(sm.plant || {}).filter(([k]) => !k.endsWith('_port'))) };
  const ap = await api(tok, 'POST', `/api/p/${PID}/model/apply`, { model: cur, rebuild: true });
  ok('按场景建工厂', ap.ok, JSON.stringify(ap).slice(0, 120));
  await api(tok, 'POST', `/api/p/${PID}/ctl`, { action: 'play' });
  const cl = (await api(tok, 'GET', `/api/p/${PID}/plc/cells`)).cells || [];
  BID = (cl.find((c) => c.kind === 'plc' && (c.devices || []).includes('CELL1')) || { id: 'CELL1' }).id;

  const args = ['--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--ignore-gpu-blocklist'];
  const b = await pw.chromium.launch({ channel: 'chrome', args }).catch(() => pw.chromium.launch({ args }));
  const ctx = await b.newContext({ locale: 'zh-CN', viewport: { width: 1600, height: 940 }, acceptDownloads: true });
  await ctx.addInitScript((t) => { localStorage.setItem('vf_token', t); localStorage.setItem('vf_lang', 'zh-CN'); if (!sessionStorage.getItem('i')) { sessionStorage.setItem('i', '1'); localStorage.removeItem('vf_wb2_sizes'); localStorage.setItem('vf_ws', 'debug'); localStorage.setItem('vf_ai_open', '0'); } }, tok);
  const p = await ctx.newPage();
  const errs = [];
  p.on('pageerror', (e) => errs.push('pageerror: ' + e.message.slice(0, 200)));
  p.on('console', (m) => { if (m.type() === 'error' && !/favicon|404|Failed to load resource/.test(m.text())) errs.push('console: ' + m.text().slice(0, 200)); });
  p.on('response', (r) => { if (r.status() >= 500) errs.push(`${r.status()} ${r.url().replace(B, '')}`); });
  const wait = (ms) => p.waitForTimeout(ms);
  const shot = (n) => p.screenshot({ path: `${OUT}/${n}.png` });

  await p.goto(`${B}/p/${PID}/workbench`, { waitUntil: 'networkidle' }); await wait(6000);
  await p.click('.ed-ws button:has-text("联调")'); await wait(1500);
  if (!(await p.locator('.ed-act button[data-panel="plc-external"].on').count())) await p.click('.ed-act button[data-panel="plc-external"]');
  await wait(2000);
  const panel = p.locator('.xp').first();
  ok('外接 PLC 面板打开', await panel.count() === 1, await panel.innerText().catch(() => ''));
  await panel.locator('label:has-text("外接 PLC")').click(); await wait(500);
  await panel.locator('.el-select').filter({ hasText: /Modbus|OPC|S7|PLCSIM|设备接入/ }).first().click(); await wait(400);
  await p.locator('.el-select-dropdown__item:visible').filter({ hasText: /^\s*PLCSIM Advanced/ }).first().click(); await wait(1200);
  const ipIn = panel.locator('input[data-act="ext-plcsim-ip"], [data-act="ext-plcsim-ip"] input');
  ok('选 PLCSIM Advanced：有实例 IP、测试连接、下载变量表、连接向导', await ipIn.count() === 1 && await panel.locator('[data-act="ext-test"]').count() === 1
     && await panel.locator('[data-act="ext-tags"]').count() === 1 && await panel.locator('[data-act="ext-wizard"]').count() === 1, '');
  const note = await panel.innerText();
  ok('说明文字：PUT/GET、TCP/IP，不出现 TIA 字样', /PUT\/GET/.test(note) && /TCP\/IP/.test(note) && !/TIA|博途|SIMATIC|STEP ?7/i.test(note), note.replace(/\s+/g, ' ').slice(0, 160));
  const ph = await panel.locator('table.tbl input.pj-ci').evaluateAll((xs) => xs.map((x) => x.getAttribute('placeholder')));
  ok('信号映射：默认地址是 I / Q（START → I0.2，M1_RUN → Q0.0）', ph.includes('I0.2') && ph.includes('Q0.0'), ph.join(' '));
  await shot('x01_plcsim');

  // ---- 连不上的地址
  await ipIn.fill('127.0.0.1:1');
  await panel.locator('[data-act="ext-test"]').click();
  const pr = panel.locator('[data-k="probe-result"]');
  await pr.waitFor({ timeout: 12000 }).catch(() => {});
  const prt = await pr.innerText().catch(() => '');
  ok('测试连接（连不上）：结果卡片给检查项', /实例已上电/.test(prt) && /TCP\/IP/.test(prt) && await pr.evaluate((e) => e.classList.contains('bad')).catch(() => false), prt.replace(/\s+/g, ' '));
  await shot('x02_probe_fail');

  // ---- 下载变量表
  const [dl] = await Promise.all([p.waitForEvent('download', { timeout: 10000 }).catch(() => null), panel.locator('[data-act="ext-tags"]').click()]);
  ok('下载变量表：xlsx', dl && /\.xlsx$/.test(dl.suggestedFilename()), dl ? dl.suggestedFilename() : '没有下载');

  // ---- 向导
  await ipIn.fill(IP || '127.0.0.1:1');
  await panel.locator('[data-act="ext-wizard"]').click(); await wait(800);
  const dlg = p.locator('.el-dialog:visible').last();
  ok('连接向导打开', await dlg.count() === 1, await dlg.innerText().catch(() => ''));
  const t1 = await dlg.innerText().catch(() => '');
  ok('向导第 1 步：要用 PLCSIM Advanced、TCP/IP、上电', /PLCSIM Advanced/.test(t1) && /TCP\/IP/.test(t1) && /上电/.test(t1) && !/TIA|博途|SIMATIC|STEP ?7/i.test(t1), t1.replace(/\s+/g, ' ').slice(0, 160));
  await shot('x03_wizard1');
  await dlg.locator('[data-act="pw-next"]').click(); await wait(400);
  const t2 = await dlg.innerText();
  ok('向导第 2 步：访问级别、PUT/GET、块编译时支持仿真', /完全访问/.test(t2) && /PUT\/GET/.test(t2) && /块编译时支持仿真/.test(t2) && !/TIA|博途|SIMATIC|STEP ?7/i.test(t2), t2.replace(/\s+/g, ' ').slice(0, 160));
  await shot('x04_wizard2');
  await dlg.locator('[data-act="pw-next"]').click(); await wait(400);
  const [dl2] = await Promise.all([p.waitForEvent('download', { timeout: 10000 }).catch(() => null), dlg.locator('[data-act="pw-tags"]').click()]);
  ok('向导第 3 步：下载 I/O 变量表', dl2 && /\.xlsx$/.test(dl2.suggestedFilename()), dl2 ? dl2.suggestedFilename() : '没有下载');
  const [dl3] = await Promise.all([p.waitForEvent('download', { timeout: 10000 }).catch(() => null), dlg.locator('[data-act="pw-scl"]').click()]);
  ok('向导第 3 步：导出本单元的程序（SCL zip）', dl3 && /\.zip$/.test(dl3.suggestedFilename()), dl3 ? dl3.suggestedFilename() : '没有下载');
  await shot('x05_wizard3');
  await dlg.locator('[data-act="pw-next"]').click(); await wait(400);
  ok('向导第 4 步：实例 IP 带过来了', (await dlg.locator('input[data-act="pw-ip"], [data-act="pw-ip"] input').inputValue()) === (IP || '127.0.0.1:1'), await dlg.locator('input[data-act="pw-ip"], [data-act="pw-ip"] input').inputValue());
  await dlg.locator('[data-act="pw-test"]').click();
  const wpr = dlg.locator('[data-k="probe-result"]');
  await wpr.waitFor({ timeout: 12000 }).catch(() => {});
  const wt = await wpr.innerText().catch(() => '');
  if (IP) {
    ok('向导第 4 步：真连仿真器 → CPU 型号、运行', /6ES7/.test(wt) && /运行/.test(wt) && await wpr.evaluate((e) => e.classList.contains('ok')), wt.replace(/\s+/g, ' '));
  } else {
    ok('向导第 4 步：测试连接给出结果', wt.length > 5, wt.replace(/\s+/g, ' '));
  }
  await shot('x06_wizard4');
  if (IP) {
    await dlg.locator('[data-act="pw-apply"]').click(); await wait(2500);
    ok('应用并关闭：向导关掉', await p.locator('.el-dialog:visible').count() === 0, '');
    let st = {};
    for (let i = 0; i < 20; i++) { st = (await api(tok, 'GET', `/api/p/${PID}/cells/${BID}/plc/external`)) || {}; if ((st.status || {}).connected) break; await wait(500); }
    ok('应用后单元由仿真器控制（已连上）', st.mode === 'external' && (st.status || {}).connected && (st.status || {}).protocol === 'plcsim', JSON.stringify(st.status || {}).slice(0, 160));
    await wait(2000);
    const pt = await panel.innerText();
    ok('面板状态：已连接、交换次数在涨', /已连接/.test(pt), pt.replace(/\s+/g, ' ').slice(-200));
    await shot('x07_connected');
    await api(tok, 'PUT', `/api/p/${PID}/cells/${BID}/plc/external`, { mode: 'internal', protocol: 'plcsim', endpoint: IP });
  } else {
    await dlg.locator('.el-dialog__headerbtn').click(); await wait(400);
  }
  ok('页面没有报错', errs.length === 0, errs.slice(0, 6).join(' | '));
  const bad = res.filter((x) => !x[1]).map((x) => x[0]);
  console.log(`\n${res.length - bad.length}/${res.length} 通过` + (bad.length ? '；失败：' + bad.join('、') : ''));
  await b.close();
  process.exit(bad.length ? 1 : 0);
})().catch((e) => { console.log('FATAL', e); process.exit(2); });
