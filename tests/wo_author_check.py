"""7.0 T7 表单式工单编辑器接口测试（先启动 serve，VF_URL 指向它；不要指向正在用的 8800）：
    python tests/wo_author_check.py
覆盖：编辑器选项和场景信息（每个点能设哪些故障、试车统计、参考程序）；新建 / 保存 / 标准路径自动生成；表单校验；
自动检查（无故障试车合格 → 设故障有现象 → 标准处理后试车合格 → 标准路径满分）；存入工单库后发布向导能选；
别的老师只能复制不能改；学员做过的变体不能删；在用的工单不能删；英文界面；
最后把编出来的工单发给班级，老师按自动生成的标准路径真的走一遍（HTTP），每个变体都要满分。
"""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import i18n_pin  # noqa: E402,F401
import csv
import io
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request

sys.stdout.reconfigure(encoding='utf-8')
B = os.environ.get('VF_URL', 'http://127.0.0.1:8800')
SPEED = float(os.environ.get('VF_WO_SPEED', 10))
res = []
STAMP = time.strftime('%m%d%H%M%S')
CJK = re.compile(r'[一-鿿]')


def call(method, url, body=None, tok='', timeout=300, lang=None):
    h = {'Content-Type': 'application/json', **({'Authorization': 'Bearer ' + tok} if tok else {})}
    if lang:
        h['X-Lang'] = lang
    r = urllib.request.Request(B + url, method=method, data=json.dumps(body).encode() if body is not None else None, headers=h)
    with urllib.request.urlopen(r, timeout=timeout) as f:
        d = f.read()
        return json.loads(d) if d else None


def code(method, url, body=None, tok=''):
    try:
        call(method, url, body, tok)
        return 200
    except urllib.error.HTTPError as e:
        return e.code


def err(method, url, body=None, tok=''):
    try:
        call(method, url, body, tok)
        return 200, ''
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read()).get('detail', '')
        except Exception:
            return e.code, ''


def ok(name, cond, detail=''):
    res.append((name, bool(cond)))
    print(('PASS ' if cond else 'FAIL ') + name, str(detail)[:300], flush=True)


def login(u, pw='honey123'):
    return call('POST', '/api/login', {'username': u, 'password': pw})['token']


A = login('admin')
users = {u['username'] for u in call('GET', '/api/admin/users', tok=A)['users']}
for un, nm in (('wa_teacher', '编单老师'), ('wa_teacher2', '隔壁老师')):
    if un not in users:
        call('POST', '/api/admin/users', {'username': un, 'name': nm, 'role': 'teacher', 'password': 'teach123'}, tok=A)
T = login('wa_teacher', 'teach123')
T2 = login('wa_teacher2', 'teach123')
cid = call('POST', '/api/teach/classes', {'name': f'编单班 {STAMP}', 'descr': ''}, tok=T)['id']
buf = io.StringIO()
cw = csv.writer(buf)
cw.writerow(['学号', '姓名', '密码'])
cw.writerow(['wa_s1', 'wa_s1', 'stu123'])
call('POST', f'/api/teach/classes/{cid}/roster', {'csv': buf.getvalue(), 'default_password': 'stu123'}, tok=T)
S1 = login('wa_s1', 'stu123')

# ---------------- 编辑器选项、场景信息 ----------------
m = call('GET', '/api/teach/wo-author/meta', tok=T)
ok('编辑器选项：场景、原因、处理、每种故障的处理、关键词建议',
   any(s['id'] == 's16_food_line' for s in m['scenes']) and len(m['causes']) >= 10 and m['fixes'].get('sensor_stuck_off', {}).get('clean') == 1.0
   and m['kw']['action'].get('clean') and m['cause_of_kind'].get('actuator_jam') == 'mech_jam', [s['id'] for s in m['scenes']][:6])
ok('学员不能用工单编辑器', code('GET', '/api/teach/wo-author/meta', tok=S1) == 403 and code('GET', '/api/teach/wo-author', tok=S1) == 403)
sc = call('GET', '/api/teach/wo-author/scenes/s16_food_line', tok=T)
tg = {t['id']: t for t in sc['targets']}
ok('场景信息：部件能设的故障、输入点 5 种（含感应距离）、输出点断线或线圈烧坏、PLC 程序',
   'consumable_out' in tg['LB1']['faults'] and len(tg['LB1_GAP']['faults']) == 5 and 'sensor_gap' in tg['LB1_GAP']['faults'] and tg['LB1_FEED']['faults'] == ['wire_break', 'coil_open']
   and tg['PLC']['kind'] == 'program', (tg['LB1']['faults'], tg['LB1_GAP']['faults'], tg['LB1_FEED']['faults']))
st = {s['key']: s['value'] for s in sc['stats']}
ok('场景信息：试车统计（无故障 60 秒）和默认验收条件、参考程序', st.get('bins.R_OK.ok', 0) > 0 and sc['defaults']['good'] == 'bins.R_OK.ok'
   and 'labels_wasted' in sc['defaults']['zero'] and 'PT := T#950MS' in sc['program'], (st.get('bins.R_OK.ok'), sc['defaults']))
ok('不能做工单的场景 404', code('GET', '/api/teach/wo-author/scenes/nope_scene', tok=T) == 404)

# ---------------- 新建、保存、标准路径 ----------------
wid = call('POST', '/api/teach/wo-author', {}, tok=T)['id']
d = call('GET', f'/api/teach/wo-author/{wid}', tok=T)
ok('新建：默认场景和验收条件，问题清单提示写现象、加变体',
   d['wo']['scene'] == 's16_food_line' and d['wo']['verify']['good'] == 'bins.R_OK.ok' and d['status'] == 'draft'
   and {x['where'] for x in d['issues']} >= {'base'} and len(d['issues']) >= 2, [x['msg'] for x in d['issues']])

REC = lambda ph, ca, ac, pv: {'phenomenon': ph, 'cause': ca, 'action': ac, 'prevention': pv}  # noqa: E731
WO = {'title': f'灌装线综合排故 {STAMP}', 'scene': 's16_food_line', 'level': 3, 'minutes': 40, 'skills': ['传感器', '机械维修'],
      'report': {'from': '包装线 夜班', 'time': '21:10', 'text': '线上合格品越来越少，剔除筐里的瓶子变多了，麻烦过来看看。'},
      'verify': dict(sc['defaults']),
      'variants': [
          {'id': 'gap', 'title': '标签电眼脏', 'weight': 1, 'inject': [{'cat': 'part', 'target': 'LB1_GAP', 'fault': 'sensor_stuck_off'}],
           'answer': {'cause': 'sensor_dirty'}, 'record': {'cause': ['电眼', '脏'], 'action': ['清洁', '擦']}, 'note': '在线监控：LB1_GAP 一直是 0',
           'std_record': REC('出标不停，标签掉地上', '标签电眼镜头脏污', '断电挂牌后清洁电眼镜头', '每班点检擦拭电眼')},
          {'id': 'cap', 'title': '旋盖头卡死', 'weight': 2, 'inject': [{'cat': 'part', 'target': 'CP1', 'fault': 'actuator_jam'}],
           'answer': {'cause': 'mech_jam'}, 'record': {'cause': ['卡'], 'action': ['维修', '清理']},
           'std_record': REC('旋盖工位不动作，瓶子堵在旋盖前', '旋盖头机械卡死', '断电挂牌后维修旋盖头、清理卡阻', '定期润滑保养旋盖头')},
          {'id': 'dly', 'title': '贴标延时被改', 'weight': 1,
           'inject': [{'cat': 'program', 'kind': 'prog_param', 'find': 'PT := T#950MS', 'replace': 'PT := T#1700MS'}],
           'answer': {'cause': 'prog_param'}, 'record': {'cause': ['延时', '定时器'], 'action': ['程序', '改回']},
           'std_record': REC('标签出来时瓶子已经过去了', '贴标延时定时器设定值被改大', '把延时改回 950 毫秒并下载程序', '程序改动要审批并备份')},
      ]}
r = call('PUT', f'/api/teach/wo-author/{wid}', {'wo': WO}, tok=T)
vs = {v['id']: v for v in r['wo']['variants']}
ok('保存：表单没有问题', r['issues'] == [], r['issues'])
ok('标准路径自动生成：部件故障 = 看 → 判断 → 断电挂牌验电 → 处理 → 摘牌送电 → 启动 → 试车 → 记录 → 交单',
   [s['do'] for s in vs['gap']['path']] == ['observe', 'diagnose', 'power', 'tag', 'verify_dead', 'fix', 'tag', 'power', 'press', 'test', 'record', 'submit']
   and vs['gap']['path'][5] == {'do': 'fix', 'target': 'LB1_GAP', 'action': 'clean'} and vs['gap']['path'][0]['what'] == 'io'
   and vs['cap']['path'][5]['action'] == 'repair', [s['do'] for s in vs['gap']['path']])
ok('标准路径：程序缺陷 = 看程序 → 判断 → 改回并下载 → 启动 → 试车', [s['do'] for s in vs['dly']['path']] == ['observe', 'diagnose', 'edit_program', 'press', 'test', 'record', 'submit']
   and vs['dly']['path'][2]['find'] == 'PT := T#1700MS' and vs['dly']['path'][2]['replace'] == 'PT := T#950MS' and vs['dly']['path'][0]['what'] == 'program',
   vs['dly']['path'][:3])

# ---------------- 表单校验 ----------------
bad = json.loads(json.dumps(WO))
bad['variants'] = [
    {'id': 'b1', 'title': 'x', 'inject': [{'cat': 'part', 'target': 'LB1_GAP', 'fault': 'consumable_out'}], 'answer': {'cause': 'supply_out'},
     'record': {'cause': ['a'], 'action': ['b']}, 'std_record': REC('现象写好了', '原因写好了', '处理写好了', '预防写好了')},
    {'id': 'b2', 'title': 'y', 'inject': [{'cat': 'program', 'find': 'NOT_IN_PROGRAM', 'replace': 'X'}], 'answer': {'cause': 'prog_param'},
     'record': {'cause': ['参数'], 'action': ['程序']}, 'std_record': REC('现象写好了', '参数被改了', '改回程序', '加强管理')},
    {'id': 'b3', 'title': 'z', 'inject': [{'cat': 'part', 'target': 'S_LB', 'fault': 'sensor_flicker'}], 'answer': {'cause': 'sensor_dirty'},
     'record': {'cause': ['电眼'], 'action': ['调整']}, 'std_record': REC('没瓶也出标', '电眼松动', '断电后调整电眼并紧固', '加防松垫片')},
    {'id': 'b4', 'title': 'w', 'weight': 0, 'inject': [{'cat': 'part', 'target': 'NOPE', 'fault': 'wire_break'}], 'answer': {'cause': 'wire_open'},
     'record': {}, 'std_record': {}},
]
bid = call('POST', '/api/teach/wo-author', {}, tok=T)['id']
iss = call('PUT', f'/api/teach/wo-author/{bid}', {'wo': bad}, tok=T)['issues']
by = {}
for x in iss:
    by.setdefault(x['where'], []).append(x)
ok('校验：部件不能设的故障、标准记录没写到关键词', any('不能设' in x['msg'] for x in by.get('b1', [])) and any('关键词' in x['msg'] for x in by.get('b1', [])),
   [x['msg'] for x in by.get('b1', [])])
ok('校验：程序缺陷原文不在参考程序里', any('找不到' in x['msg'] for x in by.get('b2', [])), by.get('b2'))
ok('校验：原因和故障对不上只是提醒', by.get('b3') and all(x['level'] == 'warn' for x in by['b3']) and '对不上' in by['b3'][0]['msg'], by.get('b3'))
ok('校验：没有的故障点、关键词和标准记录没写', any('没有' in x['msg'] for x in by.get('b4', [])) and any('四栏' in x['msg'] for x in by.get('b4', [])), by.get('b4'))
iss_en = call('PUT', f'/api/teach/wo-author/{bid}', {'wo': bad}, tok=T, lang='en')['issues']
ok('英文界面：校验信息是英文', iss_en and not any(CJK.search(x['msg'].replace('LB1_GAP', '')) for x in iss_en if x['where'] != 'b1'),
   [x['msg'] for x in iss_en][:3])
ck = call('POST', f'/api/teach/wo-author/{bid}/check', tok=T)
ok('有问题的工单自动检查不过、不能存进工单库', ck['ok'] is False and call('POST', f'/api/teach/wo-author/{bid}/publish', tok=T)['ok'] is False)

# ---------------- 自动检查 ----------------
t0 = time.time()
ck = call('POST', f'/api/teach/wo-author/{wid}/check', tok=T)
el = time.time() - t0
items = {v['id']: {i['key']: i for i in v['items']} for v in ck['variants']}
ok('自动检查：无故障时试车合格', ck['baseline']['ok'], ck['baseline'])
ok('自动检查：每个变体设上故障后有现象', all(items[v]['symptom']['level'] == 'ok' for v in ('gap', 'cap', 'dly')),
   {v: items[v]['symptom']['msg'] for v in items})
ok('自动检查：每个变体按标准处理后试车合格', all(items[v]['fixed']['ok'] for v in ('gap', 'cap', 'dly')), {v: items[v]['fixed']['msg'] for v in items})
ok('自动检查：每个变体标准路径按评分规则满分', all(items[v]['score']['ok'] and '100 / 100' in items[v]['score']['msg'] for v in ('gap', 'cap', 'dly')),
   {v: items[v]['score']['msg'] for v in items})
ok(f'自动检查全过，{el:.1f} 秒内出结果', ck['ok'] and el < 60, el)
w2 = json.loads(json.dumps(WO))
w2['verify']['min_ok'] = 999
call('PUT', f'/api/teach/wo-author/{wid}', {'wo': w2}, tok=T)
ck2 = call('POST', f'/api/teach/wo-author/{wid}/check', tok=T)
ok('验收条件不合理（无故障也不合格）时检查不过', not ck2['ok'] and not ck2['baseline']['ok'] and '999' in ck2['baseline']['msg'], ck2['baseline'])
call('PUT', f'/api/teach/wo-author/{wid}', {'wo': WO}, tok=T)

# ---------------- 存入工单库 ----------------
lst = call('GET', '/api/teach/workorders', tok=T)['workorders']
ok('存入工单库前发布向导里没有它', not any(w['id'] == wid for w in lst))
pb = call('POST', f'/api/teach/wo-author/{wid}/publish', tok=T)
lst = {w['id']: w for w in call('GET', '/api/teach/workorders', tok=T)['workorders']}
ok('存入工单库后发布向导里能选（标"自编"、是我的）', pb['ok'] and wid in lst and lst[wid]['authored'] and lst[wid]['mine'] and lst[wid]['variants'] == 3,
   lst.get(wid))
ok('编辑器列表：状态"已存入工单库"', next(x for x in call('GET', '/api/teach/wo-author', tok=T)['mine'] if x['id'] == wid)['status'] == 'published')
l2 = {w['id']: w for w in call('GET', '/api/teach/workorders', tok=T2)['workorders']}
ok('同单位别的老师能看到、不是他的', wid in l2 and not l2[wid]['mine'])
ok('别的老师不能打开、改、删、存', code('GET', f'/api/teach/wo-author/{wid}', tok=T2) == 403 and code('PUT', f'/api/teach/wo-author/{wid}', {'wo': WO}, tok=T2) == 403
   and code('DELETE', f'/api/teach/wo-author/{wid}', tok=T2) == 403 and code('POST', f'/api/teach/wo-author/{wid}/publish', tok=T2) == 403)
cp = call('POST', '/api/teach/wo-author', {'copy': wid}, tok=T2)['id']
cd = call('GET', f'/api/teach/wo-author/{cp}', tok=T2)['wo']
ok('别的老师可以复制一份来改（标准记录、排查要点一起带过来）', cd['title'].endswith('（副本）') and len(cd['variants']) == 3
   and cd['variants'][0]['std_record']['cause'] == WO['variants'][0]['std_record']['cause'] and cd['variants'][0]['note'], cd['title'])
bi = call('POST', '/api/teach/wo-author', {'copy': 'wo_label_01'}, tok=T2)['id']
bd = call('GET', f'/api/teach/wo-author/{bi}', tok=T2)
ok('复制内置工单：6 个变体、标准记录从标准路径取回、表单没有问题', len(bd['wo']['variants']) == 6 and not [x for x in bd['issues'] if x['level'] == 'error']
   and all(v['std_record']['cause'] for v in bd['wo']['variants']), [x['msg'] for x in bd['issues']][:3])
w3 = json.loads(json.dumps(WO))
w3['title'] += '（改）'
call('PUT', f'/api/teach/wo-author/{wid}', {'wo': w3}, tok=T)
ok('改过以后状态变成"改过，还没重新存入"', call('GET', f'/api/teach/wo-author/{wid}', tok=T)['status'] == 'changed')
call('PUT', f'/api/teach/wo-author/{wid}', {'wo': WO}, tok=T)
ok('改回原样状态回到"已存入"', call('GET', f'/api/teach/wo-author/{wid}', tok=T)['status'] == 'published')

# ---------------- 发给班级，按自动生成的标准路径真的走一遍 ----------------
aid = call('POST', '/api/teach/workorders/publish', {'class_id': cid, 'wo': wid, 'mode': 'practice'}, tok=T)['id']
ok('编出来的工单能发给班级', aid)
ok('不存在的工单发不出去', code('POST', '/api/teach/workorders/publish', {'class_id': cid, 'wo': 'u_nope', 'mode': 'practice'}, tok=T) == 404)


def live(tok, a):
    return call('GET', f'/api/teach/assignments/{a}/live', tok=tok)


def wait_sim(tok, a, secs):
    s0 = live(tok, a)['stats'].get('t', 0)
    t_end = time.time() + secs / SPEED * 3 + 20
    while time.time() < t_end:
        time.sleep(0.5)
        s = live(tok, a)['stats']
        if s.get('t', 0) - s0 >= secs:
            return s
    return live(tok, a)['stats']


def play(tok, a, path, pid, plc):
    out = {}
    for s in path:
        do = s['do']
        if do == 'observe':
            call('POST', f'/api/teach/assignments/{a}/wo/observe', {'target': s.get('target'), 'what': s.get('what')}, tok=tok)
        elif do == 'diagnose':
            out['diag'] = call('POST', f'/api/teach/assignments/{a}/wo/diagnose', {'target': s['target'], 'cause': s['cause']}, tok=tok)
        elif do == 'power':
            call('POST', f'/api/teach/assignments/{a}/wo/power', {'on': s['on']}, tok=tok)
        elif do == 'tag':
            call('POST', f'/api/teach/assignments/{a}/wo/tag', {'on': s['on']}, tok=tok)
        elif do == 'verify_dead':
            call('POST', f'/api/teach/assignments/{a}/wo/verify_dead', tok=tok)
        elif do == 'fix':
            out['fix'] = call('POST', f'/api/teach/assignments/{a}/wo/fix', {'target': s['target'], 'action': s['action']}, tok=tok)
        elif do == 'edit_program':
            prog = call('GET', f'/api/p/{pid}/cells/{plc}/program', tok=tok)
            prog = prog.get('program', prog)
            assert s['find'] in prog['source'], 'defect not in program'
            prog['source'] = prog['source'].replace(s['find'], s['replace'])
            out['dl'] = call('POST', f'/api/p/{pid}/cells/{plc}/program/download', {'program': prog}, tok=tok)
        elif do == 'press':
            call('POST', f'/api/p/{pid}/cells/CELL1/panel', {'comp': s['comp'], 'action': 'press'}, tok=tok)
        elif do == 'test':
            time.sleep(0.3)
            call('POST', f'/api/teach/assignments/{a}/wo/test', {'phase': 'start'}, tok=tok)
            wait_sim(tok, a, s.get('seconds', 60) + 1)
            out['test'] = call('POST', f'/api/teach/assignments/{a}/wo/test', {'phase': 'end'}, tok=tok)
        elif do == 'record':
            call('POST', f'/api/teach/assignments/{a}/wo/record', {k: s[k] for k in ('phenomenon', 'cause', 'action', 'prevention')}, tok=tok)
        elif do == 'submit':
            out['submit'] = call('POST', f'/api/teach/assignments/{a}/wo/submit', tok=tok)
    return out


cur = call('GET', f'/api/teach/wo-author/{wid}', tok=T)['wo']
for v in cur['variants']:
    vid = v['id']
    dd = call('POST', f'/api/teach/assignments/{aid}/wo/accept', {'restart': True, 'variant': vid}, tok=T)
    sb = call('POST', f'/api/teach/assignments/{aid}/sandbox', tok=T)
    pid, plc = sb['pid'], (sb.get('plc_block') or {}).get('id') or 'PLC1'
    call('POST', f'/api/p/{pid}/sim', {'speed': SPEED}, tok=T)
    ok(f'[{vid}] 接单：抽到指定变体、线在跑', dd['run']['status'] == 'active' and live(T, aid).get('plc') == 'RUN', live(T, aid).get('plc'))
    wait_sim(T, aid, 55)
    out = play(T, aid, v['path'], pid, plc)
    rr = ((out.get('submit') or {}).get('run') or {}).get('result') or {}
    ok(f'[{vid}] 按自动生成的标准路径：判断对、试车合格、满分',
       (out.get('diag') or {}).get('ok') is True and (out.get('test') or {}).get('ok') and rr.get('score') == rr.get('max') == 100,
       [(x['key'], x['got'], x['text']) for x in rr.get('details') or []] or out.get('test'))

# ---------------- 做过的变体不能删、在用的工单不能删 ----------------
g = call('GET', f'/api/teach/wo-author/{wid}', tok=T)
ok('编辑器知道哪些变体学员做过、几个作业在用', set(g['done_variants']) >= {'gap', 'cap', 'dly'} and g['used'] == 1, (g['done_variants'], g['used']))
w4 = json.loads(json.dumps(WO))
w4['variants'] = [v for v in w4['variants'] if v['id'] != 'cap']
call('PUT', f'/api/teach/wo-author/{wid}', {'wo': w4}, tok=T)
c4, msg4 = err('POST', f'/api/teach/wo-author/{wid}/publish', tok=T)
ok('做过的变体删掉后不能再存进工单库', c4 == 400 and 'cap' in msg4, msg4)
w5 = json.loads(json.dumps(WO))
w5['variants'][1]['weight'] = 0
call('PUT', f'/api/teach/wo-author/{wid}', {'wo': w5}, tok=T)
pb5 = call('POST', f'/api/teach/wo-author/{wid}/publish', tok=T)
lst = {w['id']: w for w in call('GET', '/api/teach/workorders', tok=T)['workorders']}
ok('权重改成 0 可以存（不会再抽到它）', pb5['ok'] and lst[wid]['variants'] == 3)
c6, msg6 = err('DELETE', f'/api/teach/wo-author/{wid}', tok=T)
ok('有作业在用的工单不能删', c6 == 400 and '1' in msg6, msg6)
ok('没用过的可以删，删了列表里就没有', code('DELETE', f'/api/teach/wo-author/{cp}', tok=T2) == 200 and code('DELETE', f'/api/teach/wo-author/{bi}', tok=T2) == 200
   and code('DELETE', f'/api/teach/wo-author/{bid}', tok=T) == 200
   and not any(x['id'] in (cp, bi) for x in call('GET', '/api/teach/wo-author', tok=T2)['mine']))

# ---------------- 英文 ----------------
me = call('GET', '/api/teach/wo-author/meta', tok=T, lang='en')
se = call('GET', '/api/teach/wo-author/scenes/s16_food_line', tok=T, lang='en')
ok('英文界面：原因、处理、故障名、统计项是英文', not any(CJK.search(c['label']) for c in me['causes']) and not any(CJK.search(a['label']) for a in me['actions'])
   and not any(CJK.search(v) for v in me['faults'].values()) and not any(CJK.search(s['label']) for s in se['stats']),
   [c['label'] for c in me['causes']][:3])
cke = call('POST', f'/api/teach/wo-author/{wid}/check', tok=T, lang='en')
ok('英文界面：自动检查结果是英文', cke['ok'] and not CJK.search(cke['baseline']['msg']) and not any(CJK.search(i['msg']) for v in cke['variants'] for i in v['items']),
   cke['baseline']['msg'])

n_ok = sum(1 for _, c in res if c)
print(f'\n{n_ok}/{len(res)} passed')
sys.exit(0 if n_ok == len(res) else 1)
