"""7.0 排故工单接口测试（先启动 serve，VF_URL 指向它；不要指向正在用的 8800）：
    python tests/wo_check.py
覆盖：工单列表、发布工单作业；每个故障变体：接单后故障现象真的出现 → 按"标准路径"操作 → 得满分；
学员在工单进行中拿不到故障列表、讲解、教练、AI 助教、恢复初始程序；没断电就动手记 ★、考试模式 ★ 整单 0 分；
判错扣分；回放；老师看全班进度。
"""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import i18n_pin  # noqa: E402,F401
import csv
import io
import json
import os
import sys
import time
import urllib.error
import urllib.request

sys.stdout.reconfigure(encoding='utf-8')
B = os.environ.get('VF_URL', 'http://127.0.0.1:8800')
WO = os.environ.get('VF_WO', 'wo_label_01')
SPEED = float(os.environ.get('VF_WO_SPEED', 10))
res = []
STAMP = time.strftime('%m%d%H%M%S')


def call(method, url, body=None, tok='', timeout=300):
    r = urllib.request.Request(B + url, method=method, data=json.dumps(body).encode() if body is not None else None,
                               headers={'Content-Type': 'application/json', **({'Authorization': 'Bearer ' + tok} if tok else {})})
    with urllib.request.urlopen(r, timeout=timeout) as f:
        d = f.read()
        return json.loads(d) if d else None


def code(method, url, body=None, tok=''):
    try:
        call(method, url, body, tok)
        return 200
    except urllib.error.HTTPError as e:
        return e.code


def ok(name, cond, detail=''):
    res.append((name, bool(cond)))
    print(('PASS ' if cond else 'FAIL ') + name, str(detail)[:300], flush=True)


def login(u, pw='honey123'):
    return call('POST', '/api/login', {'username': u, 'password': pw})['token']


A = login('admin')
users = {u['username'] for u in call('GET', '/api/admin/users', tok=A)['users']}
if 'wo_teacher' not in users:
    call('POST', '/api/admin/users', {'username': 'wo_teacher', 'name': '排故老师', 'role': 'teacher', 'password': 'teach123'}, tok=A)
T = login('wo_teacher', 'teach123')
cid = call('POST', '/api/teach/classes', {'name': f'排故班 {STAMP}', 'descr': ''}, tok=T)['id']
studs = ['wo_s1', 'wo_s2']
buf = io.StringIO()
w = csv.writer(buf)
w.writerow(['学号', '姓名', '密码'])
for s in studs:
    w.writerow([s, s, 'stu123'])
call('POST', f'/api/teach/classes/{cid}/roster', {'csv': buf.getvalue(), 'default_password': 'stu123'}, tok=T)
S = {s: login(s, 'stu123') for s in studs}

lst = call('GET', '/api/teach/workorders', tok=T)
ok('工单列表里有贴标机工单', any(x['id'] == WO for x in lst['workorders']), [x['id'] for x in lst['workorders']])
ok('学员看不到工单库', code('GET', '/api/teach/workorders', tok=S['wo_s1']) == 403)
aid = call('POST', '/api/teach/workorders/publish', {'class_id': cid, 'wo': WO, 'mode': 'practice'}, tok=T)['id']
aid_x = call('POST', '/api/teach/workorders/publish', {'class_id': cid, 'wo': WO, 'mode': 'exam', 'title': '排故考核'}, tok=T)['id']
ok('发布工单作业', aid and aid_x)
wdef = call('GET', f'/api/teach/assignments/{aid}/wo', tok=T)
ok('工单视图：报修单、原因词汇、处理动作', wdef['wo']['report'].get('text') and len(wdef['causes']) >= 10 and len(wdef['actions']) >= 6)
task = call('GET', f'/api/teach/assignments/{aid}/task', tok=S['wo_s1']) if code('GET', f'/api/teach/assignments/{aid}/task', tok=S['wo_s1']) == 200 else None
if task is not None:
    sc_ = task.get('scene') or {}
    ok('学员任务书是报修单，不含参考答案', task.get('kind') == 'workorder' and '报修单' in (sc_.get('brief_md') or '') and 'reference' not in sc_,
       (sc_.get('brief_md') or '')[:60])


def sandbox(tok, a):
    return call('POST', f'/api/teach/assignments/{a}/sandbox', tok=tok)


def live(tok, a):
    return call('GET', f'/api/teach/assignments/{a}/live', tok=tok)


def wait_sim(tok, a, secs):
    """等仿真时间走 secs 秒（沙箱加速到 SPEED 倍）。"""
    s0 = live(tok, a)['stats'].get('t', 0)
    t_end = time.time() + secs / SPEED * 3 + 20
    while time.time() < t_end:
        time.sleep(0.5)
        st = live(tok, a)['stats']
        if st.get('t', 0) - s0 >= secs:
            return st
    return live(tok, a)['stats']


SYMPTOM = {'gap_dirty': lambda d: d.get('labels_wasted', 0) > 0, 'product_eye_loose': lambda d: d.get('labels_wasted', 0) > 0,
           'feed_wire': lambda d: (d.get('bins', {}).get('R_NG', {}).get('n', 0) or 0) > 0,
           'roll_out': lambda d: (d.get('bins', {}).get('R_NG', {}).get('n', 0) or 0) > 0,
           'drive_slip': lambda d: d.get('labels_wasted', 0) > 0, 'delay_param': lambda d: d.get('labels_wasted', 0) > 0}
# wo_water_01 (VF_WO=wo_water_01): pressure oscillates / stays low / drive limited
_W = lambda d: (d.get('water') or {}).get('PU1') or {}          # noqa: E731
SYMPTOM.update({'pid_gain': lambda d: _W(d).get('p', 9) < 3.3, 'ai_scale': lambda d: _W(d).get('p', 9) < 3.2,
                'tx_offset': lambda d: _W(d).get('p', 9) < 3.3, 'tx_damping': lambda d: (_W(d).get('p_max') or 0) - (_W(d).get('p_min') or 0) > 0.6,
                'vfd_ref': lambda d: _W(d).get('p', 9) < 1.0, 'vfd_fmax': lambda d: _W(d).get('p', 9) < 3.6})


def play(tok, a, path, pid, plc):
    """按标准路径操作。"""
    out = {}
    for st in path:
        do = st['do']
        if do == 'observe':
            call('POST', f'/api/teach/assignments/{a}/wo/observe', {'target': st.get('target'), 'what': st.get('what')}, tok=tok)
        elif do == 'diagnose':
            out['diag'] = call('POST', f'/api/teach/assignments/{a}/wo/diagnose', {'target': st['target'], 'cause': st['cause']}, tok=tok)
        elif do == 'power':
            call('POST', f'/api/teach/assignments/{a}/wo/power', {'on': st['on']}, tok=tok)
        elif do == 'tag':
            call('POST', f'/api/teach/assignments/{a}/wo/tag', {'on': st['on']}, tok=tok)
        elif do == 'verify_dead':
            call('POST', f'/api/teach/assignments/{a}/wo/verify_dead', tok=tok)
        elif do == 'fix':
            out['fix'] = call('POST', f'/api/teach/assignments/{a}/wo/fix', {'target': st['target'], 'action': st['action']}, tok=tok)
        elif do == 'edit_program':
            prog = call('GET', f'/api/p/{pid}/cells/{plc}/program', tok=tok)
            prog = prog.get('program', prog)
            assert st['find'] in prog['source'], 'defect not in program'
            prog['source'] = prog['source'].replace(st['find'], st['replace'])
            out['dl'] = call('POST', f'/api/p/{pid}/cells/{plc}/program/download', {'program': prog}, tok=tok)
        elif do == 'edit_project':                       # multi-block project: replace in the block that holds the defect
            pj = call('GET', f'/api/p/{pid}/cells/{plc}/project', tok=tok)['project']
            blk = next(b for b in pj['blocks'] if isinstance(b.get('source'), str) and st['find'] in b['source'])
            blk['source'] = blk['source'].replace(st['find'], st['replace'])
            out['dl'] = call('POST', f'/api/p/{pid}/cells/{plc}/project/download', {'project': pj, 'cold': bool(st.get('cold'))}, tok=tok)
        elif do == 'drive_param':                        # the drive's own parameter list (same rules as its keypad)
            try:
                out['drive'], good = call('POST', f'/api/p/{pid}/cells/CELL1/drive/param', {'comp': st['comp'], 'id': st['id'], 'value': st['value']}, tok=tok), True
            except urllib.error.HTTPError as e:
                out['drive'], good = {'HTTP': e.code, 'body': e.read().decode('utf-8', 'replace')[:200]}, False
            ok(f"drive parameter {st['id']} = {st['value']} accepted", good, '' if good else out['drive'])
        elif do == 'press':
            call('POST', f'/api/p/{pid}/cells/CELL1/panel', {'comp': st['comp'], 'action': 'press'}, tok=tok)
        elif do == 'wait':                               # let the plant settle (a drive ramping down, a fault lamp going out)
            wait_sim(tok, a, st.get('seconds', 2))
        elif do == 'test':
            time.sleep(0.3)
            call('POST', f'/api/teach/assignments/{a}/wo/test', {'phase': 'start'}, tok=tok)
            wait_sim(tok, a, st.get('seconds', 60) + 1)
            out['test'] = call('POST', f'/api/teach/assignments/{a}/wo/test', {'phase': 'end'}, tok=tok)
        elif do == 'record':
            call('POST', f'/api/teach/assignments/{a}/wo/record', {k: st[k] for k in ('phenomenon', 'cause', 'action', 'prevention')}, tok=tok)
        elif do == 'submit':
            out['submit'] = call('POST', f'/api/teach/assignments/{a}/wo/submit', tok=tok)
    return out


# ---------------- 每个变体：现象出现 + 标准路径满分（老师试做，指定变体） ----------------
src = None
for p in [os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'vfactory', 'teach', 'workorders', f'{WO}.json')]:
    if os.path.exists(p):
        src = json.load(open(p, encoding='utf-8'))
variants = [v['id'] for v in (src or {}).get('variants') or []]
only = os.environ.get('VF_WO_VARIANTS')
if only:
    variants = [v for v in variants if v in only.split(',')]
for vid in variants:
    v = next(x for x in src['variants'] if x['id'] == vid)
    d = call('POST', f'/api/teach/assignments/{aid}/wo/accept', {'restart': True, 'variant': vid}, tok=T)
    sb = sandbox(T, aid)
    pid, plc = sb['pid'], (sb.get('plc_block') or {}).get('id') or 'PLC1'
    call('POST', f'/api/p/{pid}/sim', {'speed': SPEED}, tok=T)
    ok(f'[{vid}] 接单：PLC 在运行、线开着', live(T, aid).get('plc') == 'RUN' and d['run']['status'] == 'active', live(T, aid).get('plc'))
    st = wait_sim(T, aid, 55)
    ok(f'[{vid}] 故障现象出现', SYMPTOM[vid](st), {k: st.get(k) for k in ('labels_wasted', 'bins', 'sorted_wrong', 'water') if k in st})
    out = play(T, aid, v['path'], pid, plc)
    ok(f'[{vid}] 判断正确', (out.get('diag') or {}).get('ok') is True, out.get('diag'))
    if 'fix' in out:
        ok(f'[{vid}] 处理排除故障、没有安全违规', out['fix'].get('effect') == 'fixed' and not out['fix'].get('vetoes'), out['fix'])
    if 'dl' in out:
        ok(f'[{vid}] 改好的程序下载成功', out['dl'].get('ok', True) is not False, str(out['dl'])[:200])
    ok(f'[{vid}] 试车合格', (out.get('test') or {}).get('ok'), out.get('test'))
    r = (out.get('submit') or {}).get('run') or {}
    res_ = r.get('result') or {}
    ok(f'[{vid}] 标准路径满分', res_.get('score') == res_.get('max') == 100, [(x['key'], x['got'], x['text']) for x in res_.get('details') or []])
    rp = call('GET', f"/api/teach/wo/runs/{r.get('id')}/replay", tok=T)
    ok(f'[{vid}] 回放：时间轴 + 标准答案', len(rp['steps']) >= len([x for x in v['path'] if x['do'] != 'wait']) and rp['answer']['target'] == (v.get('answer') or {}).get('target'),
       len(rp['steps']))

# ---------------- 学员：防泄露、★、判错扣分 ----------------
s1 = S['wo_s1']
d = call('POST', f'/api/teach/assignments/{aid}/wo/accept', tok=s1)
ok('学员接单', d['run']['status'] == 'active' and 'variant' not in d, d['run']['attempt'])
sb = sandbox(s1, aid)
pid = sb['pid']
ok('工单中学员拿不到故障列表', code('GET', f'/api/p/{pid}/cells/CELL1/faults', tok=s1) == 403)
ok('工单中学员不能用程序讲解', code('GET', f'/api/p/{pid}/cells/{(sb.get("plc_block") or {}).get("id") or "PLC1"}/explain', tok=s1) == 403)
cv = call('GET', f'/api/p/{pid}/coach', tok=s1)
leak = [e for e in cv.get('entries') or [] if e.get('k') in ('check', 'diag', 'info', 'trial') or (e.get('k') == 'alarm' and 'comp' in e) or '故障：' in (e.get('msg') or '')]
ok('工单中运行日志能看，但没有故障、检查表、诊断和提示；演示不能用',
   'checklist' not in cv and cv.get('diag') is None and not leak and code('POST', f'/api/p/{pid}/coach/trial', {}, tok=s1) == 403, leak[:3])
ok('工单中 AI 助教关闭', code('GET', '/api/tutor/hint', tok=s1) == 403)
ok('工单中不能恢复初始程序', code('POST', f'/api/p/{pid}/cells/{(sb.get("plc_block") or {}).get("id") or "PLC1"}/plc', {'action': 'reset_program'}, tok=s1) == 403)
wrong = call('POST', f'/api/teach/assignments/{aid}/wo/diagnose', {'target': 'E1', 'cause': 'mech_jam'}, tok=s1)
ok('判错有提示', wrong['ok'] is False and wrong['msg'], wrong)
fx = call('POST', f'/api/teach/assignments/{aid}/wo/fix', {'target': 'S_FILL', 'action': 'replace'}, tok=s1)
ok('没断电就动手：★ 带电作业', any('★' in x for x in fx['vetoes']), fx)
call('POST', f'/api/teach/assignments/{aid}/wo/record', {'phenomenon': '贴标不正常', 'cause': '不清楚', 'action': '换了传感器', 'prevention': '无'}, tok=s1)
sub = call('POST', f'/api/teach/assignments/{aid}/wo/submit', tok=s1)
rr = sub['run']['result']
ok('乱修：判断 0 分、处理 0 分、安全扣分、总分低', rr['score'] < 40 and rr['details'][0]['got'] == 0 and rr['vetoes'], (rr['score'], rr['vetoes']))
ok('交单后能看到标准答案', sub['run'].get('answer', {}).get('target'), sub['run'].get('answer'))
ok('交单后工单不再锁接口', code('GET', f'/api/p/{pid}/cells/CELL1/faults', tok=s1) == 200)
rp = call('GET', f"/api/teach/wo/runs/{sub['run']['id']}/replay", tok=s1)
ok('学员能回放自己交过的', len(rp['steps']) >= 4)
ok('别的学员不能看这次回放', code('GET', f"/api/teach/wo/runs/{sub['run']['id']}/replay", tok=S['wo_s2']) == 403)

# 考试模式：★ 整单 0 分；判断只记录不告诉对错
s2 = S['wo_s2']
call('POST', f'/api/teach/assignments/{aid_x}/wo/accept', tok=s2)
dg = call('POST', f'/api/teach/assignments/{aid_x}/wo/diagnose', {'target': 'LB1', 'cause': 'drive_slow'}, tok=s2)
ok('考试模式判断不告诉对错', dg['ok'] is None, dg)
call('POST', f'/api/teach/assignments/{aid_x}/wo/fix', {'target': 'LB1', 'action': 'repair'}, tok=s2)
sub = call('POST', f'/api/teach/assignments/{aid_x}/wo/submit', tok=s2)
ok('考试模式 ★ 否决：整单 0 分', sub['run']['result']['score'] == 0 and sub['run']['result']['veto_fail'], sub['run']['result']['vetoes'])

runs = call('GET', f'/api/teach/assignments/{aid}/wo/runs', tok=T)
ok('老师看全班工单进度', {r['username'] for r in runs['rows']} >= set(studs) and any(r.get('status') == 'submitted' for r in runs['rows']),
   [(r['username'], r.get('status'), r.get('score')) for r in runs['rows']])
gb = call('GET', f'/api/teach/assignments/{aid}/progress', tok=T)
ok('工单成绩进教学控制台', any(r.get('best') is not None for r in gb['rows']), [(r['username'], r.get('best')) for r in gb['rows']])

n_ok = sum(1 for _, c in res if c)
print(f'\n{n_ok}/{len(res)} 通过')
sys.exit(0 if n_ok == len(res) else 1)
