// 7.0 T1 班级看板走查：老师控制台 → 班级看板（每人一张卡片：任务、哪一步、用时；卡住的标红并写原因）→ 只看卡住的
// → 点卡片回到这个学员的任务视图。截图（中文 + 英文各一张）。
// 需要：服务器 VF_URL（serve，不要用正在用的 8800）。  node tests/board_ui.js
const path = require('path');
const fs = require('fs');
const pw = require(path.join(process.env.APPDATA, 'npm', 'node_modules', 'playwright'));
const SV = process.env.VF_URL || 'http://127.0.0.1:8800';
const OUT = process.env.SHOT_DIR || path.join(__dirname, '..', 'data', 'ui_board');
const STAMP = new Date().toISOString().slice(5, 19).replace(/[-:T]/g, '');
const N = 12;
const res = [];
const ok = (name, cond, detail = '') => { res.push([name, !!cond]); console.log((cond ? 'PASS ' : 'FAIL ') + name, String(detail).slice(0, 260)); };
const api = async (tok, method, url, body) => {
  const r = await fetch(SV + url, { method, headers: { 'Content-Type': 'application/json', 'X-Lang': 'zh-CN', ...(tok ? { Authorization: 'Bearer ' + tok } : {}) },
    body: body ? JSON.stringify(body) : undefined });
  const t = await r.text();
  try { return Object.assign(JSON.parse(t), r.ok ? {} : { _status: r.status }); } catch { return { _status: r.status, _text: t }; }
};
const login = async (u, p) => (await api('', 'POST', '/api/login', { username: u, password: p })).token;

(async () => {
  fs.mkdirSync(OUT, { recursive: true });
  const admin = await login('admin', 'honey123');
  const users = (await api(admin, 'GET', '/api/admin/users')).users.map((u) => u.username);
  if (!users.includes('bu_teacher')) await api(admin, 'POST', '/api/admin/users', { username: 'bu_teacher', name: '周老师', role: 'teacher', password: 'teach123' });
  const T = await login('bu_teacher', 'teach123');
  const cls = await api(T, 'POST', '/api/teach/classes', { name: `看板走查班 ${STAMP}` });
  const studs = Array.from({ length: N }, (_, i) => `bu${STAMP.slice(-5)}${String(i + 1).padStart(2, '0')}`);
  const names = ['王小明', '李华', '张伟', '刘洋', '陈静', '杨帆', '赵磊', '黄丽', '周杰', '吴敏', '徐强', '孙悦'];
  await api(T, 'POST', `/api/teach/classes/${cls.id}/roster`, { csv: studs.map((s, i) => `${s},${names[i]}`).join('\n'), default_password: 'stu123' });
  const sc = await api(T, 'GET', '/api/teach/scenes/s01_motor_latch');
  const ac = await api(T, 'POST', '/api/teach/assignments', { class_id: cls.id, scene: 's01_motor_latch', title: '电机启保停', faults: sc.faults, start_faults: [], hints: true });
  const aw = await api(T, 'POST', '/api/teach/workorders/publish', { class_id: cls.id, wo: 'wo_label_01', mode: 'practice' });
  const S = {};
  for (const s of studs.slice(0, 6)) S[s] = await login(s, 'stu123');
  const touch = async (tok, aid) => { const l = await api(tok, 'GET', `/api/teach/assignments/${aid}/live`); await api(tok, 'GET', `/api/p/${l.pid}/station/CELL1`); };
  for (const s of studs.slice(0, 3)) { await api(S[s], 'POST', `/api/teach/assignments/${ac.id}/sandbox`); await touch(S[s], ac.id); }
  await api(T, 'POST', `/api/teach/assignments/${ac.id}/students/${studs[2]}/faults`, { comp: sc.faults[0].comp, kind: sc.faults[0].kind });
  const s3 = studs[3], s4 = studs[4], s5 = studs[5];
  for (const s of [s3, s4, s5]) { await api(S[s], 'POST', `/api/teach/assignments/${aw.id}/wo/accept`); await touch(S[s], aw.id); }
  for (let i = 0; i < 2; i++) await api(S[s3], 'POST', `/api/teach/assignments/${aw.id}/wo/diagnose`, { target: 'E1', cause: 'mech_jam' });
  await api(S[s4], 'POST', `/api/teach/assignments/${aw.id}/wo/fix`, { target: 'S_FILL', action: 'replace' });

  const br = await pw.chromium.launch({ channel: 'chrome' }).catch(() => pw.chromium.launch());
  const errs = [];
  const page = async (lang) => {
    const ctx = await br.newContext({ locale: lang, viewport: { width: 1600, height: 960 } });
    await ctx.addInitScript(([t, l]) => {
      localStorage.setItem('vf_token', t); localStorage.setItem('vf_lang', l);
      localStorage.setItem('vf_teach_tour', '1'); localStorage.setItem('vf_guide_off', '1'); sessionStorage.setItem('vf_pw_later', '1'); localStorage.setItem('vf_welcome_off', '1');
    }, [T, lang]);
    const p = await ctx.newPage();
    p.on('pageerror', (e) => errs.push(`pageerror ${e.message.slice(0, 200)}`));
    p.on('console', (m) => { if (m.type() === 'error' && !/favicon|40[0-9]|Failed to load resource/.test(m.text())) errs.push('console ' + m.text().slice(0, 200)); });
    return p;
  };
  const p = await page('zh-CN');
  await p.goto(`${SV}/teach`, { waitUntil: 'networkidle' }); await p.waitForTimeout(1200);
  // pick a task of this class first, so the board opens on it
  await p.locator('[data-tour="tc-pick"]').click(); await p.waitForTimeout(400);
  await p.locator('.el-select-dropdown__item:visible', { hasText: '电机启保停' }).first().click(); await p.waitForTimeout(1200);
  await p.locator('[data-k="tc-board"]').click(); await p.waitForTimeout(3500);
  const cards = p.locator('.tb-card');
  ok(`看板：${N} 张卡片（每人一张）`, await cards.count() === N, await cards.count());
  const stuck = p.locator('.tb-card[data-stuck="1"]');
  const nStuck = await stuck.count();
  ok('卡住的人标红：工单判错两次、没断电就动手（至少 2 人），排在最前面', nStuck >= 2 && (await cards.first().getAttribute('data-stuck')) === '1', nStuck);
  const t3 = await p.locator(`.tb-card[data-user="${s3}"]`).innerText();
  ok('判错两次的卡片：工单、"判断"这一步、原因"多次不对"', /工单/.test(t3) && /判断/.test(t3) && /多次不对/.test(t3), t3.replace(/\n/g, ' | '));
  const t4 = await p.locator(`.tb-card[data-user="${s4}"]`).innerText();
  ok('没断电就动手的卡片：原因"★ 否决项"', /★ 否决项/.test(t4), t4.replace(/\n/g, ' | '));
  const t2 = await p.locator(`.tb-card[data-user="${studs[2]}"]`).innerText();
  ok('下发了故障的卡片：故障中、故障 1 个', /故障/.test(t2), t2.replace(/\n/g, ' | '));
  const cnt = await p.locator('[data-k="cb-counts"]').innerText();
  ok('顶上的计数：在线 6、卡住 ≥ 2', /在线 6/.test(cnt) && /卡住 [2-9]/.test(cnt), cnt.replace(/\n/g, ' '));
  await p.screenshot({ path: `${OUT}/board.png` });
  await p.locator('[data-k="cb-filter"] label', { hasText: '卡住' }).click(); await p.waitForTimeout(600);
  ok('只看卡住的：卡片数 = 卡住人数', await cards.count() === nStuck, await cards.count());
  await p.screenshot({ path: `${OUT}/board_stuck.png` });
  await p.locator(`.tb-card[data-user="${s3}"]`).click(); await p.waitForTimeout(2500);
  ok('点卡片：回到这个学员的工单任务（任务视图、全班工单进度表）', await p.locator('[data-k="class-board"]').count() === 0 && await p.locator('[data-k="wo-runs"]').count() === 1);
  await p.screenshot({ path: `${OUT}/board_open.png` });
  const e = await page('en');
  await e.goto(`${SV}/teach`, { waitUntil: 'networkidle' }); await e.waitForTimeout(1200);
  await e.locator('[data-k="tc-board"]').click(); await e.waitForTimeout(3500);
  const te = await e.locator('[data-k="class-board"]').innerText();
  ok('英文界面：Class board、Stuck，看板自己的字都是英文（学员名字、任务名是数据，不算）', /Class board/.test(te) && /Stuck/.test(te) && !/(卡住|多次不对|否决项|在线|还没开始|这一步)/.test(te), te.slice(0, 200));
  await e.screenshot({ path: `${OUT}/board_en.png` });
  ok('页面没有报错', !errs.length, errs.slice(0, 3));
  await br.close();
  const n = res.filter((r) => r[1]).length;
  console.log(`\n${n}/${res.length} 通过`);
  process.exit(n === res.length ? 0 : 1);
})().catch((e) => { console.error(e); process.exit(1); });
