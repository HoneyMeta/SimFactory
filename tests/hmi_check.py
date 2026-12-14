"""7.0 H: HMI format 2 (screens, screen changes, alarm table), the alarm runtime, the HMI tasks and their grader.

    python tests/hmi_check.py          offline (format, alarm engine, tasks scored with the reference and with wrong HMIs)
    python tests/hmi_check.py --api    also against a server (VF_URL, default http://127.0.0.1:8800): migration, save, alarm view, ack
"""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import i18n_pin  # noqa: E402,F401
import copy
import json
import os
import sys
import time
import urllib.error
import urllib.request

sys.stdout.reconfigure(encoding='utf-8')
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
os.environ.setdefault('VF_LANG', 'zh-CN')
from vfactory.control import scenes as SC  # noqa: E402
from vfactory.control import scoring  # noqa: E402
from vfactory.plc import hmi as H  # noqa: E402
from vfactory.plc import hmi_tasks as HT  # noqa: E402

res = []


def ok(name, cond, detail=''):
    res.append((name, bool(cond)))
    print(('PASS ' if cond else 'FAIL ') + name, str(detail)[:300], flush=True)


def err(fn):
    try:
        fn()
        return None
    except H.HmiError as e:
        return str(e)


# ---------------------------------------------------------------- format 2
v1 = {'id': 'p1', 'name': '老画面', 'cell': '_sandbox', 'size': [800, 480], 'widgets': [{'id': 'a', 'type': 'lamp', 'x': 0, 'y': 0, 'w': 50, 'h': 30, 'var': 'Q1'}]}
m = H.migrate(v1)
ok('6.x 单画面文档迁移成格式 2：一个起始画面 main，控件原样搬过去', m['version'] == 2 and m['start'] == 'main' and len(m['screens']) == 1
   and m['screens'][0]['widgets'] == v1['widgets'] and 'widgets' not in m and v1.get('widgets'), m)
ok('迁移不改原文档；格式 2 文档迁移后不变', 'screens' not in v1 and H.migrate(m) == m)
doc = HT.water_hmi()
n = H.normalize(doc, 'water')
ok('示范画面（恒压供水）规整后：3 个画面、3 条报警、起始画面 main', len(n['screens']) == 3 and len(n['alarms']) == 3 and n['start'] == 'main', n['start'])
ok('都能从起始画面走到、都能切回起始画面', H.reachable(n) == {'main', 'trend', 'alarms'} and H.returns_to_start(n) >= H.reachable(n))
bad = copy.deepcopy(doc)
bad['screens'][0]['widgets'][-1]['target'] = 'nowhere'
ok('切换按钮指向不存在的画面：报错', 'nowhere' in (err(lambda: H.normalize(bad, 'x')) or ''), err(lambda: H.normalize(bad, 'x')))
bad = copy.deepcopy(doc)
bad['screens'][1]['id'] = 'main'
ok('画面编号重复：报错', err(lambda: H.normalize(bad, 'x')))
bad = copy.deepcopy(doc)
bad['alarms'][0]['class'] = 'info'
ok('报警类别不对：报错', err(lambda: H.normalize(bad, 'x')))
bad = copy.deepcopy(doc)
bad['alarms'][1]['bit'] = 40
ok('位号超出 0–31：报错', err(lambda: H.normalize(bad, 'x')))
ok('不认识的控件类型：报错（和 6.x 同一句话）', '不认识的控件类型' in (err(lambda: H.normalize({'widgets': [{'type': 'rocket'}]}, 'x')) or ''))
iso = copy.deepcopy(doc)
iso['screens'].append({'id': 'lost', 'name': 'lost', 'widgets': []})
ok('孤岛画面：从起始画面走不到', 'lost' not in H.reachable(iso))
ok('nonstart = 走得到的、起始画面以外的画面', {s for s, _ in H.widgets(n, 'nonstart')} == {'trend', 'alarms'})

# ---------------------------------------------------------------- alarm bits
tags = [{'name': 'AlarmWord', 'addr': '%MW100'}, {'name': 'Flag', 'addr': '%M5.3'}]
ok('报警字位号 → 位地址（西门子字节顺序）：MW100 位 0 = M101.0，位 8 = M100.0，MD20 位 0 = M23.0',
   (H.canon_bit('AlarmWord', 0, tags), H.canon_bit('%MW100', 8), H.canon_bit('%MD20', 0), H.canon_bit('%M101.2', None), H.canon_bit('Flag', None, tags))
   == ('%M101.0', '%M100.0', '%M23.0', '%M101.2', '%M5.3'))
ok('位值：字的第 n 位', H.bit_value(0b101, 0) and not H.bit_value(0b101, 1) and H.bit_value(0b101, 2) and H.bit_value(True, None))

# ---------------------------------------------------------------- alarm engine
eng = H.AlarmEngine([{'id': 'A1', 'tag': 'W', 'bit': 0, 'class': 'alarm', 'text': '低压'}, {'id': 'W1', 'tag': 'W', 'bit': 1, 'class': 'warning', 'text': '高压'}])
val = {'W': 0}
rd = val.get
eng.update(rd, 1.0, '10:00:01')
ok('没有报警时列表是空的', eng.view()['active'] == [])
val['W'] = 0b11
eng.update(rd, 2.0, '10:00:02')
v = eng.view()
ok('报警和警告出现：状态 in、记下时间', {e['id']: (e['state'], e['t_in']) for e in v['active']} == {'A1': ('in', 2.0), 'W1': ('in', 2.0)} and v['unacked'] == 1, v)
ok('确认：报警变成已确认，警告不用确认', eng.ack(None, 3.0, '10:00:03') == 1 and eng.act['A1']['state'] == 'in_ack' and eng.act['A1']['t_ack'] == 3.0)
val['W'] = 0
eng.update(rd, 4.0, '10:00:04')
ok('已确认的报警消失、警告消失：都离开列表', eng.view()['active'] == [])
ok('历史：出现、确认、消失都有时间', [(h['id'], h['ev'], h['t']) for h in reversed(eng.view()['history'])]
   == [('A1', 'in', 2.0), ('W1', 'in', 2.0), ('A1', 'ack', 3.0), ('A1', 'out', 4.0), ('W1', 'out', 4.0)], eng.view()['history'])
val['W'] = 1
eng.update(rd, 5.0)
val['W'] = 0
eng.update(rd, 6.0)
ok('没确认就消失的报警：留在列表里（状态 out）等确认', eng.act['A1']['state'] == 'out' and eng.view()['unacked'] == 1)
eng.ack(['A1'], 7.0)
ok('确认以后离开列表', 'A1' not in eng.act)
val['W'] = 1
eng.update(rd, 8.0)
eng.update(rd, 9.0)
ok('一直在的报警不重复记', sum(1 for h in eng.hist if h['ev'] == 'in' and h['t'] >= 8) == 1)
eng.sync([{'id': 'W1', 'tag': 'W', 'bit': 1, 'class': 'warning', 'text': '高压'}])
ok('报警表改了：删掉的报警离开列表', 'A1' not in eng.act)

# ---------------------------------------------------------------- tasks
ids = HT.scene_ids()
ok('4 个触摸屏任务，场景库能取到（hmi_ 前缀）', ids == ['hmi_screens', 'hmi_alarms', 'hmi_operate', 'hmi_trend']
   and all(SC.get_scene(i)['id'] == i for i in ids))
sc0 = SC.get_scene('hmi_screens')
ok('任务起点：单元带一个空的作业画面，PLC 程序是给定的（多了 HMI_START / HMI_STOP）', sc0['cell']['hmi'][0]['id'] == 'task'
   and not sc0['cell']['hmi'][0]['screens'][0]['widgets'] and any(t['name'] == 'HMI_START' for t in sc0['plc']['program']['tags'])
   and 'HMI_START' in next(b['source'] for b in sc0['plc']['program']['blocks'] if b['number'] == 1))
from vfactory.teach import scenes as TS  # noqa: E402
ok('教学场景列表里有触摸屏任务', all(i in {s['id'] for s in TS.list_scenes()} for i in ids))


def score(sid, doc):
    sc = SC.get_scene(sid)
    p = HT.given_project()
    if doc is not None:
        p['hmi'] = doc
    return scoring.score_scene(sc, p)


t0 = time.time()
for sid in ids:
    r = scoring.score_scene(SC.get_scene(sid))
    ok(f'{sid} 参考画面满分', r['score'] == r['max'] == 100, [(d['key'], d['desc']) for d in r['details'] if not d['ok']] or r.get('error'))
    r = score(sid, HT.start_hmi())
    ok(f'{sid} 空画面 0 分', r['score'] == 0, (r['score'], [d['key'] for d in r['details'] if d['ok']]))
ok('4 个任务评分总耗时', time.time() - t0 < 120, f'{time.time() - t0:.1f}s')


def miss(sid, fn, keys, name):
    d = HT.water_hmi(hid='task')
    fn(d)
    r = score(sid, d)
    lost = {x['key'] for x in r['details'] if not x['ok']}
    ok(f'{sid} {name}：丢 {"、".join(keys)}', lost == set(keys), (r['score'], sorted(lost)))


def scr(d, sid):
    return H.screen(d, sid)['widgets']


miss('hmi_screens', lambda d: scr(d, 'trend').pop(), ['return_ok'], '趋势画面没有切回按钮')
miss('hmi_screens', lambda d: scr(d, 'main').pop(-2), ['screens_ok'], '主画面没有去趋势画面的按钮（孤岛）')
miss('hmi_screens', lambda d: scr(d, 'main')[1].update(unit=''), ['pv_ok'], '压力没写单位')
miss('hmi_screens', lambda d: scr(d, 'main')[7].update(var='START'), ['start_ok', 'stop_ok'], '启动按钮绑错变量（也就谈不上停）')
miss('hmi_alarms', lambda d: d['alarms'][1].update({'class': 'alarm'}), ['high_in', 'high_gone'], '高压做成了报警（要确认）')
miss('hmi_alarms', lambda d: d['alarms'][0].update(bit=8), ['low_in', 'low_ack', 'low_gone'], '低压位号写成 8（M100.0）')
miss('hmi_alarms', lambda d: scr(d, 'alarms')[1].update(ack=False), ['view_ok', 'low_ack', 'low_gone'], '报警视图没有确认按钮（低压报警确认不了，一直留在列表里）')
miss('hmi_alarms', lambda d: d['alarms'].pop(), ['drv_in'], '没有变频器故障报警')
miss('hmi_operate', lambda d: scr(d, 'main')[3].update(var='PV'), ['sp_ok'], '设定值输入绑到了 PV')
miss('hmi_operate', lambda d: scr(d, 'main')[4].update(max=100), ['bar_ok'], '频率棒图范围 0–100')
miss('hmi_operate', lambda d: scr(d, 'main')[5].update(var='LAMP_ALM'), ['lamp_ok'], '运行灯绑成报警灯')
miss('hmi_trend', lambda d: scr(d, 'trend')[1].update(vars=['PV']), ['trend_sp'], '趋势只画压力')
miss('hmi_trend', lambda d: scr(d, 'trend')[1].update(max=100), ['trend_range'], '趋势范围 0–100')
miss('hmi_trend', lambda d: scr(d, 'main')[2].update(unit=''), ['freq_ok'], '频率没写单位')

# s17 ships the water HMI
s17 = SC.get_scene('s17_water_supply')
hm = (s17['cell'].get('hmi') or [{}])[0]
ok('s17 单元自带恒压供水画面（格式 2：总览 / 趋势 / 报警，报警表 3 条）', hm.get('version') == 2 and len(hm.get('screens') or []) == 3
   and len(hm.get('alarms') or []) == 3, hm.get('id'))

# ---------------------------------------------------------------- API
if '--api' in sys.argv:
    B = os.environ.get('VF_URL', 'http://127.0.0.1:8800')
    TOK = ''

    def call(method, url, body=None):
        r = urllib.request.Request(B + url, method=method, data=json.dumps(body).encode() if body is not None else None,
                                   headers={'Content-Type': 'application/json', **({'Authorization': 'Bearer ' + TOK} if TOK else {})})
        with urllib.request.urlopen(r, timeout=60) as f:
            d = f.read()
            return json.loads(d) if d else None

    def code_of(method, url, body=None):
        try:
            call(method, url, body)
            return 200, ''
        except urllib.error.HTTPError as e:
            return e.code, (json.loads(e.read() or b'{}') or {}).get('detail')

    TOK = call('POST', '/api/login', {'username': 'admin', 'password': 'honey123'})['token']
    pid = call('GET', '/api/plants')['plants'][0]['id']
    P = f'/api/p/{pid}'
    S = P + '/cells/_sandbox'
    call('POST', S + '/plc', {'action': 'reset_program'})
    call('PUT', P + '/hmi/hmi_v1', v1)
    g = call('GET', P + '/hmi/hmi_v1')
    ok('API：6.x 文档保存后按格式 2 读出（另带起始画面的 widgets）', g.get('version') == 2 and len(g['screens']) == 1 and len(g['widgets']) == 1, g)
    d2 = {'name': '报警测试', 'cell': '_sandbox', 'start': 'main',
          'screens': [{'id': 'main', 'name': '主', 'widgets': [{'id': 'g', 'type': 'goto', 'x': 0, 'y': 0, 'w': 80, 'h': 30, 'target': 'al'}]},
                      {'id': 'al', 'name': '报警', 'widgets': [{'id': 'v', 'type': 'alarms', 'x': 0, 'y': 0, 'w': 300, 'h': 200, 'ack': True},
                                                               {'id': 'b', 'type': 'goto', 'x': 0, 'y': 210, 'w': 80, 'h': 30, 'target': 'main'}]}],
          'alarms': [{'id': 'A1', 'tag': '%MW60', 'bit': 0, 'class': 'alarm', 'text': '测试报警'},
                     {'id': 'W1', 'tag': '%M61.1', 'class': 'warning', 'text': '测试警告'}]}
    g = call('PUT', P + '/hmi/hmi_al', d2)
    ok('API：保存两个画面 + 报警表', len(g['screens']) == 2 and len(g['alarms']) == 2 and g['alarms'][1]['bit'] is None, g.get('alarms'))
    ok('API：画面列表里有画面数和控件数', next(h for h in call('GET', P + '/hmi')['items'] if h['id'] == 'hmi_al')['screens'] == 2)
    bad = copy.deepcopy(d2)
    bad['screens'][0]['widgets'][0]['target'] = 'zz'
    c, msg = code_of('PUT', P + '/hmi/hmi_x', bad)
    ok('API：切换按钮目标不存在 → 400', c == 400 and 'zz' in (msg or ''), (c, msg))
    call('POST', S + '/plc', {'action': 'write', 'name': '%MW60', 'value': 0})
    call('POST', S + '/plc', {'action': 'write', 'name': '%M61.1', 'value': False})
    v = call('GET', P + '/hmi/hmi_al/alarms')
    ok('API：报警视图开始时是空的', v['active'] == [], v)
    call('POST', S + '/plc', {'action': 'write', 'name': '%MW60', 'value': 1})
    call('POST', S + '/plc', {'action': 'write', 'name': '%M61.1', 'value': True})
    time.sleep(0.5)
    v = call('GET', P + '/hmi/hmi_al/alarms')
    ok('API：报警、警告出现（MW60 位 0、M61.1）', {e['id']: e['state'] for e in v['active']} == {'A1': 'in', 'W1': 'in'} and v['unacked'] == 1, v)
    v = call('POST', P + '/hmi/hmi_al/alarms/ack', {})
    ok('API：确认', v['acked'] == 1 and next(e for e in v['active'] if e['id'] == 'A1')['state'] == 'in_ack', v)
    call('POST', S + '/plc', {'action': 'write', 'name': '%MW60', 'value': 0})
    call('POST', S + '/plc', {'action': 'write', 'name': '%M61.1', 'value': False})
    time.sleep(0.5)
    v = call('GET', P + '/hmi/hmi_al/alarms')
    ok('API：消失后离开列表，历史里有出现 / 确认 / 消失和时间', v['active'] == [] and sorted({(h['id'], h['ev']) for h in v['history']})
       == [('A1', 'ack'), ('A1', 'in'), ('A1', 'out'), ('W1', 'in'), ('W1', 'out')] and all(h['wall'] for h in v['history']), v)
    call('POST', S + '/plc', {'action': 'write', 'name': '%MW60', 'value': 1})
    time.sleep(0.4)
    call('GET', P + '/hmi/hmi_al/alarms')
    call('POST', S + '/plc', {'action': 'write', 'name': '%MW60', 'value': 0})
    time.sleep(0.4)                              # the server evaluates open alarm views every 0.1 s, also between polls
    v = call('GET', P + '/hmi/hmi_al/alarms')
    ok('API：没确认就消失的报警留在列表里（状态 out）', [(e['id'], e['state']) for e in v['active']] == [('A1', 'out')], v['active'])
    g2 = copy.deepcopy(d2)
    g2['alarms'] = g2['alarms'][1:]
    call('PUT', P + '/hmi/hmi_al', g2)
    v = call('GET', P + '/hmi/hmi_al/alarms')
    ok('API：报警表改了，正在看的报警视图马上按新表', v['active'] == [], v['active'])
    for h in ('hmi_v1', 'hmi_al'):
        call('DELETE', P + f'/hmi/{h}')

n_ok = sum(1 for _, c in res if c)
print(f'\n{n_ok}/{len(res)} passed')
sys.exit(0 if n_ok == len(res) else 1)
