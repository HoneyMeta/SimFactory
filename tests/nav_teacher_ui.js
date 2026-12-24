// 7.0.2: the teacher's left menu and class card (web, self-hosted server).
//   VF_URL=http://127.0.0.1:<scratch port> node tests/nav_teacher_ui.js       (never a live server)
// Teacher: "Current factory" folds away (no factory pages in the menu), opens on click and stays open after a reload,
// and is open on a factory page; the class card of the teacher's own class does not repeat the teacher's account.
// Admin (7.0.5): the factory pages fold away in the same manner; the class card names the teacher by name, not by account.
const path = require('path');
const fs = require('fs');
const pw = require(path.join(process.env.APPDATA, 'npm', 'node_modules', 'playwright'));

const SV = process.env.VF_URL || '';
if (!SV || /:(8800|8900)\b/.test(SV)) { console.log('VF_URL must point at a scratch server'); process.exit(2); }
const OUT = process.env.SHOT_DIR || path.join(__dirname, '..', 'data', 'ui_nav');
const STAMP = new Date().toISOString().slice(5, 19).replace(/[-:T]/g, '');
const res = [];
const ok = (name, cond, detail = '') => { res.push([name, !!cond]); console.log((cond ? 'PASS ' : 'FAIL ') + name, cond ? '' : String(detail).slice(0, 300)); };
const api = async (tok, method, url, body) => {
  const r = await fetch(SV + url, { method, headers: { 'Content-Type': 'application/json', 'X-Lang': 'zh-CN', ...(tok ? { Authorization: 'Bearer ' + tok } : {}) }, body: body ? JSON.stringify(body) : undefined });
  const t = await r.text();
  try { return Object.assign(JSON.parse(t), r.ok ? {} : { _status: r.status }); } catch { return { _status: r.status, _text: t }; }
};
const login = async (u, p) => (await api('', 'POST', '/api/login', { username: u, password: p })).token;
const wait = (p, ms) => p.waitForTimeout(ms);

(async () => {
  fs.mkdirSync(OUT, { recursive: true });
  const admin = await login('admin', 'honey123');
  const tu = `nav${STAMP.slice(-6)}`;
  await api(admin, 'POST', '/api/admin/users', { username: tu, name: '石老师', role: 'teacher', password: 'teach123' });
  const T = await login(tu, 'teach123');
  const cls = await api(T, 'POST', '/api/teach/classes', { name: `菜单班 ${STAMP}` });
  ok('teacher made a class', cls.id, JSON.stringify(cls));
  const list = await api(admin, 'GET', '/api/teach/classes');
  const row = (Array.isArray(list) ? list : []).find((c) => c.id === cls.id);
  ok('class list gives the teacher\'s name (teacher_name)', row && row.teacher === tu && row.teacher_name === '石老师', JSON.stringify(row));
  const ov = await api(T, 'GET', '/api/overview');
  const pid = ((ov.plants || [])[0] || {}).id;
  ok('teacher sees a factory in the overview', pid, JSON.stringify(ov).slice(0, 200));

  const args = ['--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--ignore-gpu-blocklist'];
  const br = await pw.chromium.launch({ channel: 'chrome', args }).catch(() => pw.chromium.launch({ args }));
  const errs = [];
  const page = async (tok) => {
    const ctx = await br.newContext({ locale: 'zh-CN', viewport: { width: 1600, height: 1000 } });
    await ctx.addInitScript(([t]) => {
      if (!sessionStorage.getItem('nav_init')) {                         // first load only: a reload keeps what the page stored
        sessionStorage.setItem('nav_init', '1');
        localStorage.setItem('vf_token', t); localStorage.setItem('vf_lang', 'zh-CN'); localStorage.removeItem('vf_nav_plant');
        localStorage.setItem('vf_teach_tour', '1'); localStorage.setItem('vf_guide_off', '1'); localStorage.setItem('vf_welcome_off', '1');
        sessionStorage.setItem('vf_pw_later', '1');
      }
    }, [tok]);
    const p = await ctx.newPage();
    p.on('pageerror', (e) => errs.push(`pageerror ${e.message.slice(0, 200)}`));
    return p;
  };
  const plantCount = (p) => p.locator('.side [data-k^="nav-p-"]').count();

  try {
    // ---------- teacher ----------
    const t = await page(T);
    await t.goto(SV + '/teach', { waitUntil: 'networkidle' }); await wait(t, 1200);
    const fold = t.locator('[data-k="nav-plant"]');
    ok('teacher: "Current factory" is a fold button', await fold.count() === 1);
    ok('teacher: folded by default (no factory pages in the menu)', (await plantCount(t)) === 0 && (await fold.getAttribute('aria-expanded')) === 'false', await plantCount(t));
    await t.screenshot({ path: `${OUT}/teacher_folded.png` });
    await fold.click(); await wait(t, 400);
    const open = await plantCount(t);
    ok('teacher: click opens the factory pages', open > 3 && (await fold.getAttribute('aria-expanded')) === 'true', open);
    await t.reload({ waitUntil: 'networkidle' }); await wait(t, 1000);
    ok('teacher: stays open after a reload', (await plantCount(t)) === open, await plantCount(t));
    await t.locator('[data-k="nav-plant"]').click(); await wait(t, 300);
    ok('teacher: click folds again', (await plantCount(t)) === 0, await plantCount(t));
    if (pid) {
      await t.goto(`${SV}/p/${pid}/reports`, { waitUntil: 'networkidle' }); await wait(t, 1500);   // the workbench has its own full-screen frame; reports uses the menu
      ok('teacher: on a factory page the factory menu is open', (await plantCount(t)) > 3 && await t.locator('[data-k="nav-plant"]').count() === 0, `${await plantCount(t)} items at ${t.url()}`);
      await t.screenshot({ path: `${OUT}/teacher_plant.png` });
    }
    await t.goto(SV + '/teach?tab=classes', { waitUntil: 'networkidle' }); await wait(t, 1200);
    const card = t.locator(`[data-class="${cls.id}"]`);
    const txt = (await card.textContent().catch(() => '')) || '';
    ok('teacher: own class card has no teacher account', txt.includes('名学生') && !txt.includes(tu) && !txt.includes('老师'), txt);
    await t.screenshot({ path: `${OUT}/teacher_classes.png` });
    await t.goto(SV + '/teach', { waitUntil: 'networkidle' }); await wait(t, 800);
    await t.evaluate(() => document.querySelector('#app').__vue_app__.config.globalProperties.$router.push('/teach?tab=classes')); await wait(t, 800);
    ok('teacher: going to /teach?tab=classes inside the app switches the tab', await t.locator(`[data-class="${cls.id}"]`).isVisible(), '');

    // ---------- admin ----------
    const a = await page(admin);
    await a.goto(SV + '/teach?tab=classes', { waitUntil: 'networkidle' }); await wait(a, 1200);
    const af = a.locator('[data-k="nav-plant"]');
    ok('admin: folded by default too', await af.count() === 1 && (await plantCount(a)) === 0, await plantCount(a));
    await a.setViewportSize({ width: 1366, height: 768 }); await wait(a, 400);
    const sb = await a.evaluate(() => { const w = document.querySelector('.side .el-scrollbar__wrap'); return w ? [w.scrollHeight, w.clientHeight] : null; });
    ok('admin: the folded menu fits 1366×768 without scrolling', sb && sb[0] <= sb[1] + 1, JSON.stringify(sb));
    await a.setViewportSize({ width: 1600, height: 1000 });
    await af.click(); await wait(a, 400);
    ok('admin: click opens the factory pages', (await plantCount(a)) > 3, await plantCount(a));
    const at = (await a.locator(`[data-class="${cls.id}"]`).textContent().catch(() => '')) || '';
    ok('admin: class card names the teacher by name', at.includes('石老师') && !at.includes(tu), at);
    await a.screenshot({ path: `${OUT}/admin_classes.png` });
  } catch (e) {
    ok('no exception', false, e.stack || e);
  }
  ok('no page errors', errs.length === 0, errs.join(' | '));
  await br.close();
  const n = res.filter((r) => r[1]).length;
  console.log(`${n}/${res.length} passed${n === res.length ? '' : '; FAILED: ' + JSON.stringify(res.filter((r) => !r[1]).map((r) => r[0]))}`);
  process.exit(n === res.length ? 0 : 1);
})();
