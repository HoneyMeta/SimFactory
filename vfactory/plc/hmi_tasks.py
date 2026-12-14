"""Four auto-graded HMI tasks on the constant-pressure water supply (control scenes 'hmi_<task>'; control.scenes.get_scene falls
back to this module, like drive_* and circuit_*).

The PLC program is given (the s17 reference with two HMI command bits); the student's work is the HMI document 'task' of the
sandbox: screens, screen-change buttons, bindings, the alarm table and the alarm view. teach/scenes.get_program hands it in under
the key 'hmi'; control/scoring.py runs it with plc/hmi.Grader (HMI buttons are pressed the way the panel does it, the alarm table is
evaluated every scan, checks look at the document and the alarm states).

  hmi_screens  多画面与画面切换：起始画面、切换按钮、压力显示、启停按钮
  hmi_alarms   报警表与报警确认：报警 / 警告两个类别、确认、来去时间
  hmi_operate  操作与设定：设定值输入、运行指示灯、频率棒图
  hmi_trend    趋势画面：压力和设定值曲线、量程、频率显示

water_hmi() is also the HMI shipped with s17_water_supply (control/scenes/build.py) and the full-marks reference of all four.
"""
from __future__ import annotations

import copy

from ..i18n import _tr

PREFIX = 'hmi_'
TASK_HMI = 'task'                 # the HMI document the student works on (stored under data/plc/<sandbox>/hmi/task.json)
HMI_TAGS = [{'name': 'HMI_START', 'type': 'Bool', 'addr': '%M20.0', 'comment': '触摸屏启动按钮（点动）'},
            {'name': 'HMI_STOP', 'type': 'Bool', 'addr': '%M20.1', 'comment': '触摸屏停止按钮（点动）'}]
LATCH_OLD = '"RUN" := ("START" OR "RUN") AND "STOP" AND "ESTOP" AND NOT "VF1_FAULT";'
LATCH_NEW = '"RUN" := ("START" OR "HMI_START" OR "RUN") AND "STOP" AND NOT "HMI_STOP" AND "ESTOP" AND NOT "VF1_FAULT";'


def _w(wid, typ, x, y, w, h, label='', **kw):
    d = {'id': wid, 'type': typ, 'x': x, 'y': y, 'w': w, 'h': h, 'label': label}
    d.update(kw)
    return d


def water_hmi(tr=lambda s: s, hid='water', console=False):
    """The water-supply HMI: overview (pressure, frequency, set point, start / stop), trend screen, alarm screen and the alarm
    table on the alarm word %MW100 (bit 0 low pressure, bit 1 high pressure, bit 2 drive fault)."""
    main = [_w('title', 'text', 20, 14, 420, 34, tr('恒压供水 总览'), size=20),
            _w('pv', 'number', 20, 64, 170, 64, tr('管网压力'), var='PV', unit='bar'),
            _w('freq', 'number', 210, 64, 170, 64, tr('变频器频率'), var='FREQ', unit='Hz'),
            _w('sp', 'input', 400, 64, 170, 64, tr('压力设定值'), var='SP', unit='bar'),
            _w('fbar', 'bar', 600, 50, 70, 190, tr('频率'), var='FREQ', min=0, max=50, unit='Hz', color='#1463d6'),
            _w('run', 'lamp', 20, 150, 150, 46, tr('水泵运行'), var='VF1_RUN', color='#22c55e'),
            _w('alm', 'lamp', 190, 150, 150, 46, tr('报警'), var='LAMP_ALM', color='#dc2b2b'),
            _w('start', 'button', 20, 220, 120, 50, tr('启动'), mode='momentary', color='#15a34a',
               **({'var': 'START', 'panel': True} if console else {'var': 'HMI_START'})),
            _w('stop', 'button', 160, 220, 120, 50, tr('停止'), mode='momentary', color='#dc2b2b',
               **({'var': 'STOP', 'panel': True} if console else {'var': 'HMI_STOP'})),
            _w('to_trend', 'goto', 20, 300, 150, 44, tr('趋势'), target='trend'),
            _w('to_alarms', 'goto', 190, 300, 150, 44, tr('报警'), target='alarms')]
    trend = [_w('title', 'text', 20, 14, 420, 34, tr('压力趋势'), size=20),
             _w('tr', 'trend', 20, 60, 640, 260, tr('压力 / 设定值（bar）'), vars=['PV', 'SP'], min=0, max=10),
             _w('back', 'goto', 20, 340, 150, 44, tr('总览'), target='main')]
    alarms = [_w('title', 'text', 20, 14, 420, 34, tr('报警'), size=20),
              _w('view', 'alarms', 20, 60, 640, 260, tr('报警'), show='active', ack=True),
              _w('back', 'goto', 20, 340, 150, 44, tr('总览'), target='main')]
    return {'id': hid, 'name': tr('恒压供水'), 'version': 2, 'size': [700, 400], 'start': 'main',
            'screens': [{'id': 'main', 'name': tr('总览'), 'widgets': main}, {'id': 'trend', 'name': tr('趋势'), 'widgets': trend},
                        {'id': 'alarms', 'name': tr('报警'), 'widgets': alarms}],
            'alarms': [{'id': 'A1', 'tag': 'AlarmWord', 'bit': 0, 'class': 'alarm', 'text': tr('管网压力低（低于 3 bar 持续 10 s）')},
                       {'id': 'A2', 'tag': 'AlarmWord', 'bit': 1, 'class': 'warning', 'text': tr('管网压力高（高于 5.5 bar）')},
                       {'id': 'A3', 'tag': 'AlarmWord', 'bit': 2, 'class': 'alarm', 'text': tr('变频器故障')}]}


def start_hmi(tr=lambda s: s):
    return {'id': TASK_HMI, 'name': tr('作业画面'), 'version': 2, 'size': [700, 400], 'start': 'main',
            'screens': [{'id': 'main', 'name': tr('主画面'), 'widgets': []}], 'alarms': []}


def H(t, **a):
    return {'t': t, 'hmi': a}


def CK(t, key, desc, **c):
    return {'t': t, 'key': key, 'check': {'hmi': c}, 'desc': desc}


def STAT(t, key, stat, op, value, desc, **kw):
    return dict({'t': t, 'key': key, 'check': {'stat': stat, 'op': op, 'value': value}, 'desc': desc}, **kw)


def R(key, label, weight):
    return {'key': key, 'label': label, 'op': '==', 'value': 1, 'weight': weight}


TASKS = {
    'screens': {
        'name': '触摸屏 1：多画面与画面切换', 'level': 18,
        'desc': '给恒压供水做触摸屏：起始画面显示压力、有启动 / 停止按钮，再做第二个画面，画面之间用切换按钮来回切。',
        'task': """## 任务：多画面与画面切换

PLC 程序已经写好（恒压供水，和场景 17 一样），另外留了两个给触摸屏用的点动位：`HMI_START`（%M20.0）启动、`HMI_STOP`（%M20.1）停止。
在 **HMI 画面** 里编辑画面 **作业画面**：

1. 起始画面上放一个数值显示，绑定压力 `PV`，单位写 **bar**；
2. 起始画面上放 **启动**、**停止** 两个按钮，分别绑定 `HMI_START`、`HMI_STOP`，动作选"点动"；
3. 至少再做一个画面（比如趋势、报警），用 **画面切换按钮** 从起始画面切过去，每个画面都能切回起始画面；
4. 所有画面都要能从起始画面走到（没有"孤岛"画面）。
""",
        'hints': ['画面切换按钮的"目标画面"选要去的画面；新画面里放一个切回起始画面的按钮。',
                  '变量下拉列表里分组列出了 PLC 变量表：PV、SP、FREQ 是程序里的变量，HMI_START / HMI_STOP 是给触摸屏用的位。'],
        'duration': 110,
        'steps': [H(1.0, press='HMI_START'),
                  STAT(30.0, 'start_ok', 'drives.VF1.hz', '>', 10, '在触摸屏上按"启动"（HMI_START）以后水泵没有转起来'),
                  CK(40.0, 'screens_ok', '少于两个画面，或者有画面从起始画面切不过去', screens=2),
                  CK(40.0, 'return_ok', '有的画面切不回起始画面', **{'return': True}),
                  CK(40.0, 'return_ok', '只有一个画面', min_screens=2),
                  CK(60.0, 'pv_ok', '起始画面上没有显示压力 PV 的数值（单位 bar）', widget='number', where='start', near_stat='water.PU1.p',
                     tol=0.3, unit='bar'),
                  STAT(79.0, 'stop_ok', 'drives.VF1.hz', '>', 10, '按"停止"之前水泵没有在运行（先要能用触摸屏启动）'),
                  H(80.0, press='HMI_STOP'),
                  STAT(95.0, 'stop_ok', 'drives.VF1.hz', '<', 1, '在触摸屏上按"停止"（HMI_STOP）以后水泵没有停')],
        'rules': [R('screens_ok', '至少两个画面，都能从起始画面切到', 20), R('return_ok', '每个画面都能切回起始画面', 20),
                  R('pv_ok', '起始画面显示压力（bar）', 20), R('start_ok', '触摸屏启动按钮能启动水泵', 20),
                  R('stop_ok', '触摸屏停止按钮能停泵', 20)],
    },
    'alarms': {
        'name': '触摸屏 2：报警表与报警确认', 'level': 18,
        'desc': '按报警字 MW100 建报警表：低压、变频器故障是要确认的报警，高压是不用确认的警告；画面上放报警视图。',
        'task': """## 任务：报警表与报警确认

PLC 程序把报警放在报警字 `AlarmWord`（%MW100）里：**位 0**（%M101.0）管网压力低（低于 3 bar 持续 10 s）、**位 1**（%M101.1）
管网压力高（高于 5.5 bar）、**位 2**（%M101.2）变频器故障。在画面 **作业画面** 里：

1. 打开 **报警表**，每一位建一条报警，写上报警文字；
2. 低压、变频器故障的类别选 **报警**（要确认：确认之前，即使报警已经消失也留在报警列表里）；
   高压的类别选 **警告**（不用确认，消失就离开列表）；
3. 在某个画面上放一个 **报警视图**，勾上"显示确认按钮"，从起始画面能切过去。

评分时会让水泵堵转（低压报警）、把设定值改高（高压警告）、让变频器缺相跳闸（变频器故障），中途按一次报警视图上的确认。
""",
        'hints': ['西门子的字节顺序：MW100 由 MB100（高字节）和 MB101（低字节）组成，所以字的第 0 位是 M101.0、第 8 位是 M100.0。',
                  '报警表里"变量"可以写 AlarmWord 加位号，也可以直接写位地址 %M101.0（位号留空）。'],
        'duration': 205,
        'steps': [{'t': 1.0, 'press': 'START'},
                  CK(40.0, 'view_ok', '从起始画面走得到的画面上没有带确认按钮的报警视图', alarm_view=True, ack=True),
                  {'t': 50.0, 'fault': {'comp': 'PU1', 'kind': 'actuator_jam'}},
                  CK(66.0, 'low_in', '水泵堵转、压力低于 3 bar 已经 15 s，报警列表里没有低压报警（类别"报警"、有报警文字）', alarm='%M101.0',
                     **{'class': 'alarm', 'state': 'in'}),
                  H(70.0, ack=True),
                  CK(71.0, 'low_ack', '按了确认以后，低压报警没有变成"已确认"', alarm='%M101.0', state='in_ack'),
                  {'t': 75.0, 'clear_faults': True},
                  CK(100.0, 'low_gone', '压力恢复以后，已确认的低压报警没有离开报警列表', alarm='%M101.0', state='gone'),
                  H(105.0, write='SP', value=6.0),
                  dict(CK(106.0, 'high_in', '设定值改成 6 bar、压力超过 5.5 bar 时没有高压警告（类别"警告"）', alarm='%M101.1',
                          **{'class': 'warning', 'state': 'in'}), within=40.0),
                  H(150.0, write='SP', value=4.0),
                  CK(178.0, 'high_gone', '压力回到 4 bar 以后高压警告还在列表里（警告不用确认，消失就该离开）', alarm='%M101.1',
                     **{'class': 'warning', 'state': 'gone'}),
                  {'t': 180.0, 'fault': {'comp': 'VF1', 'kind': 'vfd_phase_loss'}},
                  dict(CK(181.0, 'drv_in', '变频器缺相跳闸以后没有变频器故障报警（类别"报警"）', alarm='%M101.2',
                          **{'class': 'alarm', 'state': 'in'}), within=20.0)],
        'rules': [R('view_ok', '报警视图（带确认按钮）', 10), R('low_in', '低压报警：类别"报警"，出现', 15),
                  R('low_ack', '低压报警能确认', 15), R('low_gone', '确认过的报警消失后离开列表', 15),
                  R('high_in', '高压是"警告"，出现', 15), R('high_gone', '警告消失就离开列表（不用确认）', 15),
                  R('drv_in', '变频器故障报警', 15)],
    },
    'operate': {
        'name': '触摸屏 3：操作与设定', 'level': 18,
        'desc': '在触摸屏上启停水泵、输入压力设定值，用指示灯显示水泵运行，用棒图显示变频器频率。',
        'task': """## 任务：操作与设定

在画面 **作业画面** 里（PLC 程序已经写好）：

1. **启动**、**停止** 按钮绑定 `HMI_START`、`HMI_STOP`（点动）；
2. 一个 **数值输入**，绑定压力设定值 `SP`（bar）：评分时会在上面输入 3.0，压力要跟着降到 3 bar 左右；
3. 一个 **指示灯** 显示水泵是否在运行（变频器运行信号）：运行时亮、停了灭；
4. 一个 **棒图** 显示变频器频率 `FREQ`，范围 0–50 Hz。
""",
        'hints': ['数值输入框里输入数字按回车就写进 PLC 变量；SP 在 OB100 里初始化成 4.0。',
                  '变频器运行信号是输入 VF1_RUN；也可以用程序里的 LAMP_RUN。'],
        'duration': 120,
        'steps': [H(1.0, press='HMI_START'),
                  STAT(25.0, 'start_ok', 'drives.VF1.hz', '>', 10, '在触摸屏上按"启动"（HMI_START）以后水泵没有转起来'),
                  CK(30.0, 'lamp_ok', '水泵在运行，但没有亮着的运行指示灯（绑定变频器运行信号）', widget='lamp', eq_out='VF1_RUN', on=True),
                  H(40.0, input='SP', value=3.0),
                  STAT(80.0, 'sp_ok', 'water.PU1.p', '>=', 2.7, '在设定值输入框里输入 3.0 以后，压力没有降到 2.7–3.3 bar'),
                  STAT(80.0, 'sp_ok', 'water.PU1.p', '<=', 3.3, '在设定值输入框里输入 3.0 以后，压力没有降到 2.7–3.3 bar'),
                  CK(80.0, 'bar_ok', '没有显示变频器频率 FREQ 的棒图（范围 0–50 Hz）', widget='bar', near_stat='drives.VF1.hz', tol=1.5,
                     min_le=0, max_ge=50, max_le=60),
                  H(85.0, input='SP', value=4.0),
                  STAT(94.0, 'stop_ok', 'drives.VF1.hz', '>', 10, '按"停止"之前水泵没有在运行（先要能用触摸屏启动）'),
                  H(95.0, press='HMI_STOP'),
                  STAT(110.0, 'stop_ok', 'drives.VF1.hz', '<', 1, '在触摸屏上按"停止"（HMI_STOP）以后水泵没有停'),
                  CK(110.0, 'lamp_ok', '水泵停了，运行指示灯还亮着', widget='lamp', eq_out='VF1_RUN', on=False)],
        'rules': [R('start_ok', '触摸屏启动', 15), R('sp_ok', '设定值输入：压力跟到 3 bar', 30), R('lamp_ok', '运行指示灯', 20),
                  R('bar_ok', '频率棒图 0–50 Hz', 20), R('stop_ok', '触摸屏停止', 15)],
    },
    'trend': {
        'name': '触摸屏 4：趋势画面', 'level': 18,
        'desc': '做一个单独的趋势画面，同时画压力和设定值两条曲线，量程合适；总览画面显示变频器频率。',
        'task': """## 任务：趋势画面

在画面 **作业画面** 里（PLC 程序已经写好，水泵评分时从操作台启动）：

1. 新建一个 **趋势画面**，从起始画面用切换按钮切过去，再能切回来；
2. 趋势画面上放一个 **趋势图**，同时画压力 `PV` 和设定值 `SP` 两条曲线（评分时会把设定值改成 3.5 bar）；
3. 趋势图的范围从 0 开始，最高要能看到 6 bar（不超过 16 bar，不然曲线挤成一条线）；
4. 某个画面上放一个数值显示，显示变频器频率 `FREQ`，单位写 **Hz**。
""",
        'hints': ['趋势图最多画 4 个变量；范围在属性面板"范围"里设。'],
        'duration': 70,
        'steps': [{'t': 1.0, 'press': 'START'},
                  CK(30.0, 'trend_pv', '没有画压力 PV 的趋势图', widget='trend', near_stat='water.PU1.p', tol=0.3),
                  CK(30.0, 'trend_range', '趋势图范围不对（要从 0 开始、最高 6–16 bar）', widget='trend', near_stat='water.PU1.p', tol=0.3,
                     min_le=0, max_ge=6, max_le=16),
                  CK(30.0, 'trend_screen', '趋势图不在单独的画面上，或者那个画面切不过去 / 切不回来', widget='trend', where='nonstart'),
                  CK(30.0, 'trend_screen', '趋势图不在单独的画面上，或者那个画面切不过去 / 切不回来', **{'return': True}),
                  CK(30.0, 'freq_ok', '没有显示变频器频率 FREQ（单位 Hz）的数值', widget='number', near_stat='drives.VF1.hz', tol=1.5, unit='Hz'),
                  H(50.0, write='SP', value=3.5),
                  CK(51.0, 'trend_sp', '趋势图上没有设定值 SP 的曲线', widget='trend', near=3.5, tol=0.01)],
        'rules': [R('trend_pv', '趋势图画压力', 25), R('trend_sp', '趋势图画设定值', 20), R('trend_range', '趋势图范围', 15),
                  R('trend_screen', '单独的趋势画面，能切过去、切回来', 20), R('freq_ok', '频率数值显示（Hz）', 20)],
    },
}
ORDER = ['screens', 'alarms', 'operate', 'trend']


def scene_ids():
    return [PREFIX + k for k in ORDER]


def given_project():
    """The given PLC program: the s17 reference project plus the two HMI command bits."""
    from ..control import scenes
    s17 = scenes.get_scene('s17_water_supply')
    pj = copy.deepcopy(s17['reference']['st'])
    ob1 = next(b for b in pj['blocks'] if b['number'] == 1)
    if LATCH_OLD not in ob1['source']:
        raise RuntimeError('s17 OB1 latch changed: update plc/hmi_tasks.py')
    ob1['source'] = ob1['source'].replace(LATCH_OLD, LATCH_NEW)
    pj['tags'] = list(pj.get('tags') or []) + [dict(t, comment=_tr(t['comment'])) for t in HMI_TAGS]
    return pj


def reference(key):
    """Full marks: the given program + the water-supply HMI saved as the task document."""
    p = given_project()
    p['hmi'] = water_hmi(_tr, TASK_HMI)
    return p


def _io_md(io):
    rows = ['| ' + _tr('名称') + ' | ' + _tr('方向') + ' | ' + _tr('类型') + ' | ' + _tr('地址') + ' | ' + _tr('说明') + ' |', '|---|---|---|---|---|']
    for e in io:
        rows.append(f"| `{e['name']}` | {_tr('输入') if e['dir'] == 'in' else _tr('输出')} | {e['type']} | {e['addr']} | {e.get('comment', '')} |")
    return '\n'.join(rows)


def get_scene(sid):
    sid = str(sid or '')
    if not sid.startswith(PREFIX) or sid[len(PREFIX):] not in TASKS:
        return None
    key = sid[len(PREFIX):]
    t = TASKS[key]
    from ..control import scenes
    s17 = scenes.get_scene('s17_water_supply')
    cell = copy.deepcopy(s17['cell'])
    cell.pop('plc', None)
    cell['hmi'] = [start_hmi(_tr)]
    pj = given_project()
    rules = [dict(r, label=_tr(r['label'])) for r in t['rules']]
    steps = [dict(s, desc=_tr(s['desc'])) if s.get('desc') else dict(s) for s in t['steps']]
    total = sum(r['weight'] for r in rules)
    tags = '\n'.join(f"| `{g['name']}` | {g['addr']} | {_tr(g['comment'])} |" for g in pj['tags'])
    md = (_tr(t['task']) + '\n\n### ' + _tr('PLC 变量表') + '\n\n| ' + _tr('名称') + ' | ' + _tr('地址') + ' | ' + _tr('说明') + ' |\n|---|---|---|\n'
          + tags + '\n\n### ' + _tr('I/O 分配表') + '\n\n' + _io_md(s17['io']) + '\n\n### ' + _tr('评分标准（满分 {n} 分）', n=f'{total:g}')
          + '\n\n' + '\n'.join(_tr('- {label}：**{w} 分**', label=r['label'], w=f"{r['weight']:g}") for r in rules)
          + '\n\n> ' + _tr('在"HMI 画面"里编辑"作业画面"并保存；提交时这个画面随程序一起交。') + '\n')
    return {'id': sid, 'name': _tr(t['name']), 'level': t['level'], 'order': 80 + ORDER.index(key), 'desc': _tr(t['desc']), 'kind': 'hmi',
            'cell': cell, 'io': copy.deepcopy(s17['io']), 'plc': {'mode': 'internal', 'scan_ms': 20, 'program': pj},
            'task_md': md, 'hints': [_tr(h) for h in t['hints']], 'scoring': {'rules': rules},
            'test': {'duration': t['duration'], 'steps': steps}, 'reference': {'st': reference(key)}, 'faults': [], 'version': 1}


def list_scenes():
    return [{'id': s['id'], 'name': s['name'], 'level': s['level'], 'desc': s['desc'], 'kind': 'hmi', 'rules': len(s['scoring']['rules'])}
            for s in (get_scene(sid) for sid in scene_ids())]


def submitted(rt):
    """The task HMI document of a sandbox: the student's saved version, or the one in the PLC block (format 2)."""
    from . import hmi, store
    d = store.load(rt.pid, 'hmi', TASK_HMI)
    if isinstance(d, dict) and not d.get('deleted'):
        return hmi.migrate(d)
    for st in getattr(rt.plant, 'stations', {}).values():
        for h in (getattr(st, 'cfg', None) or {}).get('hmi') or []:
            if isinstance(h, dict) and h.get('id') == TASK_HMI:
                return hmi.migrate(h)
    return None
