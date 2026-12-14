"""Catalog entries of the sensor bench (7.0 S9), registered into control/catalog.py at import time (sim classes: parts.py).

Adds the part-number parameters to the four sensor types and the part sequence to the emitter. All defaults leave a cell
without them as it was: a sensor without a part number keeps its old behaviour.
"""
from __future__ import annotations

P = lambda label, t, default, unit='', help='', **kw: {'label': label, 't': t, 'default': default, 'unit': unit, 'help': help, **kw}  # noqa: E731

MODEL = P('传感器型号', 'text', '', help='传感器台的型号（如 IND-M18-8）：按型号的额定值和材质、颜色修正系数检测；空表示理想传感器（旧场景）')
OUT = P('输出类型', 'enum', 'pnp', options={'pnp': 'PNP（源型）', 'npn': 'NPN（漏型）'},
        help='三线制传感器的输出类型；PLC I/O 接线图按它画（不填按接线图的接法）')
BEAM = {'beam': P('光路', 'enum', 'retro', options={'retro': '反射板式', 'through': '对射式'}),
        'polar': P('偏振滤镜', 'bool', False, help='带偏振滤镜：亮面物体不会被当成反射板'),
        'clear': P('透明体检测', 'bool', False, help='透明体检测型：透明瓶子也能挡住光束'),
        'rated': P('额定检测距离', 'num', 3.0, 'm', '反射板（接收器）超过这个距离时收不到光')}
BG = {'bg': P('背景距离', 'num', 0.0, 'm', '光束方向上背景（导轨、机架）的距离；0 表示没有背景'),
      'bg_refl': P('背景反射率', 'num', 0.5, '', '背景相对白纸的反射率')}
SEQ = P('零件顺序', 'json', [], help='按顺序循环放出这些零件（不填按权重随机）；每项可加 dx / dy：这一件相对出料口的偏移 m')


def register(K):
    """K: the globals of control/catalog.py."""
    T = K['COMP_TYPES']
    for t in ('diffuse_sensor', 'retro_sensor', 'capacitive', 'inductive'):
        ps = T[t]['params']
        ps['model'] = MODEL
        ps['out'] = OUT
    T['retro_sensor']['params'].update(BEAM)
    T['diffuse_sensor']['params'].update(BG)
    T['emitter']['params']['sequence'] = SEQ
