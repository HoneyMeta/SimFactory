// 7.0 T5 远程设故障、T6 课堂控制走查（老师页 + 学员页两个浏览器）：
//   老师控制台 → 点学员 → "注入故障"页的编号故障开关：点 3 号 → 亮红、学员沙箱里有这个故障；
//   "下发故障" → 每人随机一个 → 列出谁拿到哪个；
//   "全班暂停" → 学员页 3 秒内整屏"老师暂停了全班"，"继续"后消失；
//   "广播我的沙箱" → 学员页 3 秒内自动切到老师沙箱（只读，顶上有提示条），停止广播后回到自己的沙箱。
// 截图中文 + 英文。需要：服务器 VF_URL（serve，不要用正在用的 8800）。  node tests/ctl_ui.js
const path = require('path');
const fs = require('fs');
const pw = require(path.join(process.env.APPDATA, 'npm', 'node_modules', 'playwright'));
const SV = process.env.VF_URL || 'http://127.0.0.1:8800';
const OUT = process.env.SHOT_DIR || path.join(__dirname, '..', 'data', 'ui_ctl');
const STAMP = new Date().toISOString().slice(5, 19).replace(/[-:T]/g, '');
const N = 6;
const res = [];
const ok = (name, cond, detail = '') => { res.push([name, !!cond]); console.log((cond ? 'PASS ' : 'FAIL ') + name, String(detail).slice(0, 260)); };
const api = async (tok, method, url, body) => {
  const r = await fetch(SV + url, { method, headers: { 'Content-Type': 'application/json', 'X-Lang': 'zh-CN', ...(tok ? { Authorization: 'Bearer ' + tok } : {}) },
    body: body ? JSON.stringify(body) : undefined });
  const t = await r.text();
  try { return Object.assign(JSON.parse(t), r.ok ? {} : { _status: r.status }); } catch { return { _status: r.status, _text: t }; }
};
const login = async (u, p) => (await api('', 'POST', '/api/login', { username: u, password: p })).token;
/** Wait until fn() is truthy (checks every 100 ms); returns the seconds it took, or null on timeout. */
const until = async (fn, s = 8) => { const t0 = Date.now(); while (Date.now() - t0 < s * 1000) { if (await fn().catch(() => false)) return (Date.now() - t0) / 1000; await new Promise((r) => setTimeout(r, 100)); } return null; };

(async () => {
  fs.mkdirSync(OUT, { recursive: true });
  const admin = await login('admin', 'honey123');
  const users = (await api(admin, 'GET', '/api/admin/users')).users.map((u) => u.username);
  if (!users.includes('cu_teacher')) await api(admin, 'POST', '/api/admin/users', { username: 'cu_teacher', name: '周老师', role: 'teacher', password: 'teach123' });
  const T = await login('cu_teacher', 'teach123');
  const cls = await api(T, 'POST', '/api/teach/classes', { name: `课堂控制走查班 ${STAMP}` });
  const studs = Array.from({ length: N }, (_, i) => `cu${STAMP.slice(-5)}${String(i + 1).padStart(2, '0')}`);
  const names = ['王小明', '李华', '张伟', '刘洋', '陈静', '杨帆'];
  await api(T, 'POST', `/api/teach/classes/${cls.id}/roster`, { csv: studs.map((s, i) => `${s},${names[i]}`).join('\n'), default_password: 'stu123' });
  const ak = await api(T, 'POST', '/api/teach/assignments', { class_id: cls.id, scene: 'circuit_fwd_rev', title: '正反转控制排故', faults: [], start_faults: [], hints: true });
  const S = {}, P = {};
  for (const s of studs.slice(0, 3)) { S[s] = await login(s, 'stu123'); const r = await api(S[s], 'POST', `/api/teach/assignments/${ak.id}/sandbox`); P[s] = r.pid; }
  const s1 = studs[0];
  const ckt = async (s) => ((await api(T, 'GET', `/api/p/${P[s]}/cells/CELL1/circuit/faults?comp=EC1`)).active || []).map((f) => f.point).filter((x) => x != null).sort();

  const br = await pw.chromium.launch({ channel: 'chrome' }).catch(() => pw.chromium.launch());
  const errs = [];
  const page = async (tok, lang, size = [1600, 960]) => {
    const ctx = await br.newContext({ locale: lang, viewport: { width: size[0], height: size[1] } });
    await ctx.addInitScript(([t, l]) => {
      localStorage.setItem('vf_token', t); localStorage.setItem('vf_lang', l);
      localStorage.setItem('vf_teach_tour', '1'); localStorage.setItem('vf_guide_off', '1'); sessionStorage.setItem('vf_pw_later', '1'); localStorage.setItem('vf_welcome_off', '1');
    }, [tok, lang]);
    const p = await ctx.newPage();
    p.on('pageerror', (e) => errs.push(`pageerror ${e.message.slice(0, 200)}`));
    p.on('console', (m) => { if (m.type() === 'error' && !/favicon|40[0-9]|Failed to load resource/.test(m.text())) errs.push('console ' + m.text().slice(0, 200)); });
    return p;
  };

  // ---------- teacher: numbered fault switches for one student ----------
  const p = await page(T, 'zh-CN');
  await p.goto(`${SV}/teach`, { waitUntil: 'networkidle' }); await p.waitForTimeout(1200);
  await p.locator('[data-tour="tc-pick"]').click(); await p.waitForTimeout(400);
  await p.locator('.el-select-dropdown__item:visible', { hasText: '正反转控制排故' }).first().click(); await p.waitForTimeout(1500);
  const bar = p.locator('[data-k="class-ctl"]');
  const bt = await bar.innerText().catch(() => '');
  ok('任务视图有课堂控制条：全班暂停、广播我的沙箱、重置全班沙箱、下发故障', /全班暂停/.test(bt) && /广播我的沙箱/.test(bt) && /重置全班沙箱/.test(bt) && /下发故障/.test(bt), bt.replace(/\n/g, ' | '));
  await p.locator(`.stu[data-user="${s1}"]`).click(); await p.waitForTimeout(800);
  await p.locator('.el-tabs__item', { hasText: '注入故障' }).click(); await p.waitForTimeout(1500);
  const sw = p.locator('[data-k="fd-switches"] .tfd-k');
  ok('这个学员的"注入故障"页：编号故障开关 1–6', await sw.count() === 6, await sw.count());
  await p.locator('[data-k="fd-switches"] .tfd-k[data-no="3"]').click();
  const tOn = await until(async () => (await p.locator('[data-k="fd-switches"] .tfd-k[data-no="3"]').getAttribute('class')).includes('on'));
  const c1 = await ckt(s1);
  ok('点 3 号：开关亮红，学员沙箱的电路里真有 3 号故障', tOn !== null && JSON.stringify(c1) === '[3]', `${tOn}s ${JSON.stringify(c1)}`);
  await p.screenshot({ path: `${OUT}/fault_switches.png` });

  // ---------- teacher: one random fault each ----------
  await p.locator('[data-k="cc-faults"]').click(); await p.waitForTimeout(1200);
  await p.locator('.el-dialog [data-k="fd-vary"]').click(); await p.waitForTimeout(400);
  await p.locator('.el-message-box__btns .el-button--primary').click();
  const dlg = p.locator('.el-dialog:visible');
  await until(async () => (await dlg.locator('[data-k="fd-plan"] > div').count()) === N);
  const plan = await dlg.locator('[data-k="fd-plan"]').innerText().catch(() => '');
  const res1 = await dlg.locator('[data-k="fd-result"]').innerText().catch(() => '');
  ok(`每人随机一个：列出 ${N} 人各拿到哪个故障开关，结果写着生效 / 排队人数`, (plan.match(/故障开关/g) || []).length === N && /已生效 \d+ 人/.test(res1) && /进入时生效/.test(res1), res1.replace(/\n/g, ' | '));
  const kinds = [];
  for (const s of studs.slice(0, 3)) kinds.push(...(await ckt(s)));
  ok('开着沙箱的 3 人电路里各有一个故障', kinds.length >= 3, JSON.stringify(kinds));
  await p.screenshot({ path: `${OUT}/fault_vary.png` });
  await p.keyboard.press('Escape'); await p.waitForTimeout(600);
  await api(T, 'POST', `/api/teach/assignments/${ak.id}/faults/clear`, {});

  // ---------- student page in the sandbox ----------
  const q = await page(S[s1], 'zh-CN', [1400, 860]);
  await q.goto(`${SV}/p/${encodeURIComponent(P[s1])}/workbench`, { waitUntil: 'domcontentloaded' }); await q.waitForTimeout(5000);  // the workbench keeps polling: no networkidle
  // pause
  await p.locator('[data-k="cc-pause"]').click();
  const tP = await until(async () => (await q.locator('[data-k="class-paused"]').count()) === 1);
  const cov = await q.locator('[data-k="class-paused"]').innerText().catch(() => '');
  ok('全班暂停：学员页 3 秒内整屏"老师暂停了全班"', tP !== null && tP < 3 && /老师暂停了全班/.test(cov), `${tP}s ${cov.replace(/\n/g, ' | ')}`);
  ok('老师这边显示"全班已暂停"，按钮变成"继续"', await p.locator('[data-k="cc-resume"]').count() === 1 && /全班已暂停/.test(await bar.innerText()));
  await q.screenshot({ path: `${OUT}/student_paused.png` });
  await p.screenshot({ path: `${OUT}/teacher_paused.png` });
  await p.locator('[data-k="cc-resume"]').click();
  const tR = await until(async () => (await q.locator('[data-k="class-paused"]').count()) === 0);
  ok('继续：学员页 3 秒内恢复', tR !== null && tR < 3, `${tR}s`);

  // broadcast
  await p.locator('[data-k="cc-broadcast"]').click();
  const tB = await until(async () => /\/p\/sb-cu_teacher-/.test(q.url()) && (await q.locator('[data-k="bc-bar"]').count()) === 1);
  const qb = await q.locator('[data-k="bc-bar"]').innerText().catch(() => '');
  ok('广播：学员页 3 秒内自动切到老师的沙箱，顶上写着"正在演示……（只读）"', tB !== null && tB < 3 && /正在演示/.test(qb) && /只读/.test(qb), `${tB}s ${q.url()} ${qb}`);
  await q.waitForTimeout(1500);
  const sbn = await q.locator('.ed-sbname').innerText().catch(() => '');
  ok('学员页标题写着"周老师 的演示（只读）"', /周老师 的演示（只读）/.test(sbn), sbn);
  await q.screenshot({ path: `${OUT}/student_watch.png` });
  const tT = await until(async () => /\/p\/sb-cu_teacher-/.test(p.url()));
  ok('老师这边：打开了自己的沙箱，提示条写着"你正在向全班广播"、有"停止广播"', tT !== null && /你正在向全班广播/.test(await p.locator('[data-k="bc-bar"]').innerText().catch(() => '')), p.url());
  await p.waitForTimeout(800);
  await p.screenshot({ path: `${OUT}/teacher_broadcast.png` });
  await p.locator('[data-k="bc-stop"]').click();
  const tS = await until(async () => q.url().includes(encodeURIComponent(P[s1])) || q.url().includes(P[s1]));
  ok('停止广播：学员页 3 秒内回到自己的沙箱，提示条消失', tS !== null && tS < 3 && await q.locator('[data-k="bc-bar"]').count() === 0, `${tS}s ${q.url()}`);

  // ---------- English ----------
  const e = await page(T, 'en');
  await e.goto(`${SV}/teach`, { waitUntil: 'networkidle' }); await e.waitForTimeout(1200);
  await e.locator('[data-tour="tc-pick"]').click(); await e.waitForTimeout(400);
  await e.locator('.el-select-dropdown__item:visible', { hasText: '正反转控制排故' }).first().click(); await e.waitForTimeout(1500);
  await e.locator('[data-k="cc-faults"]').click(); await e.waitForTimeout(1500);
  const te = (await e.locator('[data-k="class-ctl"]').innerText()) + ' ' + (await e.locator('[data-k="fault-dispatch"]').innerText());
  ok('英文界面：控制条和下发故障都是英文（故障现象是网表内容，按内容翻译表）', /Pause class/.test(te) && /Broadcast my sandbox/.test(te) && /Fault switches/.test(te)
     && /One random fault each/.test(te) && !/(全班暂停|广播我的沙箱|故障开关|每人随机)/.test(te), te.slice(0, 240));
  await e.screenshot({ path: `${OUT}/fault_en.png` });
  ok('页面没有报错', !errs.length, errs.slice(0, 3));
  await br.close();
  const n = res.filter((r) => r[1]).length;
  console.log(`\n${n}/${res.length} 通过`);
  process.exit(n === res.length ? 0 : 1);
})().catch((e) => { console.error(e); process.exit(1); });
