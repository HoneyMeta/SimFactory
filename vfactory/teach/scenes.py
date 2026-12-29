"""教学与控制层 / 软 PLC 之间的桥：场景库、沙箱工厂模型、评分、学生程序、故障注入、实时 I/O。

场景文件：vfactory/control/scenes/*.json（控制层负责编写）。这里只读，学生看到的版本去掉参考答案。
控制层（vfactory/control）和软 PLC（vfactory/plc）的函数名以它们的实现为准，这里集中做适配，教学其余代码只调这里。
"""
from ..i18n import _tr
import copy
import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCENE_DIR = os.path.join(ROOT, 'control', 'scenes')
_cache: dict = {}


# ---------------- 场景库 ----------------
def _files():
    """场景文件：核心自带的（SCENE_DIR）和扩展包用 control.scenes.add_dir 加的目录（授权关掉时那些目录不出现）。"""
    from ..control import scenes as cs
    return list(cs.scene_files().values())


def load_scene(sid):
    from ..control import scenes as cs
    path = cs.scene_path(sid)
    if not path:
        try:
            from ..control import scenes as cs          # 控制层也可以在代码里定义场景
            s = cs.get_scene(sid) if hasattr(cs, 'get_scene') else None
            if s:
                return s
        except Exception:
            pass
        return None
    mt = os.path.getmtime(path)
    c = _cache.get(path)
    from ..i18n import content                  # display texts in the current language (control/scenes/i18n/<scene>.en.json)
    if c and c[0] == mt:
        return _layer(content(c[1], path))
    with open(path, encoding='utf-8') as f:
        s = json.load(f)
    s.setdefault('id', os.path.basename(path)[:-5])
    _cache[path] = (mt, s)
    return _layer(content(s, path))


_titles: dict = {}       # (场景, 语言) → (文件时间, 英文对照的时间, 名称)


def title_of(sid):
    """场景的名称；没有这个场景返回 None。只取名称，不加载整个场景（作业列表一次要取几十个名称）。"""
    from ..control import scenes as cs
    from ..i18n import content, content_map_path, lang
    path = cs.scene_path(sid)
    mt = mm = 0
    if path:
        mt = os.path.getmtime(path)
        try:
            mm = os.path.getmtime(content_map_path(path))
        except OSError:
            pass
    k = (path or str(sid), lang())
    c = _titles.get(k)
    if c and c[0] == mt and c[1] == mm:
        return c[2]
    if path:
        r = _cache.get(path)
        if not (r and r[0] == mt):
            with open(path, encoding='utf-8') as f:
                s = json.load(f)
            s.setdefault('id', os.path.basename(path)[:-5])
            r = _cache[path] = (mt, s)
        name = name_of(content({x: r[1].get(x) for x in ('id', 'name', 'title')}, path))
    else:
        s = load_scene(sid)                     # 代码里定义的场景（变频器、触摸屏、电路任务）
        if not s:
            return None
        name = name_of(s)
    _titles[k] = (mt, mm, name)
    return name


def _layer(s):
    """7.0 E2: a scene with the circuit layer on gets the PLC I/O wiring diagram in its cell (as control.scenes.get_scene does)."""
    if not s.get('circuit_layer'):
        return s
    from ..circuit import iodiagram
    s = {**s, 'cell': copy.deepcopy(s.get('cell') or {})}
    iodiagram.add_layer(s['cell'], s['circuit_layer'])
    return s


def scene_ids():
    from ..control import scenes as cs
    return list(cs.scene_files())


def task_ids():
    """能布置成作业、放进考试的全部场景编号：场景库里的文件，加上代码里定义的变频器任务和触摸屏任务。
    列出场景和检查场景要用同一份清单（考试向导列得出、保存时却说没有，就是两边用了不同的清单）。"""
    out = scene_ids()
    try:                                                  # 7.0 变频器任务（vfactory/drive/tasks.py）
        from ..drive import tasks as drive_tasks
        out += [i for i in drive_tasks.scene_ids() if i not in out]
    except Exception:                                     # noqa: BLE001
        pass
    try:                                                  # 7.0 触摸屏任务（vfactory/plc/hmi_tasks.py）
        from ..plc import hmi_tasks
        out += [i for i in hmi_tasks.scene_ids() if i not in out]
    except Exception:                                     # noqa: BLE001
        pass
    return out


def _get(s, *keys, default=None):
    for k in keys:
        if isinstance(s, dict) and s.get(k) not in (None, ''):
            return s[k]
    return default


def name_of(s):
    return _get(s, 'name', 'title', default=s.get('id'))


def cell_of(s):
    return _get(s, 'cell', 'cell_def', default={}) or {}


def io_of(s):
    return _get(s, 'io', 'io_table', default=None) or cell_of(s).get('io') or []


def task_md(s):
    return _get(s, 'task_md', 'task', 'taskbook', 'brief', 'markdown', default='')


def rules_of(s):
    r = _get(s, 'scoring', 'rules', 'score', default=[])
    if isinstance(r, dict):
        r = r.get('rules') or r.get('items') or []
    return r


def _fault_cn(comp, kind):
    """场景里没写名字的故障：用中文故障名，如"M1：电机过载跳闸"。"""
    try:
        from ..control.catalog import FAULTS
    except Exception:
        FAULTS = {}
    k = FAULTS.get(kind, kind or '')
    return _tr('{comp}：{k}', comp=comp, k=k) if comp else k


def faults_of(s):
    """可注入故障清单 → [{comp, kind, label}]"""
    out = []
    for f in _get(s, 'faults', 'fault_list', default=[]) or []:
        if isinstance(f, str):
            out.append({'comp': None, 'kind': f, 'label': _fault_cn(None, f)})
        elif isinstance(f, dict):
            out.append({'comp': f.get('comp') or f.get('component'), 'kind': f.get('kind') or f.get('fault'),
                        'label': f.get('label') or f.get('name') or f.get('desc') or _fault_cn(f.get('comp') or f.get('component'), f.get('kind') or f.get('fault'))})
    return out


def hints_of(s):
    h = _get(s, 'hints', default=[]) or []
    return [h] if isinstance(h, str) else list(h)


def reference_of(s):
    return _get(s, 'reference', 'solution', 'reference_program', 'answer', default=None)


def summary(s):
    return {'id': s['id'], 'name': name_of(s), 'level': _get(s, 'level', 'difficulty', 'order', default=None),
            'desc': _get(s, 'desc', 'summary', 'description', default=''), 'faults': faults_of(s), 'io_count': len(io_of(s)),
            'rules': [{'key': r.get('key'), 'label': r.get('label') or r.get('key'), 'weight': r.get('weight')} for r in rules_of(s) if isinstance(r, dict)],
            'has_reference': reference_of(s) is not None}


def list_scenes():
    out = []
    for sid in task_ids():
        try:
            out.append(summary(load_scene(sid)))
        except Exception as e:                            # noqa: BLE001
            out.append({'id': sid, 'name': sid, 'error': str(e)})
    out.sort(key=lambda x: (x.get('level') if isinstance(x.get('level'), (int, float)) else 999, x['id']))
    return out


_wiring: dict = {}       # 语言 → (网表文件和时间, 清单)


def list_wiring():
    """能布置成作业的接线任务（circuit/wiring.py），发布向导里排在 PLC 场景后面；不在 task_ids() 里：考试和课程编辑器只用有程序的场景。"""
    out = []
    try:
        from ..circuit import netlist, scenes as cs, wiring
        from ..i18n import lang
        sig = [(f.path, f.stat().st_mtime) for d in netlist.search_dirs() if os.path.isdir(d) for f in os.scandir(d) if f.is_file()]
        c = _wiring.get(lang())
        if c and c[0] == sig:
            return copy.deepcopy(c[1])
        for t in wiring.tasks():
            s = cs.get_scene(cs.PREFIX + t['key'], t)
            if is_wiring(s):
                out.append({**summary(s), 'wiring': t['n']})
    except Exception:                                     # noqa: BLE001
        import logging
        logging.getLogger('vfactory.teach').exception('wiring tasks')
        return out
    out.sort(key=lambda x: (x.get('level') or 99, x['id']))
    _wiring[lang()] = (sig, copy.deepcopy(out))
    return out


def list_daq():
    """能布置成作业的数据采集任务（daq/tasks.py），发布向导里排在接线任务后面；和接线任务一样不在 task_ids() 里。"""
    from ..daq import tasks
    out = [{**summary(s), 'daq': len(s['daq_task']['points'])} for s in map(tasks.get_scene, tasks.scene_ids())]
    return sorted(out, key=lambda x: (x.get('level') or 99, x['id']))


def public_scene(s, hints=True):
    """学生看到的场景：任务书、I/O 表、评分规则、提示（老师允许时）；不含参考答案。"""
    return {'id': s['id'], 'name': name_of(s), 'task_md': task_md(s), 'io': io_of(s),
            'rules': [{k: r.get(k) for k in ('key', 'label', 'op', 'value', 'weight', 'desc', 'how', 'goal') if k != 'goal' or r.get('goal')} for r in rules_of(s) if isinstance(r, dict)],
            'hints': hints_of(s) if hints else [], 'level': _get(s, 'level', 'difficulty', default=None)}


# ---------------- 沙箱工厂模型 ----------------
def plant_cfg(s, title=''):
    """场景 → 独立的 2.0 工厂模型（只含这个控制单元）。优先用控制层提供的构造函数。"""
    cfg = None
    try:
        from ..control import scenes as cs
        for fn in ('scene_plant', 'build_plant', 'plant_for_scene', 'scene_model', 'standalone_plant'):
            if hasattr(cs, fn):
                cfg = getattr(cs, fn)(s)
                break
    except ImportError:
        pass
    if cfg is None:
        cfg = {'version': 2, 'plant': {'name': name_of(s), 'seed': 7, 'start': '2026-11-02T07:00:00', 'dt': 1.0, 'speed': 1, 'warmup_h': 0,
                                       'floor': [20, 12]},
               'areas': [{'name': _tr('实训区'), 'x': [0, 20], 'color': '#E3ECF2'}],
               'blocks': [{'id': 'CELL1', 'type': 'cell', 'name': name_of(s), 'pos': [4, 4], 'size': cell_of(s).get('size', [8, 4]),
                           'params': {'cell': copy.deepcopy(cell_of(s))}}],
               'links': [], 'groups': [], 'notes': []}
    cfg = copy.deepcopy(cfg)
    cfg.setdefault('plant', {})
    cfg['plant']['warmup_h'] = 0
    if title:
        cfg['plant']['name'] = title[:40]
    cfg['plant'].pop('modbus_port', None)
    return cfg


# ---------------- 运行中的控制单元 ----------------
def cells(rt):
    """工厂里的控制单元块（Station 对象）列表。"""
    return [st for st in list(rt.plant.stations.values()) if st.cfg.get('type') == 'cell' or st.kind == 'cell'
            or (getattr(st, 'kind', '') == 'device' and getattr(st, 'twin', None) is not None)]     # 6.0 实体设备块（带虚拟替身）


def cell(rt, bid=None):
    cs = cells(rt)
    if bid:
        cs = [c for c in cs if c.id == bid]
    return cs[0] if cs else None


def _sim(st):
    """控制单元块上的 CellSim（有 inputs/apply_outputs 的那个属性）。"""
    for k in ('sim', 'cellsim', 'cs'):
        v = getattr(st, k, None)
        if v is not None and hasattr(v, 'apply_outputs'):
            return v
    for v in vars(st).values():
        if hasattr(v, 'apply_outputs') and hasattr(v, 'inputs'):
            return v
    return None


def _plc(st):
    """站上的 PLC 运行时（PlcStation.plc，或者还没迁移的旧单元内置 PlcRuntime / 外接代理，都有 scan）。"""
    for k in ('plc', 'runtime', 'plc_rt'):
        v = getattr(st, k, None)
        if v is not None and hasattr(v, 'scan'):
            return v
    for v in vars(st).values():
        if hasattr(v, 'scan') and hasattr(v, 'state') and not hasattr(v, 'apply_outputs'):
            return v
    return None


# ---------------- 4.3：PLC 是独立的块（通过信号线控制单元） ----------------
def plcs(rt):
    """工厂里的 PLC 块（PlcStation）列表。"""
    return [st for st in rt.plant.all_stations() if getattr(st, 'kind', '') == 'plc']


def plc_station(rt, bid=None):
    """学生编程的对象：控制单元 bid（不给时第一个控制单元）的 PLC 块；bid 本身是 PLC 块时就是它。
    没迁移的旧单元（自己带 PLC）返回单元本身；都没有返回 None。"""
    if bid:
        st = rt.plant.find(bid)
        if st is not None and getattr(st, 'kind', '') == 'plc':
            return st
    c = cell(rt, bid)
    if c is not None:
        from ..plc.migrate import plc_of_cell
        p = plc_of_cell(rt.plant, c.id)
        if p is not None:
            return p
        if _plc(c) is not None:
            return c
    if not bid:
        ps = plcs(rt)
        return ps[0] if ps else None
    return None


def plc_info(rt, bid=None):
    """给前端和助教：{id, name, state, devices:[{id, name}]}（学生编程的 PLC 块，以及它通过信号线控制哪些设备）。"""
    p = plc_station(rt, bid)
    if p is None:
        return None
    devs = list(getattr(p, 'devices', None) or []) if getattr(p, 'kind', '') == 'plc' else [p.id]
    rp = _plc(p)
    v = getattr(rp, 'state', None) if rp is not None else None
    return {'id': p.id, 'name': getattr(p, 'name', p.id), 'state': v if isinstance(v, str) else None,
            'devices': [{'id': d, 'name': getattr(rt.plant.find(d), 'name', d)} for d in devs]}


def io_values(rt, bid=None):
    """当前 I/O：{name: value}（输入 + 输出）。"""
    st = cell(rt, bid)
    if st is not None and getattr(st, 'kind', '') == 'device':         # 实体 / 替身都写在 IO/<点名> 上
        try:
            return {n: st.tags['IO/' + n].value for n in st.points if 'IO/' + n in st.tags}
        except Exception:
            return {}
    sim = _sim(st) if st else None
    if sim is None:
        return {}
    try:
        if hasattr(sim, 'io_values'):
            return dict(sim.io_values())
        d = dict(sim.inputs())
        d.update(getattr(sim, 'outputs', {}) or {})
        return d
    except Exception:
        return {}


def stats(rt, bid=None):
    st = cell(rt, bid)
    sim = _sim(st) if st else None
    try:
        return sim.stats() if sim is not None else {}
    except Exception:
        return {}


def plc_state(rt, bid=None):
    """控制单元（不给时第一个）的 PLC 状态：RUN / STOP / HALT / ERROR…；没有 PLC 返回 None。4.3 起读控制它的 PLC 块。"""
    p = plc_station(rt, bid)
    rp = _plc(p) if p is not None else None
    v = getattr(rp, 'state', None) if rp is not None else None
    return v if isinstance(v, str) else None


def inject(rt, comp, kind, bid=None):
    st = cell(rt, bid)
    sim = _sim(st) if st else None
    if sim is None:
        return _tr('这个沙箱里没有控制单元')
    try:
        r = sim.inject(comp, kind)
    except Exception as e:
        return _tr('注入失败：{e}', e=e)
    if isinstance(r, str) and r:
        return r
    rt.plant.log(st.id, 'inject', _tr('注入故障：{comp} {kind}', comp=comp, kind=kind))
    return None


def active_faults(rt, bid=None):
    """控制单元里当前生效的故障 [(部件, 故障类型)]。"""
    st = cell(rt, bid)
    sim = _sim(st) if st else None
    if sim is None or not hasattr(sim, 'fault_list'):
        return []
    try:
        return [(f['comp'], f['kind']) for f in sim.fault_list()]
    except Exception:
        return []


def clear_one(rt, comp, bid=None):
    st = cell(rt, bid)
    sim = _sim(st) if st else None
    if sim is not None and hasattr(sim, 'clear_faults'):
        sim.clear_faults(comp)


def components(rt, bid=None):
    """单元里的部件（排故时让学生选）：[{id, type, label}]"""
    st = cell(rt, bid)
    sim = _sim(st) if st else None
    out = []
    for c in (getattr(sim, 'comps', {}) or {}).values():
        out.append({'id': c.id, 'type': getattr(c, 'type', ''), 'label': (getattr(c, 'd', {}) or {}).get('label') or c.id})
    return out


def clear_faults(rt, bid=None):
    st = cell(rt, bid)
    sim = _sim(st) if st else None
    if sim is not None and hasattr(sim, 'clear_faults'):
        sim.clear_faults()
        rt.plant.log(st.id, 'inject', _tr('清除全部故障'))


def get_program(rt, bid=None):
    """_get_program；单元里有变频器时，学生在变频器面板上设的参数也是作业的一部分：放在程序的 'vf_cell' 键里一起交
    （评分时 control/scoring.py 把它写回单元，见 vfactory/drive/parts.py；程序哈希不含这个键）。"""
    prog = _get_program(rt, bid)
    if not isinstance(prog, dict):
        return prog
    try:
        from ..drive.parts import capture
        c = cell(rt, bid)
        for st in ([c] if c is not None else cells(rt)):
            vfc = capture(_sim(st))
            if vfc:
                prog = dict(prog)
                prog['vf_cell'] = vfc
                break
    except Exception:                                     # noqa: BLE001  取不到变频器参数也照常交程序
        pass
    try:                                                  # 7.0 S9 传感器台：选的型号、调的距离和 PLC 接线图上的接线放在 'sensor_cell' 键里一起交
        from ..sensors.bench import capture as _sensor_capture
        c = cell(rt, bid)
        for st in ([c] if c is not None else cells(rt)):
            sc = _sensor_capture(getattr(st, 'cell_def', None))
            if sc:
                prog = dict(prog)
                prog['sensor_cell'] = sc
                break
    except Exception:                                     # noqa: BLE001
        pass
    try:                                                  # 7.0 触摸屏任务：学生做的画面（'task'）放在 'hmi' 键里一起交
        if str((getattr(rt, 'cfg', None) or {}).get('scene') or '').startswith('hmi_'):
            from ..plc import hmi_tasks
            doc = hmi_tasks.submitted(rt)
            if doc:
                prog = dict(prog)
                prog['hmi'] = doc
    except Exception:                                     # noqa: BLE001
        pass
    return prog


def is_wiring(s):
    """接线课（vfactory/circuit/wiring.py）：没有 PLC，交的是接线。"""
    return bool((s or {}).get('wiring_task')) and (s.get('plc') or {}).get('mode') == 'none'


def is_daq(s):
    """数据采集课（vfactory/daq/tasks.py）：没有 PLC，交的是采集网关的配置。"""
    return bool((s or {}).get('daq_task')) and (s.get('plc') or {}).get('mode') == 'none'


def bench_kind(s):
    """没有 PLC 的课交什么：'wiring' 接线 / 'daq' 采集配置；'' = 普通 PLC 课，交程序。"""
    return 'wiring' if is_wiring(s) else 'daq' if is_daq(s) else ''


def bench(s):
    """没有 PLC 的课的评分模块（circuit/wiring.py 或 daq/tasks.py），两边都有 work / is_work / install / full_work / score。"""
    k = bench_kind(s)
    if k == 'daq':
        from ..daq import tasks
        return tasks
    if k == 'wiring':
        from ..circuit import wiring
        return wiring
    return None


def bench_work(rt, s, bid=None):
    """没有 PLC 的课里学生做好的东西 {'wiring': …} / {'daq': …}；还没动手时返回 None。"""
    return bench(s).work(getattr(cell(rt, bid), 'cell_def', None), s)


def wiring_work(rt, s, bid=None):
    """接线课里学生接的线 {'wiring': {add, remove}}；还没动过接线时返回 None。"""
    from ..circuit import wiring
    return wiring.work(getattr(cell(rt, bid), 'cell_def', None), s)


def review_cfg(task, title, art):
    """老师复核一次提交用的沙箱：(工厂模型, 要装进 PLC 的程序)。接线课、采集课把学生做的装进模型，没有程序。"""
    cfg = task.plant_cfg(title)
    b = bench(task.scene)
    if b is not None and b.is_work(art):
        b.install(cfg, art, task.scene)
        return cfg, None
    return cfg, {'CELL1': art}


def _get_program(rt, bid=None):
    """学生当前的 PLC 程序（bid：控制单元或 PLC 块编号，不给时第一个控制单元的 PLC）：
    优先取最后下载到 PLC 的那份（软 PLC 的存储 data/plc/<沙箱>/cells/<PLC 块>.json；迁移来的 PLC 还没有自己的记录时读原单元的），
    没下载过取工程里保存的程序，再没有取 PLC 块里的内联程序（场景自带的）。"""
    p = plc_station(rt, bid)
    if p is None:
        return None
    rec = {}
    try:
        from ..plc.api import saved_of
        rec = saved_of(rt.pid, p) or {}
    except ImportError:
        try:
            from ..plc import store as ps
            rec = ps.load(rt.pid, 'cells', p.id, {}) or {}
        except ImportError:
            pass
    from ..plc import project as P                        # 7.0：多块项目原样给出（6.0 形状的给 6.0 程序）
    for k in ('downloaded', 'program'):
        x = P.record_get(rec, k)
        if P.has_code(x):
            return x
    if getattr(p, 'kind', '') == 'plc':
        v = p.cfg.get('project') if P.is_project(p.cfg.get('project')) else p.cfg.get('program')
    else:                                                 # 没迁移的旧单元：单元定义里的内联程序
        v = ((p.cfg.get('cell') or {}).get('plc') or {}).get('program')
    return copy.deepcopy(v) if P.has_code(v) else None


def plc_id_of_cfg(cfg):
    """工厂模型（还没建厂）里第一个控制单元的 PLC 块编号（信号线另一头的 plc 块）；没有返回 None。"""
    blocks = {b.get('id'): b for b in (cfg or {}).get('blocks') or []}
    for b in blocks.values():
        if b.get('type') not in ('cell', 'device'):
            continue
        for l in (cfg or {}).get('links') or []:
            if l.get('kind') == 'signal' and b['id'] in (l.get('from'), l.get('to')):
                o = l['to'] if l.get('from') == b['id'] else l.get('from')
                if (blocks.get(o) or {}).get('type') == 'plc':
                    return o
    return None


def program_targets(rt):
    """作业里要交的程序：[(控制单元编号, PLC 块)]，每个控制单元一项（作业包按单元编号存，兼容 4.2 的包）。"""
    out = []
    for c in cells(rt):
        p = plc_station(rt, c.id)
        if p is not None:
            out.append((c.id, p))
    return out


def forget_program(pid):
    """删除沙箱时一并删掉它在软 PLC 存储里的程序。"""
    import shutil
    try:
        from ..plc import store as ps
        d = os.path.join(ps.ROOT, pid)
        if ps.safe_id(pid) and os.path.isdir(d):
            shutil.rmtree(d, ignore_errors=True)
    except ImportError:
        pass


# ---------------- 评分 ----------------
def overlay_scene(s, lesson):
    """4.6 老师做的 PLC 课在场景上的改动（声明式）：rubric = 只用这些评分项；tests = 追加的测试步骤（和场景 test.steps 同格式）；
    extra_rules = 追加的评分项（key 对应 tests 里某个 check 的 key，或某个统计量）。没有改动时原样返回。
    课里写了 brief_md / hints 时，任务书和提示用课里的（接线课、采集课只换开头的说明，后面的要求和做法是系统写的）；没写就用场景自带的。"""
    if not s or not lesson:
        return s
    own, tips = str(lesson.get('brief_md') or '').strip(), [str(h) for h in lesson.get('hints') or [] if str(h).strip()]
    if not own and not tips and not any(lesson.get(k) is not None for k in ('rubric', 'tests', 'extra_rules')):
        return s
    s = copy.deepcopy(s)
    if own and is_wiring(s):
        from ..circuit.scenes import task_text
        own = task_text(str(lesson.get('title') or name_of(s)), own, s['wiring_task']['n'])
    if own and is_daq(s):
        from ..daq.tasks import task_text
        own = task_text(str(lesson.get('title') or name_of(s)), own, s['daq_task'])
    if own:
        s['task_md'] = own
    if tips:
        s['hints'] = tips
    if not any(lesson.get(k) is not None for k in ('rubric', 'tests', 'extra_rules')):
        return s
    rs = [r for r in rules_of(s) if isinstance(r, dict)]
    if lesson.get('rubric') is not None:
        keep = set(lesson.get('rubric') or [])
        rs = [r for r in rs if r.get('key') in keep]
    rs += [copy.deepcopy(r) for r in lesson.get('extra_rules') or [] if isinstance(r, dict)]
    s['scoring'] = {'rules': rs}
    s.pop('rules', None)
    if lesson.get('tests'):
        t = s.setdefault('test', {})
        t['steps'] = list(t.get('steps') or []) + [copy.deepcopy(x) for x in lesson['tests'] if isinstance(x, dict)]
        last = max([float(x.get('t', 0)) + float(x.get('within', 0) or 0) + float(x.get('hold', 0) or 0) for x in lesson['tests'] if isinstance(x, dict)] + [0])
        t['duration'] = max(float(t.get('duration', 120)), last + 2)
    return s


def score_bench_job(scene_id, work, overlay=None, language=None):
    """接线课、采集课的评分（进程池里跑）。明细里带数字的句子没法在显示时再翻译，按交卷人的界面语言生成。"""
    from .. import i18n
    with i18n.use(language or i18n.default_lang()):
        s = load_scene(scene_id)
        if s and overlay:
            s = overlay_scene(s, overlay)
        if not s or not bench_kind(s):
            return {'ok': False, 'error': _tr('没有场景 {scene_id}', scene_id=scene_id), 'score': 0, 'max': 100, 'details': []}
        return normalize_result(bench(s).score(s, work))


score_wiring_job = score_bench_job                        # 7.1.2 的名字


def score_job(scene_id, program, overlay=None):
    """在进程池里跑：用学生程序把场景从头跑一遍，按评分规则打分。返回 {score, max, details:[...], stats, ok, error?}
    overlay：老师做的课对场景的改动（rubric / tests / extra_rules，见 overlay_scene）。"""
    s = load_scene(scene_id)
    if s and overlay:
        s = overlay_scene(s, overlay)
    if not s:
        return {'ok': False, 'error': _tr('没有场景 {scene_id}', scene_id=scene_id), 'score': 0, 'max': 100, 'details': []}
    if bench_kind(s):                                     # 接线课：接线对照 + 通电试车；采集课：按配置采一遍，和设备的真实值比
        return score_bench_job(scene_id, program, overlay)
    try:
        from ..control import scoring
    except ImportError as e:
        return {'ok': False, 'error': _tr('评分引擎不可用：{e}', e=e), 'score': 0, 'max': 100, 'details': []}
    for fn in ('score_scene', 'score_program', 'evaluate', 'score', 'run_scoring'):
        if hasattr(scoring, fn):
            r = getattr(scoring, fn)(s, program)
            return normalize_result(r)
    return {'ok': False, 'error': _tr('评分引擎没有可调用的函数'), 'score': 0, 'max': 100, 'details': []}


def normalize_result(r):
    if not isinstance(r, dict):
        return {'ok': False, 'error': _tr('评分结果格式不对'), 'score': 0, 'max': 100, 'details': []}
    out = dict(r)
    out.setdefault('ok', True)
    out['score'] = float(out.get('score', out.get('total', 0)) or 0)
    out['max'] = float(out.get('max', out.get('max_score', 100)) or 100)
    out['details'] = out.get('details') or out.get('items') or out.get('rules') or []
    return out


# ---------------- 发布前检查：任务书和评分是否对得上 ----------------
def _bigrams(t):
    import re as _re
    cn = ''.join(_re.findall(_tr('[一-龥A-Za-z0-9_]'), t or ''))
    return {cn[i:i + 2] for i in range(len(cn) - 1)}


def check_scene(s):
    """返回提醒列表：评分项在任务书正文里找不到对应的要求；任务书说"不要求"的内容却被评分。（启发式，给老师发布前看）"""
    import re as _re
    if bench_kind(s):                                     # 任务书和评分项都是系统生成的（circuit/wiring.py、daq/tasks.py）
        return []
    md = task_md(s) or ''
    body = _re.split(r'#+\s*(?:评分|Scoring|Grading)', md)[0]
    body_bg = _bigrams(body)
    out = []
    sentences = [x for x in _re.split(r'[。；\n]|(?<=[.;])\s', body) if x.strip()]
    for r in rules_of(s):
        if not isinstance(r, dict):
            continue
        lab = _re.sub(r'[≥≤=<>]+\s*[\d.]+.*$', '', str(r.get('label') or r.get('key') or '')).strip()
        bg = _bigrams(lab)
        if len(bg) >= 2 and len(bg & body_bg) / len(bg) < 0.3:
            out.append(_tr('评分项「{lab}」在任务书正文里没有对应的要求句', lab=lab))
        for sen in sentences:
            if any(w in sen for w in (_tr('不要求'), _tr('不需要'), _tr('不用做'), _tr('不考核'))) and len(bg) >= 2 and len(bg & _bigrams(sen)) / len(bg) >= 0.4:
                out.append(_tr('任务书写着「{v}」，但评分里有「{lab}」', v=sen.strip()[:40], lab=lab))
    return out
