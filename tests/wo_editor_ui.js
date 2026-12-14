// 7.0 T7 工单编辑器走查（老师页，不写代码加一张工单）：教学 → 单项任务 → 排故工单 → "新建工单" →
//   填标题和报修单 → 变体 1：在下拉里点故障点 LB1_GAP、选"传感器常断"（原因、名称、关键词自动填上）、写标准维修记录 →
//   变体 2：程序缺陷（参考程序里的一段改掉）→ 保存（表单没有问题）→ 自动检查全过 → 存入工单库 → 关掉编辑器，发布向导里已经选中它（标"自编"）；
//   空变体保存会标出问题；复制内置工单来改；英文界面打开自己的工单再检查一遍。截图中文 + 英文。
// 需要：服务器 VF_URL（serve，不要用正在用的 8800）。  node tests/wo_editor_ui.js
const path = require('path');
const fs = require('fs');
const pw = require(path.join(process.env.APPDATA, 'npm', 'node_modules', 'playwright'));
const SV = process.env.VF_URL || 'http://127.0.0.1:8800';
const OUT = process.env.SHOT_DIR || path.join(__dirname, '..', 'data', 'ui_wo_editor');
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
  if (!users.includes('we_teacher')) await api(admin, 'POST', '/api/admin/users', { username: 'we_teacher', name: '吴老师', role: 'teacher', password: 'teach123' });
  const T = await login('we_teacher', 'teach123');
  const title = `贴标机缺标 ${STAMP}`;

  const br = await pw.chromium.launch({ channel: 'chrome' }).catch(() => pw.chromium.launch());
  const errs = [];
  const page = async (lang) => {
    const ctx = await br.newContext({ locale: lang, viewport: { width: 1600, height: 1000 } });
    await ctx.addInitScript(([t, l]) => {
      localStorage.setItem('vf_token', t); localStorage.setItem('vf_lang', l);
      localStorage.setItem('vf_teach_tour', '1'); localStorage.setItem('vf_guide_off', '1'); sessionStorage.setItem('vf_pw_later', '1'); localStorage.setItem('vf_welcome_off', '1');
    }, [T, lang]);
    const p = await ctx.newPage();
    p.on('pageerror', (e) => errs.push(`pageerror ${e.message.slice(0, 200)}`));
    p.on('console', (m) => { if (m.type() === 'error' && !/favicon|40[0-9]|Failed to load resource/.test(m.text())) errs.push('console ' + m.text().slice(0, 200)); });
    return p;
  };
  const openWizard = async (p) => {
    await p.goto(`${SV}/teach?tab=publish`, { waitUntil: 'networkidle' }); await p.waitForTimeout(1200);
    await p.locator('[data-k="pw-kind-wo"]').click(); await p.waitForTimeout(800);
  };
  const pickOpt = async (p, sel, text, typeIt = '') => {
    await sel.click(); await p.waitForTimeout(300);
    if (typeIt) { await p.keyboard.type(typeIt); await p.waitForTimeout(300); }
    await p.locator(`.el-select-dropdown__item:visible:has-text("${text}")`).first().click(); await p.waitForTimeout(300);
  };
  const dlgOf = (p) => p.locator('.el-dialog[data-k="woe-dialog"]');

  const p = await page('zh-CN');
  await openWizard(p);
  await p.locator('[data-k="pw-wo-new"]').click();
  const dlg = dlgOf(p);
  await dlg.waitFor({ state: 'visible', timeout: 10000 }); await p.waitForTimeout(1500);
  // the first draft of a scene waits for the scene's no-fault trial run (simulated once on the server, ~2 s on a busy machine)
  await dlg.locator('.woe-var').first().waitFor({ timeout: 15000 }).catch(() => undefined); await p.waitForTimeout(300);
  const heads = await dlg.locator('.woe-h').allInnerTexts();
  ok('新建工单：编辑器打开，三块（工单和报修单 / 试车验收 / 故障变体），已经有一个空变体', heads.length === 3 && /工单和报修单/.test(heads[0]) && /试车验收/.test(heads[1])
     && /故障变体/.test(heads[2]) && (await dlg.locator('.woe-var').count()) === 1, heads.join(' | ').replace(/\n/g, ' '));
  await dlg.locator('input[data-k="woe-title"]').fill(title);
  await dlg.locator('textarea[data-k="woe-report"]').fill('贴标机老是不出标，剔除的瓶子越来越多。');
  ok('试车验收：默认合格品统计和"必须为 0"已按场景填好', /R_OK/.test(await dlg.locator('[data-k="woe-good"]').innerText())
     && /无故障时试车 60 秒/.test(await dlg.locator('.woe-hint').innerText()), await dlg.locator('.woe-hint').innerText());

  // variant 1: part fault picked from the drop-downs
  const v1 = dlg.locator('.woe-var').nth(0);
  await pickOpt(p, v1.locator('[data-k="woe-v-target"]'), 'LB1_GAP', 'LB1_GAP');
  await pickOpt(p, v1.locator('[data-k="woe-v-fault"]'), '传感器常断');
  const kwc = await v1.locator('[data-k="woe-v-kwc"]').innerText();
  ok('选了故障点和故障：原因、变体名称、维修记录关键词自动填上，能排除的处理列出来',
     /脏污/.test(await v1.locator('[data-k="woe-v-cause"]').innerText()) && /传感器常断/.test(await v1.locator('input[data-k="woe-v-title"]').inputValue())
     && /脏污/.test(kwc) && /清洁/.test(await v1.locator('[data-k="woe-v-kwa"]').innerText()) && /清洁.*满分/.test(await v1.locator('[data-k="woe-v-fixes"]').innerText()),
     `${await v1.locator('[data-k="woe-v-cause"]').innerText()} | ${kwc.replace(/\n/g, ',')} | ${await v1.locator('[data-k="woe-v-fixes"]').innerText()}`);
  await v1.locator('input[data-k="woe-v-note"]').fill('在线监控：送标时 LB1_GAP 一直是 0');
  for (const [k, t] of [['phenomenon', '出标不停，标签掉在地上'], ['cause', '标签电眼镜头脏污，看不到间隙'], ['action', '断电挂牌后清洁电眼镜头'], ['prevention', '每班点检擦拭电眼']]) {
    await v1.locator(`input[data-k="woe-v-rec-${k}"]`).fill(t);
  }
  // variant 2: program defect
  await dlg.locator('[data-k="woe-add-var"]').click(); await p.waitForTimeout(300);
  const v2 = dlg.locator('.woe-var').nth(1);
  await v2.locator('[data-k="woe-v-cat"] label:has-text("程序缺陷")').click(); await p.waitForTimeout(300);
  await v2.locator('[data-k="woe-prog-toggle"]').click(); await p.waitForTimeout(300);
  ok('程序缺陷：能看参考程序', /T#950MS/.test(await v2.locator('[data-k="woe-prog"]').innerText()));
  await v2.locator('textarea[data-k="woe-v-find"]').fill('PT := T#950MS');
  await v2.locator('textarea[data-k="woe-v-replace"]').fill('PT := T#1700MS');
  for (const [k, t] of [['phenomenon', '标签出来时瓶子已经过去了'], ['cause', '贴标延时定时器参数被改大'], ['action', '把延时改回 950 毫秒并下载程序'], ['prevention', '程序改动要审批、备份']]) {
    await v2.locator(`input[data-k="woe-v-rec-${k}"]`).fill(t);
  }
  ok('程序缺陷：原因自动选"程序参数错误"、学员要点到 PLC', /程序参数/.test(await v2.locator('[data-k="woe-v-cause"]').innerText()) && /PLC/.test(await v2.locator('[data-k="woe-v-answer"]').innerText()),
     await v2.locator('[data-k="woe-v-answer"]').innerText());

  // an empty variant: saving shows its problems; delete it again
  await dlg.locator('[data-k="woe-add-var"]').click(); await p.waitForTimeout(300);
  await p.locator('[data-k="woe-save"]').click(); await p.waitForTimeout(1500);
  const v3iss = await dlg.locator('.woe-var').nth(2).locator('[data-k="woe-issues"]').innerText().catch(() => '');
  ok('空变体保存：卡片下标出问题，底下写着有几个问题', /故障点/.test(v3iss) && /个问题/.test(await p.locator('[data-k="woe-sum"]').innerText()), v3iss.replace(/\n/g, ' '));
  await dlg.locator('.woe-var').nth(2).locator('[data-k="woe-v-del"]').click(); await p.waitForTimeout(300);
  await p.locator('[data-k="woe-save"]').click(); await p.waitForTimeout(1500);
  ok('删掉空变体再保存：表单没有问题', /表单没有问题/.test(await p.locator('[data-k="woe-sum"]').innerText()), await p.locator('[data-k="woe-sum"]').innerText());

  await p.locator('[data-k="woe-check"]').click();
  await dlg.locator('[data-k="woe-check-res"]').waitFor({ timeout: 60000 }); await p.waitForTimeout(600);
  const res1 = await dlg.locator('[data-k="woe-check-res"]').innerText();
  const lines = await dlg.locator('[data-k="woe-v-check"] .woe-ck-line').allInnerTexts();
  ok('自动检查全过：无故障试车合格；每个变体有现象、标准处理后试车合格、标准路径满分', /全部通过/.test(res1) && /2\/2/.test(res1) && lines.length === 6
     && lines.filter((t) => /100 \/ 100/.test(t)).length === 2 && (await dlg.locator('[data-k="woe-v-check"] .woe-ck-line.error').count()) === 0,
     `${res1.replace(/\n/g, ' ')} | ${lines.join(' / ')}`);
  await dlg.locator('[data-k="woe-sec-vars"]').scrollIntoViewIfNeeded();
  await p.screenshot({ path: `${OUT}/woe_check.png` });
  await dlg.locator('.woe-main').evaluate((e) => { e.scrollTop = 0; });
  await p.waitForTimeout(300);
  await p.screenshot({ path: `${OUT}/woe_form.png` });

  await p.locator('[data-k="woe-publish"]').click();
  await p.locator('[data-k="woe-sum"]:has-text("已存入工单库")').waitFor({ timeout: 60000 }).catch(() => null); await p.waitForTimeout(800);
  ok('存入工单库：状态变成"已存入工单库"', /已存入工单库/.test(await p.locator('[data-k="woe-sum"]').innerText()), await p.locator('[data-k="woe-sum"]').innerText());
  await p.locator('[data-k="woe-close"]').click(); await p.waitForTimeout(800);
  const mine = (await api(T, 'GET', '/api/teach/wo-author')).mine.find((m) => m.title === title);
  const item = p.locator(`[data-wo="${mine?.id}"]`);
  ok('关掉编辑器：发布向导的工单列表里有它、已选中、标"自编"', mine && (await item.count()) === 1 && /on/.test(await item.getAttribute('class')) && /自编/.test(await item.innerText()),
     mine?.id);
  ok('右边显示这张工单的报修单', /不出标/.test(await p.locator('[data-k="pw-wo"] .right').innerText()), (await p.locator('[data-k="pw-wo"] .right').innerText()).slice(0, 120));
  await p.screenshot({ path: `${OUT}/woe_wizard.png` });

  // copy a built-in work order
  await p.locator('[data-wo="wo_label_01"]').click(); await p.waitForTimeout(300);
  ok('选内置工单：按钮是"复制来改"', /复制来改/.test(await p.locator('[data-k="pw-wo-edit"]').innerText()));
  await p.locator('[data-k="pw-wo-edit"]').click();
  await dlg.waitFor({ state: 'visible' }); await p.waitForTimeout(2000);
  ok('复制内置工单：6 个变体都带过来、标题带"副本"、表单没有问题', (await dlg.locator('.woe-var').count()) === 6 && /副本/.test(await dlg.locator('input[data-k="woe-title"]').inputValue())
     && /表单没有问题/.test(await p.locator('[data-k="woe-sum"]').innerText()), await p.locator('[data-k="woe-sum"]').innerText());
  await p.screenshot({ path: `${OUT}/woe_copy.png` });
  await p.locator('[data-k="woe-close"]').click(); await p.waitForTimeout(500);

  // English: open my own work order from the wizard and run the check
  const e = await page('en');
  await openWizard(e);
  await e.locator(`[data-wo="${mine?.id}"]`).click(); await e.waitForTimeout(300);
  ok('英文：自己的工单按钮是"Edit"', /^\s*Edit\s*$/.test(await e.locator('[data-k="pw-wo-edit"]').innerText()), await e.locator('[data-k="pw-wo-edit"]').innerText());
  await e.locator('[data-k="pw-wo-edit"]').click();
  const de = dlgOf(e);
  await de.waitFor({ state: 'visible' }); await e.waitForTimeout(1500);
  await e.locator('[data-k="woe-check"]').click();
  await de.locator('[data-k="woe-check-res"]').waitFor({ timeout: 60000 }); await e.waitForTimeout(600);
  const he = await de.locator('.woe-h').allInnerTexts();
  const re = await de.locator('[data-k="woe-check-res"]').innerText();
  const le = await de.locator('[data-k="woe-v-check"] .woe-ck-line').allInnerTexts();
  ok('英文：标题、自动检查结果都是英文', /Work order and fault report/.test(he[0] || '') && /All automatic checks passed/.test(re)
     && le.length === 6 && !le.some((t) => /[一-鿿]/.test(t)), `${he.join(' | ').replace(/\n/g, ' ')} | ${le.slice(0, 3).join(' / ')}`);
  await e.screenshot({ path: `${OUT}/woe_en.png` });

  ok('没有页面错误', errs.length === 0, errs.slice(0, 4).join(' || '));
  await br.close();
  const n = res.filter((r) => r[1]).length;
  console.log(`\n${n}/${res.length} passed`);
  process.exit(n === res.length ? 0 : 1);
})().catch((e) => { console.error(e); process.exit(2); });
