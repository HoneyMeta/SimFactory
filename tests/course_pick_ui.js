// 7.0 T2 三步开课走查（老师页）：教学控制台"发布课程" → ① 点课程包 → ② 去掉一章（只发前面的课）→ ③ 选班级 → 发布；
//   再打开：已发布的课打勾、锁住、标"已发布"，剩下的默认选上，发布后补齐。截图中文 + 英文。
// 需要：服务器 VF_URL（serve，不要用正在用的 8800）。  node tests/course_pick_ui.js
const path = require('path');
const fs = require('fs');
const pw = require(path.join(process.env.APPDATA, 'npm', 'node_modules', 'playwright'));
const SV = process.env.VF_URL || 'http://127.0.0.1:8800';
const OUT = process.env.SHOT_DIR || path.join(__dirname, '..', 'data', 'ui_course_pick');
const STAMP = new Date().toISOString().slice(5, 19).replace(/[-:T]/g, '');
const res = [];
const ok = (name, cond, detail = '') => { res.push([name, !!cond]); console.log((cond ? 'PASS ' : 'FAIL ') + name, String(detail).slice(0, 260)); };
const api = async (tok, method, url, body) => {
  const r = await fetch(SV + url, { method, headers: { 'Content-Type': 'application/json', 'X-Lang': 'zh-CN', ...(tok ? { Authorization: 'Bearer ' + tok } : {}) },
    body: body ? JSON.stringify(body) : undefined });
  const t = await r.text();
  try { return JSON.parse(t); } catch { return { _status: r.status, _text: t }; }
};
const login = async (u, p) => (await api('', 'POST', '/api/login', { username: u, password: p })).token;

(async () => {
  fs.mkdirSync(OUT, { recursive: true });
  const admin = await login('admin', 'honey123');
  const users = (await api(admin, 'GET', '/api/admin/users')).users.map((u) => u.username);
  if (!users.includes('cu_teacher')) await api(admin, 'POST', '/api/admin/users', { username: 'cu_teacher', name: '周老师', role: 'teacher', password: 'teach123' });
  const T = await login('cu_teacher', 'teach123');
  const cname = `开课走查班 ${STAMP}`;
  const cls = await api(T, 'POST', '/api/teach/classes', { name: cname });
  await api(T, 'POST', `/api/teach/classes/${cls.id}/roster`, { csv: `cq${STAMP.slice(-6)},王小明`, default_password: 'stu123' });
  const course = (await api(T, 'GET', '/api/teach/courses')).find((c) => c.id === 'machining');
  const L = course.chapters.flatMap((ch) => ch.lessons.map((l) => l.id));
  const last = course.chapters[course.chapters.length - 1];
  const lessonsOf = async () => (await api(T, 'GET', `/api/teach/assignments?class_id=${cls.id}`)).filter((a) => a.course === 'machining').map((a) => a.lesson);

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
  const openPublish = async (p) => {
    await p.goto(`${SV}/teach`, { waitUntil: 'networkidle' }); await p.waitForTimeout(1200);
    await p.locator('[data-tour="tc-publish"]').click(); await p.waitForTimeout(1200);
  };
  const pickClass = async (p) => {
    await p.locator('.course-publish .cp-foot .el-select').first().click(); await p.waitForTimeout(400);
    await p.locator(`.el-select-dropdown__item:visible:has-text("${cname}")`).first().click(); await p.waitForTimeout(400);
  };

  const p = await page('zh-CN');
  await openPublish(p);
  const cp = p.locator('.course-publish');
  const heads = await cp.locator('.cp-h').allInnerTexts();
  ok('三步：① 选课程包 ② 选课次 ③ 选班级并发布', heads.length === 3 && /选课程包/.test(heads[0]) && /选课次/.test(heads[1]) && /选班级并发布/.test(heads[2]), heads.join(' | ').replace(/\n/g, ' '));
  await cp.locator('[data-course="machining"]').click(); await p.waitForTimeout(500);
  ok(`① 点课程包：② 列出 ${L.length} 课，默认全选`, (await cp.locator('[data-lesson]').count()) === L.length
     && new RegExp(`已选 ${L.length} / ${L.length} 课`).test(await cp.locator('[data-k="cp-picked"]').innerText()), await cp.locator('[data-k="cp-picked"]').innerText());
  await cp.locator(`[data-ch="${last.id}"] .chtitle .el-checkbox`).click(); await p.waitForTimeout(300);
  const n1 = L.length - last.lessons.length;
  ok(`② 去掉最后一章：已选 ${n1} 课`, new RegExp(`已选 ${n1} / ${L.length} 课`).test(await cp.locator('[data-k="cp-picked"]').innerText()), await cp.locator('[data-k="cp-picked"]').innerText());
  await pickClass(p);
  const sm = await cp.locator('[data-k="cp-summary"]').innerText();
  ok(`③ 选班级：底下写着"将发布 ${n1} 课"`, new RegExp(`将发布 ${n1} 课`).test(sm), sm);
  await p.screenshot({ path: `${OUT}/pick_lessons.png` });
  await cp.locator('[data-k="cp-publish"]').click();
  await p.waitForSelector('.course-progress', { timeout: 20000 }).catch(() => null); await p.waitForTimeout(800);
  const got = await lessonsOf();
  ok(`发布：班里生成了 ${n1} 课的作业（没选的那章没有）`, got.length === n1 && !last.lessons.some((l) => got.includes(l.id)), got.join(','));

  // reopen: published lessons are locked and marked; the rest are selected
  await openPublish(p);
  await cp.locator('[data-course="machining"]').click(); await p.waitForTimeout(300);
  await pickClass(p);
  const haveTags = await cp.locator('.cp-have').count();
  const sm2 = await cp.locator('[data-k="cp-summary"]').innerText();
  ok(`再打开、选同一个班：已发布的 ${n1} 课打勾、锁住、标"已发布"，将发布剩下的 ${last.lessons.length} 课`, haveTags === n1
     && (await cp.locator('[data-lesson] .el-checkbox.is-disabled').count()) === n1 && new RegExp(`将发布 ${last.lessons.length} 课`).test(sm2) && /另有 \d+ 课已经发布/.test(sm2), `${haveTags} | ${sm2}`);
  await p.screenshot({ path: `${OUT}/pick_again.png` });
  await cp.locator('[data-k="cp-publish"]').click();
  await p.waitForSelector('.course-progress', { timeout: 20000 }).catch(() => null); await p.waitForTimeout(800);
  ok('补发：整门课都发布了', (await lessonsOf()).length === L.length, (await lessonsOf()).length);

  const e = await page('en');
  await openPublish(e);
  await e.locator('.course-publish [data-course="machining"]').click(); await e.waitForTimeout(400);
  const he = await e.locator('.course-publish .cp-h').allInnerTexts();
  ok('英文界面：三步的标题', /Choose a course/.test(he[0] || '') && /Choose the lessons/.test(he[1] || '') && /Choose the class and publish/.test(he[2] || ''), he.join(' | ').replace(/\n/g, ' '));
  await e.screenshot({ path: `${OUT}/pick_en.png` });

  ok('没有页面错误', errs.length === 0, errs.slice(0, 4).join(' || '));
  await br.close();
  const n = res.filter((r) => r[1]).length;
  console.log(`\n${n}/${res.length} passed`);
  process.exit(n === res.length ? 0 : 1);
})().catch((e) => { console.error(e); process.exit(2); });
