"""场景库：vfactory/control/scenes/*.json（由 build.py 生成）。

    from vfactory.control import scenes
    scenes.list_scenes()                 # 摘要列表（不含参考答案）
    scenes.get_scene('s04_sort_color')   # 完整场景（含参考答案，老师/评分用）
    scenes.scene_plant(scene)            # 只含这个控制单元（+ 有单元入口/出口时的来料和出口）的独立工厂模型，给学生沙箱用

扩展包可以加自己的场景目录：scenes.add_dir(d, pattern)，d 是目录，或返回目录（或 None）的函数（每次列场景、找场景时都调用，
实训版用它按授权开关题库）；pattern 是目录里场景文件的通配符（默认 *.json）。英文映射同样在 <目录>/i18n/<场景>.en.json。
同名场景以核心自带的为准。
"""
from ...i18n import _tr, content
import copy
import fnmatch
import glob
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
_cache: dict = {}
DIRS: list = []                  # 扩展包的场景目录 [(目录或函数, 通配符)]


def add_dir(path, pattern='*.json'):
    """加一个场景目录。path 可以是函数（返回目录或 None：None 时这个目录里的场景不出现）。"""
    if not any(d is path and p == pattern for d, p in DIRS):
        DIRS.append((path, pattern))


def dirs():
    """[(目录, 通配符)]：核心自带的在前，再是扩展包的（函数在这里求值，返回 None 或不是目录的跳过）。"""
    out = [(HERE, '*.json')]
    for d, pat in list(DIRS):
        if callable(d):
            try:
                d = d()
            except Exception:                       # noqa: BLE001  扩展包出错不影响核心的场景
                d = None
        if d and os.path.isdir(d) and (d, pat) not in out:
            out.append((d, pat))
    return out


def scene_files():
    """{场景编号: 文件路径}（核心的在前，同名的以先找到的为准）。"""
    out = {}
    for d, pat in dirs():
        for p in sorted(glob.glob(os.path.join(d, '*.json'))):
            sid = os.path.basename(p)[:-5]
            if sid not in out and fnmatch.fnmatch(os.path.basename(p), pat):
                out[sid] = p
    return out


def scene_path(sid):
    """场景文件的路径；没有返回 None。"""
    name = f'{os.path.basename(str(sid))}.json'
    for d, pat in dirs():
        p = os.path.join(d, name)
        if fnmatch.fnmatch(name, pat) and os.path.exists(p):
            return p
    return None


def scene_ids():
    return list(scene_files())


def get_scene(sid):
    path = scene_path(sid)
    if not path:
        if str(sid).startswith('hmi_'):             # 7.0 触摸屏任务（vfactory/plc/hmi_tasks.py，同样不进场景列表）
            from ...plc import hmi_tasks
            return hmi_tasks.get_scene(sid)
        if str(sid).startswith('drive_'):           # 7.0 变频器任务（vfactory/drive/tasks.py，同样不进场景列表）
            from ...drive import tasks as drive_tasks
            return drive_tasks.get_scene(sid)
        if str(sid).startswith('daq_'):             # 7.2 数据采集任务（vfactory/daq/tasks.py，同样不进场景列表）
            from ...daq import tasks as daq_tasks
            return daq_tasks.get_scene(sid)
        if str(sid).startswith('circuit_'):         # 7.0 电气控制电路课（vfactory/circuit/scenes.py，不进上面的场景列表）
            from ...circuit import scenes as circuit_scenes
            return circuit_scenes.get_scene(sid)
        return None
    mt = os.path.getmtime(path)
    c = _cache.get(path)
    if not (c and c[0] == mt):
        with open(path, encoding='utf-8') as f:
            c = _cache[path] = (mt, json.load(f))
    s = content(copy.deepcopy(c[1]), path)          # display texts in the current language (i18n/<scene>.en.json)
    if s.get('circuit_layer'):                      # 7.0 E2：场景打开了电路层 → 单元里加一张按 I/O 表生成的 PLC 接线图
        from ...circuit import iodiagram
        iodiagram.add_layer(s['cell'], s['circuit_layer'])
    return s


def summary(s):
    comps = (s.get('cell') or {}).get('components') or []
    return {'id': s['id'], 'name': s['name'], 'level': s.get('level'), 'desc': s.get('desc', ''), 'io_count': len(s.get('io') or []),
            'comp_count': len(comps), 'types': sorted({c['type'] for c in comps}), 'faults': s.get('faults', []),
            'rules': [{k: r.get(k) for k in ('key', 'label', 'op', 'value', 'weight')} for r in (s.get('scoring') or {}).get('rules', [])],
            'has_ld': 'ld' in (s.get('reference') or {}), 'duration': (s.get('test') or {}).get('duration')}


def list_scenes():
    out = []
    for sid in scene_ids():
        s = get_scene(sid)
        if s:
            out.append(summary(s))
    out.sort(key=lambda x: (x.get('level') or 99, x['id']))
    return out


def public_scene(s, reference=False):
    """去掉参考答案（学生看到的版本）。"""
    d = copy.deepcopy(s)
    if not reference:
        d.pop('reference', None)
    return d


def scene_plant(s, title='', with_reference=False, speed=1):
    """场景 → 独立的 2.0 工厂模型：一个控制单元块 CELL1；单元里有入口/出口时再加来料和出口块。"""
    if isinstance(s, str):
        s = get_scene(s)
    cell = copy.deepcopy(s['cell'])
    cell['plc'] = copy.deepcopy(s.get('plc') or cell.get('plc') or {'mode': 'internal', 'scan_ms': 20})
    if with_reference and (s.get('reference') or {}).get('st'):
        cell['plc']['program'] = copy.deepcopy(s['reference']['st'])
        if isinstance(s['reference']['st'].get('sensor_cell'), dict):     # 7.0 S9 传感器台：参考答案的传感器设置和接线
            from ...sensors.bench import apply_cell_state
            apply_cell_state(cell, s['reference']['st']['sensor_cell'])
    L, W = (cell.get('size') or [8, 4])[:2]
    types = {c['type'] for c in cell.get('components') or []}
    fx, fy = L + 14, max(W + 8, 12)
    blocks = [{'id': 'CELL1', 'type': 'cell', 'name': s['name'], 'pos': [fx / 2, fy / 2], 'size': [L, W], 'rot': 0, 'node': [300, 120],
               'params': {'cell': cell}}]
    links = []
    if 'cell_entry' in types:
        feed = (s.get('test') or {}).get('feed') or {}
        blocks.append({'id': 'SRC', 'type': 'source', 'name': _tr('上游来料'), 'pos': [3, fy / 2], 'size': [3, 3], 'node': [40, 120],
                       'params': {'interval': str(feed.get('interval', 8))}})
        links.append({'id': 'L1', 'kind': 'material', 'from': 'SRC', 'from_port': 'out', 'to': 'CELL1', 'to_port': 'in'})
    if 'cell_exit' in types:
        blocks.append({'id': 'OUT', 'type': 'sink', 'name': _tr('下游'), 'pos': [fx - 3, fy / 2], 'size': [3, 3], 'node': [560, 80], 'params': {}})
        links.append({'id': 'L2', 'kind': 'material', 'from': 'CELL1', 'from_port': 'out', 'to': 'OUT', 'to_port': 'in'})
        if any(c.get('type') == 'cell_exit' and (c.get('params') or {}).get('port') == 'ng' for c in cell.get('components') or []):
            blocks.append({'id': 'NG', 'type': 'sink', 'name': _tr('不合格品'), 'pos': [fx - 3, fy / 2 + 4], 'size': [3, 3], 'node': [560, 200],
                           'params': {'scrap': True, 'scrap_cause': _tr('单元剔除')}})
            links.append({'id': 'L3', 'kind': 'material', 'from': 'CELL1', 'from_port': 'ng', 'to': 'NG', 'to_port': 'in'})
    m = {'version': 2,
            'plant': {'name': (title or s['name'])[:40], 'product': _tr('实训零件'), 'seed': 7, 'start': '2026-11-02T08:00:00', 'dt': 1.0, 'speed': speed,
                      'warmup_h': 0, 'floor': [fx, fy]},
            'areas': [{'name': _tr('实训区'), 'x': [0, fx], 'color': '#E3ECF2'}],
            'blocks': blocks, 'links': links, 'groups': [], 'notes': [], 'scene': s['id']}
    # 4.3：PLC 是独立设备——单元 CELL1 + PLC 块 PLC1（程序在 PLC1.params.program）+ 信号线 SIG1（单元的全部 I/O）
    from ...plc.migrate import migrate_model
    migrate_model(m)
    return m


# 教学模块按这些名字找构造函数
build_plant = plant_for_scene = standalone_plant = scene_plant
