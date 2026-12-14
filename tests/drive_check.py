"""Drive (vfactory/drive) offline checks: the V/f model and its faults, the three parameter dialects, the keypad, the cell part,
the circuit device, the six drive tasks (reference paths at full marks in every dialect, start states below), the work-order fault
category, and the cross-reference table.

    python tests/drive_check.py
"""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import i18n_pin  # noqa: E402,F401
import copy
import os
import pickle
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.stdout.reconfigure(encoding='utf-8')

from vfactory.drive import dialects as DL, keypad as KP, tasks as T  # noqa: E402
from vfactory.drive.model import Drive  # noqa: E402

res = []


def ok(name, cond, detail=''):
    res.append((name, bool(cond)))
    print(('PASS ' if cond else 'FAIL ') + name, str(detail)[:300])


def run(d, s, dt=0.02):
    for _ in range(int(round(s / dt))):
        d.step(dt)


# ================================================================ model
d = Drive('generic', {'F02': 30.0, 'F05': 3.0, 'F06': 3.0})
d.panel_run = True
run(d, 1.0)
ok('加速斜坡：3 s 到 50 Hz，1 s 后 16.7 Hz', abs(abs(d.f) - 16.67) < 0.2, d.f)
run(d, 3.0)
ok('稳态到设定频率、转速 ≈ 同步转速减转差', abs(d.f - 30) < 1e-6 and 850 < d.n < 900, (d.f, d.n))
ok('轻载电流小于额定电流', 2.0 < d.i < 8.8, d.i)
d.panel_run = False
run(d, 3.0)
ok('减速停车：输出关断、转速回零', not d.out and abs(d.n) < 1, (d.out, d.n))

for acc, kind in ((0.3, 'oc'), (3.0, None)):
    d = Drive('generic', {'F02': 50.0, 'F05': acc, 'F06': 10.0})
    d.panel_run = True
    run(d, 5)
    ok(f'加速时间 {acc} s：' + ('过电流跳闸' if kind else '不跳闸'), d.fault == kind, d.fault_info)
for dec, kind in ((0.5, 'ov'), (1.5, 'ov'), (3.0, None)):
    d = Drive('generic', {'F02': 50.0, 'F05': 3.0, 'F06': dec})
    d.panel_run = True
    run(d, 5)
    d.panel_run = False
    run(d, 5)
    ok(f'减速时间 {dec} s：' + ('过电压跳闸' if kind else '不跳闸'), d.fault == kind, (d.fault_info, d.st['vdc_peak']))

d = Drive('mitsubishi', {'Pr.79': 1, 'PU.F': 50.0, 'Pr.7': 0.2})
d.panel_run = True
run(d, 1)
ok('三菱习惯：加速中过电流 = E.OC1', d.fault_info.get('code') == 'E.OC1', d.fault_info)
d = Drive('mitsubishi', {'Pr.79': 1, 'PU.F': 50.0, 'Pr.7': 3, 'Pr.8': 0.4})
d.panel_run = True
run(d, 5)
d.panel_run = False
run(d, 2)
ok('三菱习惯：减速中过电压 = E.OV3', d.fault_info.get('code') == 'E.OV3', d.fault_info)
d = Drive('siemens', {'P0700': 1, 'P1000': 1, 'P1040': 50.0, 'P1120': 0.2})
d.panel_run = True
run(d, 1)
ok('西门子习惯：过电流 = F0001', d.fault_info.get('code') == 'F0001', d.fault_info)

d = Drive('generic', {'F02': 40.0, 'F05': 3.0})
d.panel_run = True
run(d, 4)
d.mains = 'off'
run(d, 0.3)
ok('运行中失电：欠电压 LU', d.fault == 'lu' and not d.out, d.fault_info)
d.mains = 'ok'
run(d, 0.2)
ok('来电后故障保持（要复位）', d.fault == 'lu')
ok('面板 STOP/RST 复位', KP.press(d, 'stop') == 'reset_ok' and d.fault is None, d.msg)
d = Drive('generic', {'F02': 40.0, 'F05': 3.0})
d.panel_run = True
run(d, 4)
d.mains = 'off'
run(d, 3.0)
d.mains = 'ok'
run(d, 0.1)
ok('长时间断电再来电 = 重新上电，故障清除、不自启', d.fault is None and not d.out and not d.panel_run, (d.fault, d.out))

d = Drive('generic', {'F02': 40.0, 'F05': 3.0}, load={'tl': 0.6})
d.set_param('F42', 3.0, force=True)
d.panel_run = True
while d.fault is None and d.t < 40:
    d.step(0.02)
ok('过载保护电流设小了：运行二十多秒跳 OL', d.fault == 'ol' and 15 < d.fault_info['t'] < 35, d.fault_info)
ok('刚跳过载时复位不了（要冷却）', d.reset() == 'cause')
run(d, 15)
ok('冷却后可以复位', d.reset() == '' and d.fault is None)

d = Drive('generic', {'F02': 40.0, 'F05': 3.0})
d.panel_run = True
run(d, 4)
d.mains = 'phase'
run(d, 0.5)
ok('轻载缺相不跳（检测不到）', d.fault is None, d.i)
d.extra = 0.6
run(d, 2)
ok('有负载时输入缺相 LP', d.fault == 'lp', d.fault_info)
d = Drive('mitsubishi', {'Pr.79': 1, 'PU.F': 40.0, 'Pr.7': 3})
d.panel_run = True
run(d, 4)
d.lead_open = True
run(d, 1)
ok('电机线断一相：输出缺相 E.LF', d.fault_info.get('code') == 'E.LF', d.fault_info)

d = Drive('generic', {'F00': 1, 'F01': 1, 'F05': 1.0})
d.di[0] = True
d.ai = ('V', 5.0)
run(d, 3)
ok('端子启动 + 0–10 V 给定：5 V = 25 Hz', abs(d.f - 25) < 0.01, d.f)
d.ai = ('mA', 12.0)
run(d, 0.1)
ok('电流信号接到电压输入：读数偏（12 mA 读成 6 V）', abs(d.f_set - 30) < 0.01, d.f_set)
d.di[1] = True
run(d, 0.1)
ok('正反转端子同时接通 = 停车', d.f_set and abs(d.f) < 30 and d.phase == 'dec', (d.f, d.phase))
d.di = [False] * 6
run(d, 3)
d.di[0] = True
d.ai = ('V', 5.0)
d.c['f_min']
d.set_param('F04', 10.0)
d.ai = ('V', 1.0)
run(d, 3)
ok('最低频率：给定 5 Hz 按 10 Hz 运行', abs(d.f - 10) < 0.01, d.f)
copy.deepcopy(d)
pickle.loads(pickle.dumps(d))
ok('drive deep-copies and pickles', True)

# ================================================================ dialects
for dl in DL.DIALECTS:
    t = DL.table(dl)
    ids = [p['id'] for p in t]
    ok(f'{dl}: 参数编号不重复、默认值在范围内', len(ids) == len(set(ids)) and all(DL.check_value(dl, p['id'], p['default'])[1] == '' for p in t),
       [p['id'] for p in t if DL.check_value(dl, p['id'], p['default'])[1]])
ok('西门子习惯：P0003 = 1 时看不到 P0701、P1001', 'P0701' not in DL.visible('siemens', {'P0003': 1}) and 'P1082' in DL.visible('siemens', {'P0003': 1}))
ok('西门子习惯：P0003 = 2 能看到 P0701', 'P0701' in DL.visible('siemens', {'P0003': 2}))
ok('三菱习惯：Pr.160 = 9999 只有简单模式参数', 'Pr.178' not in DL.visible('mitsubishi', {'Pr.160': 9999}) and 'Pr.79' in DL.visible('mitsubishi', {'Pr.160': 9999}))
d = Drive('siemens')
ok('西门子习惯：P0010 = 0 时不能改电机铭牌', d.set_param('P0305', 5.0) == 'needs_qc')
ok('西门子习惯：P0010 = 1 时可以改，改完不回 0 不运行', d.set_param('P0010', 1) == '' and d.set_param('P0305', 5.0) == '' and not d.c['run_ok'])
ok('西门子习惯：工厂复位要先设 P0010 = 30', d.set_param('P0970', 1) == 'needs_p0010_30')
d.set_param('P0010', 30)
ok('西门子习惯：P0970 = 1 恢复出厂参数', d.set_param('P0970', 1) == '' and d.pv['P0305'] == d.motor['i'] == 8.8 and d.pv['P0010'] == 0, d.pv['P0305'])
d = Drive('mitsubishi', {'Pr.79': 1, 'PU.F': 20.0, 'Pr.7': 2})
d.panel_run = True
run(d, 3)
ok('三菱习惯：运行中写 Pr.79 报 Er2', d.set_param('Pr.79', 2) == 'running')
ok('三菱习惯：STF 功能只能设在 Pr.178', Drive('mitsubishi').set_param('Pr.180', 60) == 'range' and Drive('mitsubishi').set_param('Pr.1', 60) == '')
d = Drive('mitsubishi')
ok('三菱习惯：Pr.79 = 0 上电是外部模式', d.c['cmd'] == 'terminal' and d.c.get('mode') == 'EXT')
KP.press(d, 'pu')
ok('三菱习惯：PU/EXT 键切到 PU 模式', d.c['cmd'] == 'panel' and d.c['mode'] == 'PU')
d = Drive('mitsubishi', {'Pr.79': 2, 'Pr.4': 45.0, 'Pr.5': 30.0, 'Pr.6': 15.0})
d.di = [True, False, False, True, True, False]
ok('三菱习惯：RH、RM 同时接通时低档优先（Pr.5）', abs(d.setpoint() - 30) < 1e-6, d.setpoint())
d = Drive('siemens', {'P0700': 2, 'P1000': 3})
d.di = [True, False, False, True, True, False]
ok('西门子习惯：固定频率直接选择，同时选中的相加（P1004 + P1005）', abs(d.setpoint() - 35) < 1e-6, d.setpoint())
d = Drive('generic', {'F00': 1, 'F01': 2})
d.di = [True, False, True, True, False, False]
ok('通用：多段速端子二进制组合（DI3 + DI4 = 3 段）', abs(d.setpoint() - 15) < 1e-6, d.setpoint())
rows = DL.xref_rows()
ok('对照表：每行三种习惯都有内容', rows and all(r['generic'] and r['siemens'] and r['mitsubishi'] for r in rows), len(rows))
ok('对照表：加速时间 = F05 / P1120 / Pr.7', [r for r in rows if r['key'] == 'acc'][0] == {'key': 'acc', 'label': '加速时间', 'generic': 'F05',
                                                                                    'siemens': 'P1120', 'mitsubishi': 'Pr.7'})

# ================================================================ keypad
d = Drive('siemens')
v = KP.view(d)
ok('西门子习惯面板：监视显示频率', v['display'] == '0.00' and v['st'] == 'mon', v)
KP.press(d, 'set')
ok('西门子习惯面板：P 键进 r0000', KP.view(d)['display'] == 'r0000')
KP.press(d, 'up')
ok('西门子习惯面板：▲ 到 P0003', KP.view(d)['display'] == 'P0003')
keys = KP.set_by_keys(d, 'P1120', 3.0)
ok('西门子习惯面板：按键改 P1120 = 3.00', keys is not None and d.pv['P1120'] == 3.0 and KP.view(d)['st'] == 'mon', keys)
d = Drive('mitsubishi')
KP.press(d, 'mode')
ok('三菱习惯面板：MODE 进参数设定 P.  1', KP.view(d)['display'] == 'P.  1', KP.view(d)['display'])
keys = KP.set_by_keys(d, 'Pr.7', 3.0)
ok('三菱习惯面板：转旋钮 + SET 改 Pr.7', keys is not None and d.pv['Pr.7'] == 3.0, keys)
ok('三菱习惯面板：Pr.160 = 9999 时找不到 Pr.178', KP.set_by_keys(d, 'Pr.178', 61) is None)
d = Drive('mitsubishi', {'Pr.79': 1})
keys = KP.set_by_keys(d, 'PU.F', 35.0)
ok('三菱习惯面板：PU 监视模式转旋钮设频率、SET 写入', keys is not None and d.pv['PU.F'] == 35.0, keys)
KP.press(d, 'run')
run(d, 8)
ok('三菱习惯面板：RUN 启动到 35 Hz', abs(d.f - 35) < 1e-6 and KP.view(d)['display'] == '35.00', KP.view(d))
KP.press(d, 'set')
ok('三菱习惯面板：监视模式 SET 切换显示电流', KP.view(d).get('mon') == 'a', KP.view(d))
d = Drive('generic', {'F02': 20.0})
KP.press(d, 'rev')
KP.press(d, 'run')
run(d, 5)
ok('通用面板：REV 反转运行', d.f < -19.9 and KP.view(d)['leds']['rev'], d.f)
d = Drive('generic', {'F00': 1})
ok('通用面板：命令源是端子时 RUN 无效', KP.press(d, 'run') == 'not_panel' and not d.panel_run)

# ================================================================ cell part
from vfactory.control import catalog as K  # noqa: E402
from vfactory.control.sim import CellSim  # noqa: E402

cell = {'size': [4, 2], 'components': [{'id': 'VF1', 'type': 'vfd', 'pos': [0, 0.6, 0], 'params': {'pv': {'F00': 1, 'F01': 1, 'F05': 2.0}}},
                                       {'id': 'C1', 'type': 'belt_conveyor', 'pos': [0, 0, 0], 'size': [3, 0.4], 'params': {'motor': 'VF1', 'speed': 0.3}}]}
cell['io'] = K.auto_io(cell, keep=[])
names = {e['name']: e for e in cell['io']}
ok('变频器部件的 I/O：DI1…DI6、AI 输出，RUN、FAULT、AO 输入', all(f'VF1_DI{k}' in names for k in range(1, 7)) and names['VF1_AI']['type'] == 'INT'
   and names['VF1_AO']['dir'] == 'in' and names['VF1_RUN']['dir'] == 'in', sorted(names))
sim = CellSim(cell)
for _ in range(300):
    sim.apply_outputs({'VF1_DI1': True, 'VF1_AI': 27648 // 2})
    sim.step(0.02)
ok('PLC 给 DI1 + AI 5 V：25 Hz，输送线半速', abs(sim.comps['VF1'].drive.f - 25) < 0.01 and abs(sim.comps['C1'].v - 0.15) < 0.01, sim.comps['C1'].view())
ins = sim.inputs()
ok('RUN = 1、FAULT = 0、AO ≈ 13824', ins['VF1_RUN'] and not ins['VF1_FAULT'] and abs(ins['VF1_AO'] - 13824) < 30, ins)
ok('统计量 drives.VF1.*', sim.stats()['drives']['VF1']['hz'] == 25.0)
ok('注入"变频器进线失电"→ 欠电压', sim.inject('VF1', 'vfd_mains_loss') == '' and [sim.step(0.02) for _ in range(10)] and sim.comps['VF1'].drive.fault == 'lu')
ok('cell with a drive deep-copies', copy.deepcopy(sim) is not None)

# ================================================================ circuit device
from vfactory.circuit import Circuit  # noqa: E402

nl = {'id': 'vfd_check', 'name': 'vfd', 'components': [
    {'id': 'QS', 'type': 'supply3'}, {'id': 'VF1', 'type': 'vfd', 'params': {'motor': 'M1', 'pv': {'F00': 1, 'F02': 40, 'F05': 2, 'F06': 3}}},
    {'id': 'M1', 'type': 'motor', 'params': {'conn': 'D', 'kw': 4}}, {'id': 'SB1', 'type': 'button', 'params': {'contacts': ['3-4:NO']}},
    {'id': 'HL1', 'type': 'lamp', 'params': {'v': 220}}],
    'wires': [{'id': 'w1', 'from': 'QS:L1', 'to': 'VF1:L1'}, {'id': 'w2', 'from': 'QS:L2', 'to': 'VF1:L2'}, {'id': 'w3', 'from': 'QS:L3', 'to': 'VF1:L3'},
              {'id': 'w4', 'from': 'VF1:U', 'to': 'M1:U'}, {'id': 'w5', 'from': 'VF1:V', 'to': 'M1:V'}, {'id': 'w6', 'from': 'VF1:W', 'to': 'M1:W'},
              {'id': 'w7', 'from': 'VF1:+24', 'to': 'SB1:3'}, {'id': 'w8', 'from': 'SB1:4', 'to': 'VF1:DI1'},
              {'id': 'w9', 'from': 'QS:L1', 'to': 'VF1:TC'}, {'id': 'w10', 'from': 'VF1:TA', 'to': 'HL1:1'}, {'id': 'w11', 'from': 'HL1:2', 'to': 'QS:N'}]}
c = Circuit(nl)
c.run(0.5)
ok('电路：没按按钮时变频器不运行', not c.get('VF1') and c.get('M1.rpm') == 0)
c.operate('SB1', 'press', hold=5)
c.run(3)
ok('电路：按钮接 DI1 启动，电机转速跟随变频器 40 Hz', c.devs['VF1'].view()['hz'] == 40.0 and 1100 < c.get('M1.rpm') < 1200, (c.devs['VF1'].view(), c.get('M1.rpm')))
c.power(False)
c.run(0.5)
c.power(True)
c.run(0.3)
ok('电路：断电 → 欠电压故障，故障继电器 TA-TC 点亮故障灯', c.devs['VF1'].view()['fault'] == 'LU' and c.get('HL1'), c.devs['VF1'].view())

# ================================================================ tasks: reference paths at full marks in every dialect
from vfactory.control import scoring  # noqa: E402

for key in T.ORDER:
    sid = T.PREFIX + key
    for dl in DL.DIALECTS:
        s = T.get_scene(sid, dl)
        start = scoring.score_scene(s, program=copy.deepcopy(s['plc']['program']) | {'vf_cell': {'VF1': {'dialect': dl, 'pv': T.start_pv(key, dl)}}})
        ok(f'{sid} [{dl}] 初始状态拿不到满分', start['score'] < start['max'], (start['score'], start.get('error')))
        # the reference path, key by key on the keypad, from the start state
        d = Drive(dl, T.start_pv(key, dl))
        paths = []
        for pid, v in T.TASKS[key]['ref'][dl]:
            k = KP.set_by_keys(d, pid, v)
            paths.append((pid, v, k is not None))
        ok(f'{sid} [{dl}] 参考路径全部能用面板按键完成', all(p[2] for p in paths), [p for p in paths if not p[2]])
        prog = copy.deepcopy(s['plc']['program'])
        prog['vf_cell'] = {'VF1': d.state()}
        r = scoring.score_scene(s, program=prog)
        ok(f'{sid} [{dl}] 参考路径满分', r['score'] == r['max'] and not r.get('error'),
           (r['score'], r.get('error'), [x['label'] for x in r['details'] if not x['ok']]))
s = T.get_scene('drive_keypad')
ok('任务场景经 control.scenes.get_scene 可取', __import__('vfactory.control.scenes', fromlist=['get_scene']).get_scene('drive_ramp')['kind'] == 'drive')
ok('参考答案（scene.reference.st，通用习惯）满分', scoring.score_scene(s)['score'] == 100)

bad = [n for n, c in res if not c]
print(f'\n{len(res) - len(bad)}/{len(res)} passed')
sys.exit(1 if bad else 0)
