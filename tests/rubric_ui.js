// 7.0 T3 评分权重、改分留痕走查（老师页）：
//   任务 → "评分权重和改分记录" → 把"启动"一项的权重调高 → 不写原因保存被拦 → 写原因保存 → 提示重算了几份 → 改分记录页有这一条；
//   学员的"提交与复核"：改分 → 出现"改分原因（必填）" → 不写原因被拦 → 写了保存 → 提交卡片上列出改分记录（调权重重算、改分）；
//   提交卡片"打印评分表"、任务菜单"打印全班评分表"：新窗口里是带签字栏的评分表，打印成 PDF 每人正好一页 A4。
// 截图中文 + 英文。需要：服务器 VF_URL（serve，不要用正在用的 8800）。  node tests/rubric_ui.js
const path = require('path');
const fs = require('fs');
const pw = require(path.join(process.env.APPDATA, 'npm', 'node_modules', 'playwright'));
const SV = process.env.VF_URL || 'http://127.0.0.1:8800';
const OUT = process.env.SHOT_DIR || path.join(__dirname, '..', 'data', 'ui_rubric');
const STAMP = new Date().toISOString().slice(5, 19).replace(/[-:T]/g, '');
const res = [];
const ok = (name, cond, detail = '') => { res.push([name, !!cond]); console.log((cond ? 'PASS ' : 'FAIL ') + name, String(detail).slice(0, 260)); };
const api = async (tok, method, url, body) => {
  const r = await fetch(SV + url, { method, headers: { 'Content-Type': 'application/json', 'X-Lang': 'zh-CN', ...(tok ? { Authorization: 'Bearer ' + tok } : {}) },
    body: body ? JSON.stringify(body) : undefined });
  const t = await r.text();
  try { return Object.assign(JSON.parse(t), r.ok ? {} : { _status: r.status }); } catch { return { _status: r.status, _text: t }; }
};
const login = async (u, p) => (await api('', 'POST', '/api/login', { username: u, password: p })).token;
const until = async (fn, s = 8) => { const t0 = Date.now(); while (Date.now() - t0 < s * 1000) { if (await fn().catch(() => false)) return (Date.now() - t0) / 1000; await new Promise((r) => setTimeout(r, 100)); } return null; };

(async () => {
  fs.mkdirSync(OUT, { recursive: true });
  const admin = await login('admin', 'honey123');
  const users = (await api(admin, 'GET', '/api/admin/users')).users.map((u) => u.username);
  if (!users.includes('cu_teacher')) await api(admin, 'POST', '/api/admin/users', { username: 'cu_teacher', name: '周老师', role: 'teacher', password: 'teach123' });
  const T = await login('cu_teacher', 'teach123');
  const cls = await api(T, 'POST', '/api/teach/classes', { name: `评分走查班 ${STAMP}` });
  const studs = ['01', '02', '03'].map((x) => `ru${STAMP.slice(-5)}${x}`);
  const names = ['王小明', '李华', '张伟'];
  await api(T, 'POST', `/api/teach/classes/${cls.id}/roster`, { csv: studs.map((s, i) => `${s},${names[i]}`).join('\n'), default_password: 'stu123' });
  const title = `电机自锁控制 ${STAMP.slice(-4)}`;
  const a = await api(T, 'POST', '/api/teach/assignments', { class_id: cls.id, scene: 's01_motor_latch', title, faults: [], start_faults: [], hints: true });
  const det = await api(T, 'GET', '/api/teach/scenes/s01_motor_latch');
  const ref = det.reference && det.reference.st ? det.reference.st : det.reference;
  const lines = ref.source.split('\n');
  const broken = { ...ref, source: lines.map((ln, i) => (i < lines.length / 2 || !ln.includes(':=') ? ln : '(* ' + ln.replace('*)', '') + ' *)')).join('\n') };
  const S = {};
  for (const [s, prog] of [[studs[0], ref], [studs[1], broken]]) {
    S[s] = await login(s, 'stu123');
    const sb = await api(S[s], 'POST', `/api/teach/assignments/${a.id}/sandbox`);
    await api(S[s], 'POST', `/api/p/${sb.pid}/cells/CELL1/program/download`, { program: prog });
    const r = await api(S[s], 'POST', `/api/teach/assignments/${a.id}/submit`, {});
    console.log(`   ${s} 提交 ${r.score}`);
  }
  const s2 = studs[1];
  const before = (await api(T, 'GET', `/api/teach/assignments/${a.id}/submissions?username=${s2}`))[0].auto_score;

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
  const openTask = async (p, taskMenu) => {
    await p.goto(`${SV}/teach`, { waitUntil: 'networkidle' }); await p.waitForTimeout(1200);
    await p.locator('[data-tour="tc-pick"]').click(); await p.waitForTimeout(400);
    await p.locator('.el-select-dropdown__item:visible', { hasText: title }).first().click(); await p.waitForTimeout(1500);
    await p.locator('.el-dropdown > .el-button', { hasText: taskMenu }).first().click(); await p.waitForTimeout(400);
    await p.locator('[data-k="tc-rubric"]').click(); await p.waitForTimeout(1200);
  };
  const lastMsg = async (p, kind) => (await p.locator(`.el-message--${kind}`).last().innerText().catch(() => '')).trim();

  // ---------- rubric dialog ----------
  const p = await page(T, 'zh-CN');
  await openTask(p, '任务');
  const dlg = p.locator('[data-k="rub-dialog"]');
  const rows = dlg.locator('[data-k="rub-table"] tbody tr');
  ok('任务菜单 → 评分权重：6 个评分项、默认权重、合计 100', await rows.count() === 6 && (await dlg.locator('[data-k="rub-total"]').innerText()).trim() === '100', await rows.count());
  const inp = dlg.locator('tr[data-key="start_ok"] input');
  await inp.fill('60'); await inp.press('Tab'); await p.waitForTimeout(300);
  ok('调高"启动"的权重：合计跟着变 140、占比重算、这一行标出改动', (await dlg.locator('[data-k="rub-total"]').innerText()).trim() === '140'
     && (await dlg.locator('tr[data-key="start_ok"]').getAttribute('class')).includes('trbChanged'), await dlg.locator('[data-k="rub-total"]').innerText());
  await dlg.locator('[data-k="rub-save"]').click(); await p.waitForTimeout(500);
  ok('不写原因保存：提示要写原因，没保存', /原因/.test(await lastMsg(p, 'warning')) && !(await api(T, 'GET', `/api/teach/assignments/${a.id}/rubric`)).custom, await lastMsg(p, 'warning'));
  await dlg.locator('input[data-k="rub-reason"]').fill('这次实训侧重启动和自锁');
  await p.screenshot({ path: `${OUT}/rubric_weights.png` });
  await dlg.locator('[data-k="rub-save"]').click();
  await until(async () => (await p.locator('.el-message--success').count()) > 0);
  const okMsg = await lastMsg(p, 'success');
  const after = (await api(T, 'GET', `/api/teach/assignments/${a.id}/submissions?username=${s2}`))[0].auto_score;
  ok('写原因保存：提示"已重算 2 份提交"，学员的自动分按新权重变了', /已重算 2 份提交/.test(okMsg) && after !== before, `${okMsg} | ${before} → ${after}`);
  await p.waitForTimeout(800);
  const aud = await dlg.locator('[data-k="rub-audit"]').innerText().catch(() => '');
  ok('保存后切到改分记录：改评分权重（新权重、原因）、改权重重算（几分到几分）', /改评分权重/.test(aud) && /启动/.test(aud) && /这次实训侧重启动和自锁/.test(aud) && /改权重重算/.test(aud)
     && aud.includes(`${before} → ${after}`), aud.replace(/\n/g, ' | '));
  await p.screenshot({ path: `${OUT}/rubric_audit.png` });
  await p.keyboard.press('Escape'); await p.waitForTimeout(600);

  // ---------- review: reason required ----------
  await p.locator(`.stu[data-user="${s2}"]`).click(); await p.waitForTimeout(800);
  await p.locator('.el-tabs__item', { hasText: '提交与复核' }).click(); await p.waitForTimeout(1200);
  const card = p.locator('.el-tab-pane:visible').locator('[data-k="review-score"]').first();
  ok('提交卡片上列出这份提交的改分记录（调了评分权重）', /调了评分权重/.test(await p.locator('[data-k="sub-audit"]').first().innerText().catch(() => '')),
     await p.locator('[data-k="sub-audit"]').first().innerText().catch(() => ''));
  ok('分数没改时没有原因框', await p.locator('[data-k="review-reason"]').count() === 0);
  await card.locator('input').fill('80'); await card.locator('input').press('Tab'); await p.waitForTimeout(400);
  ok('改了分数：出现"改分原因（必填）"', await p.locator('[data-k="review-reason"]').count() === 1,
     await p.locator('input[data-k="review-reason"]').getAttribute('placeholder').catch(() => ''));
  await p.locator('.el-button', { hasText: '保存复核' }).first().click(); await p.waitForTimeout(500);
  const subs0 = await api(T, 'GET', `/api/teach/assignments/${a.id}/submissions?username=${s2}`);
  ok('不写原因保存：提示"改分要写原因"，没保存', /改分要写原因/.test(await lastMsg(p, 'warning')) && subs0[0].override_score === null, await lastMsg(p, 'warning'));
  await p.locator('input[data-k="review-reason"]').fill('自锁回路写法不规范，按实训评分标准扣分');
  await p.screenshot({ path: `${OUT}/review_reason.png` });
  await p.locator('.el-button', { hasText: '保存复核' }).first().click();
  await until(async () => (await api(T, 'GET', `/api/teach/assignments/${a.id}/submissions?username=${s2}`))[0].override_score === 80);
  await p.waitForTimeout(1200);
  const sa = await p.locator('[data-k="sub-audit"]').first().innerText().catch(() => '');
  ok('保存后：卡片上多一条"周老师 改分 … → 80 · 原因"', new RegExp(`周老师 改分 ${after} → 80`).test(sa) && /自锁回路写法不规范/.test(sa), sa.replace(/\n/g, ' | '));
  await p.locator('[data-k="sub-audit"]').first().scrollIntoViewIfNeeded();
  await p.screenshot({ path: `${OUT}/review_audit.png` });

  // ---------- paper score sheets ----------
  const pdfPages = (buf) => (buf.toString('latin1').match(/\/Type\s*\/Page[^s]/g) || []).length;
  const [pop] = await Promise.all([p.waitForEvent('popup'), p.locator('[data-k="sub-sheet"]').first().click()]);
  await pop.waitForLoadState(); await pop.waitForTimeout(600);
  const st = await pop.locator('body').innerText();
  ok('提交卡片"打印评分表"：新窗口打开这个学员的评分表（得分、改分、原因、签字栏）', /评分表/.test(st) && /李华/.test(st) && /80/.test(st) && /自锁回路写法不规范/.test(st)
     && /评分人签字/.test(st) && /复核人签字/.test(st), st.slice(0, 160).replace(/\n/g, ' | '));
  await pop.screenshot({ path: `${OUT}/sheet_student.png`, fullPage: true });
  const pdf1 = await pop.pdf({ path: `${OUT}/sheet_student.pdf`, format: 'A4', preferCSSPageSize: true });
  ok('打印出来正好一页 A4', pdfPages(pdf1) === 1, pdfPages(pdf1));
  await pop.close();
  await p.locator('.el-dropdown > .el-button', { hasText: '任务' }).first().click(); await p.waitForTimeout(400);
  const [pop2] = await Promise.all([p.waitForEvent('popup'), p.locator('[data-k="tc-sheet-all"]').click()]);
  await pop2.waitForLoadState(); await pop2.waitForTimeout(600);
  const pdf3 = await pop2.pdf({ path: `${OUT}/sheet_all.pdf`, format: 'A4', preferCSSPageSize: true });
  ok('任务菜单"打印全班评分表"：每人一页（3 人 3 页）', await pop2.locator('section.sheet').count() === 3 && pdfPages(pdf3) === 3, pdfPages(pdf3));
  await pop2.close();

  // ---------- English ----------
  const e = await page(T, 'en');
  await openTask(e, 'Task');
  const de = e.locator('[data-k="rub-dialog"]');
  const head = await de.locator('.el-dialog__title').innerText().catch(() => '');
  ok('英文界面：评分权重对话框', /Scoring weights/.test(head) && /Item/.test(await de.locator('[data-k="rub-table"] thead').innerText()), head);
  await e.screenshot({ path: `${OUT}/rubric_en.png` });
  await de.locator('.el-tabs__item', { hasText: 'Score changes' }).click(); await e.waitForTimeout(500);
  const ae = await de.locator('[data-k="rub-audit"]').innerText().catch(() => '');
  ok('英文改分记录', /Scoring weights changed/.test(ae) && /Regraded/.test(ae), ae.replace(/\n/g, ' | ').slice(0, 200));
  await e.screenshot({ path: `${OUT}/rubric_audit_en.png` });

  ok('没有页面错误', errs.length === 0, errs.slice(0, 4).join(' || '));
  await br.close();
  const n = res.filter((r) => r[1]).length;
  console.log(`\n${n}/${res.length} passed`);
  process.exit(n === res.length ? 0 : 1);
})().catch((e) => { console.error(e); process.exit(2); });
