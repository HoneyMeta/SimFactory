"""Fault kinds of the circuit simulator: names, what they target, symptom text, and which repair fixes them.

Name in the cell runtime: 'circuit:<kind>@<target>' (CellSim.inject('EC1', 'circuit:open_wire@C3'); a short: 'circuit:short@KM1:A1|KM1:A2');
a numbered fault point of the netlist: 'circuit:point@3' (the fault-switch number on the teacher's panel).
"""
from __future__ import annotations

from ..i18n import _tr

# kind -> (label, target type)
KINDS = {
    'open_wire': ('导线断路', 'wire'),
    'loose_terminal': ('端子松动（接触电阻大）', 'terminal'),
    'contact_no_close': ('触点不能闭合', 'contact'),
    'contact_welded': ('触点熔焊', 'contact'),
    'coil_open': ('线圈断路', 'coil'),
    'fuse_blown': ('熔断器熔断', 'fuse'),
    'motor_phase_open': ('电动机缺相（一根引出线断路）', 'motor'),
    'fr_tripped': ('热继电器已动作', 'fr'),
    'fr_low': ('热继电器整定电流过小', 'fr'),
    'sq_misaligned': ('行程开关移位（挡块压不到）', 'limit'),
    'tc_secondary_open': ('控制变压器二次绕组断路', 'transformer'),
    'diode_open': ('整流二极管开路', 'rectifier'),
    'short': ('短路', 'pair'),
    'load_open': ('负载断路（灯丝或线圈烧断）', 'load'),
    'miswire': ('接错线（导线接到了别的端子上）', 'wire'),
    'sensor_wrong': ('传感器型号不对（PNP / NPN、常开 / 常闭）', 'sensor'),
    'motor_jam': ('机械卡阻（负载过重，电动机电流大）', 'motor'),
}
# kind -> repair actions that fix it
FIX = {
    'open_wire': ('reconnect', 'replace'), 'loose_terminal': ('tighten',), 'contact_no_close': ('replace', 'clean'), 'contact_welded': ('replace',),
    'coil_open': ('replace',), 'fuse_blown': ('replace',), 'motor_phase_open': ('repair', 'replace'), 'fr_tripped': ('reset', 'replace'),
    'fr_low': ('adjust', 'replace'), 'sq_misaligned': ('adjust', 'replace'), 'tc_secondary_open': ('replace',), 'diode_open': ('replace',),
    'short': ('insulate', 'replace'), 'load_open': ('replace',), 'miswire': ('reconnect',), 'sensor_wrong': ('replace',), 'motor_jam': ('mech',),
}
REPAIR_ACTIONS = ('reconnect', 'replace', 'tighten', 'clean', 'repair', 'reset', 'adjust', 'insulate', 'mech')
REPAIR_LABEL = {'reconnect': '重新接线', 'replace': '更换', 'tighten': '紧固端子', 'clean': '清理触点', 'repair': '修复绕组', 'reset': '复位',
                'adjust': '调整', 'insulate': '处理绝缘（排除短路）', 'mech': '排除机械卡阻'}
COIL_TYPES = ('contactor', 'relay', 'timer', 'current_relay')
LOAD_TYPES = ('lamp', 'solenoid')


def label(kind):
    return (KINDS.get(kind) or (kind, ''))[0]


def symptom(kind, target, ckt=None, b=None):
    """Default symptom text of a fault (a netlist fault point can give its own)."""
    dev = str(target or '').split(':')[0]
    if kind == 'open_wire':
        w = (ckt.wires.get(target) if ckt is not None else None) or {}
        return _tr('线号 {no} 的导线断开：这根线后面的电路不得电', no=w.get('no') or target)
    if kind == 'loose_terminal':
        return _tr('{t} 端子松动：负载电流大时压降大，后面的元件可能不动作或时好时坏', t=target)
    if kind == 'contact_no_close':
        return _tr('{t} 触点该闭合时不闭合：所在回路断开', t=target)
    if kind == 'contact_welded':
        return _tr('{t} 触点熔焊：线圈断电后触点仍闭合，按停止也停不下来', t=target)
    if kind == 'coil_open':
        return _tr('{d} 线圈断路：线圈两端有电压但不吸合', d=dev)
    if kind == 'fuse_blown':
        return _tr('{d} 熔断：后面的电路没有电', d=dev)
    if kind == 'motor_phase_open':
        return _tr('{d} 缺相：起动时只嗡嗡响不转，运行中转速下降、电流增大，热继电器随后动作', d=dev)
    if kind == 'fr_tripped':
        return _tr('{d} 动作，常闭触点断开：控制电路不能起动', d=dev)
    if kind == 'fr_low':
        return _tr('{d} 整定电流过小：电动机正常运行一段时间后自行停车', d=dev)
    if kind == 'sq_misaligned':
        return _tr('{d} 移位：机构到位后行程开关不动作，不能自动停止或换向', d=dev)
    if kind == 'tc_secondary_open':
        return _tr('{t} 绕组断路：这组二次电压没有，由它供电的电路全部不工作', t=target)
    if kind == 'diode_open':
        return _tr('{t} 开路：整流输出电压约降到一半', t=target)
    if kind == 'short':
        return _tr('{a} 与 {b} 之间短路：通电后熔断器熔断', a=target, b=b or '')
    if kind == 'load_open':
        return _tr('{d} 断路：两端有电压但不工作', d=dev)
    if kind == 'miswire':
        w = (ckt.wires.get(target) if ckt is not None else None) or {}
        return _tr('线号 {no} 的导线接到了 {b}：信号跑到了别的点上', no=w.get('no') or target, b=b or '')
    if kind == 'sensor_wrong':
        return _tr('{d} 换成了型号不对的传感器：传感器自己的指示灯亮，PLC 输入却不对', d=dev)
    if kind == 'motor_jam':
        return _tr('{d} 拖动的机械卡阻：电流大，运行一段时间后热继电器动作', d=dev)
    return label(kind)
