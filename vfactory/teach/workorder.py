"""7.0 排故工单（框架开源，工单内容主要在实训版）。

一张工单 = 报修单（现象）+ 若干故障变体（每个学员按"作业 + 学员 + 第几次"抽一个，服务器复评能复现）+ 验收要求。
学员的流程（顺序不强制，评分看顺序）：
    接单 → 排查（看现象、监控 I/O、量、看程序）→ 判断（在整张图上点故障点 + 选原因）→ 断电、挂牌、验电 → 处理 → 摘牌送电 → 试车 → 维修记录 → 提交
全程记事件日志（wo_events），评分和回放都从日志来。

故障注册表：四类故障统一成 {cat, target, fault, ...}
    part     部件 / I/O 故障：CellSim.inject（7 种通用 + 7.0 的 consumable_out / torque_low）
    program  程序缺陷：给 PLC 里的程序打补丁（find → replace），学员改回来下载后才算排除
    circuit  电路故障：电路层（7.0 E）挂上后用 register_category 注册
    vfd      变频器参数：变频器（7.0 V）挂上后注册

工单 JSON（vfactory/teach/workorders/*.json；实训版用 add_dir 加自己的目录；老师在工单编辑器里编的存在 data/teach/workorders，见 wo_author.py）：
    {id, title, scene, level, minutes, skills[], report{from, time, text, image},
     start{run: true, warm_s: 40},                     接单时线体在跑：先空跑 warm_s 秒（不注入故障），再注入
     variants[{id, weight, title, inject[{cat, target, fault, find, replace}], answer{target, cause}, alt[{target, cause, credit}],
               fix{action: credit}, record{cause[], action[]}, path[标准路径步骤]}],
     verify{seconds, min_ok, zero[统计量]}, rubric{diagnose, fix, safety, test, record, time}}
"""
import copy
import glob
import hashlib
import json
import os
import random
import threading
import time

from ..i18n import _tr, content as _content
from . import db

HERE = os.path.dirname(os.path.abspath(__file__))
DIRS = [os.path.join(HERE, 'workorders')]

SCHEMA = """
create table if not exists wo_runs(id integer primary key, assignment_id integer, username text, pid text, wo text, variant text, attempt integer,
  mode text, status text, started_ts real, finished_ts real, sim0 real, score real, details text, record text, submission_id integer);
create index if not exists ix_wo_runs on wo_runs(assignment_id, username);
create table if not exists wo_events(id integer primary key, run_id integer, at_ts real, sim_t real, kind text, target text, data text);
create index if not exists ix_wo_events on wo_events(run_id);
"""
_ready = False
_lock = threading.Lock()


def ready():
    global _ready
    if not _ready:
        with _lock:
            if not _ready:
                db.ready()
                c = db.store.conn()
                with db.store._lock:
                    c.executescript(SCHEMA)
                    c.commit()
                _ready = True


def q(sql, args=(), one=False):
    ready()
    return db.q(sql, args, one)


def x(sql, args=()):
    ready()
    return db.x(sql, args)


# ======================================================================= 词汇：原因、处理动作
# 学员判断时选的"原因"（说法贴近现场），和注入的故障类型对应
CAUSES = {
    'sensor_dirty': {'label': '传感器脏污 / 被遮挡（一直检测不到）', 'kinds': ['sensor_stuck_off']},
    'sensor_loose': {'label': '传感器松动 / 偏位（信号时有时无）', 'kinds': ['sensor_flicker']},
    'sensor_failed_on': {'label': '传感器损坏（一直有信号）', 'kinds': ['sensor_stuck_on']},
    'wire_open': {'label': '线路断路（信号线 / 控制线断）', 'kinds': ['wire_break']},
    'mech_jam': {'label': '机械卡死', 'kinds': ['actuator_jam']},
    'drive_slow': {'label': '动作变慢 / 打滑 / 堵塞', 'kinds': ['actuator_slow']},
    'motor_trip': {'label': '电机过载、热继电器动作', 'kinds': ['motor_overload']},
    'supply_out': {'label': '物料用完（料液 / 瓶盖 / 标签）', 'kinds': ['consumable_out']},
    'torque_low': {'label': '扭矩不足（离合器打滑）', 'kinds': ['torque_low']},
    'prog_param': {'label': '程序参数错误（定时器、计数器、比较值）', 'kinds': ['prog_param']},
    'prog_logic': {'label': '程序逻辑错误', 'kinds': ['prog_logic']},
}
CAUSE_OF_KIND = {k: c for c, v in CAUSES.items() for k in v['kinds']}

# 处理动作：要不要先断电挂牌、现场用时（分钟，算进工单用时）、备件费用（元）
ACTIONS = {
    'clean': {'label': '清洁（擦镜头、清理遮挡）', 'loto': True, 'min': 2, 'cost': 0},
    'adjust': {'label': '调整位置并紧固', 'loto': True, 'min': 4, 'cost': 0},
    'replace': {'label': '更换备件', 'loto': True, 'min': 12, 'cost': 180},
    'rewire': {'label': '修复线路（查线、重新压接）', 'loto': True, 'min': 10, 'cost': 5},
    'repair': {'label': '机械维修（清理卡阻、更换磨损件、调整离合器）', 'loto': True, 'min': 15, 'cost': 60},
    'refill': {'label': '补充物料（换标签卷、加瓶盖、加料液）', 'loto': True, 'min': 3, 'cost': 0},
    'reset_trip': {'label': '复位热继电器', 'loto': False, 'min': 1, 'cost': 0},
    'edit_program': {'label': '修改 PLC 程序并下载', 'loto': False, 'min': 0, 'cost': 0},
}
# 每种故障：哪些处理动作能排除（信用分 0~1，1 = 最合适，小于 1 = 能修好但不是最好的办法，比如脏了直接换新）
FIXES = {
    'sensor_stuck_off': {'clean': 1.0, 'replace': 0.6},
    'sensor_flicker': {'adjust': 1.0, 'replace': 0.6},
    'sensor_stuck_on': {'replace': 1.0},
    'wire_break': {'rewire': 1.0, 'replace': 0.4},
    'actuator_jam': {'repair': 1.0, 'replace': 0.6},
    'actuator_slow': {'repair': 1.0, 'replace': 0.6},
    'motor_overload': {'reset_trip': 0.5, 'repair': 1.0},
    'consumable_out': {'refill': 1.0},
    'torque_low': {'repair': 1.0, 'replace': 0.6},
    'prog_param': {'edit_program': 1.0},
    'prog_logic': {'edit_program': 1.0},
}
# ★ 否决项（考试模式整卷不及格；练习模式重扣分并标红）
VETO = {'live_work': '未断电就动手处理（★）', 'no_verify': '断电后未验电就动手（★）', 'no_tag': '未挂牌就动手（★）'}
RUBRIC = {'diagnose': 25, 'fix': 20, 'safety': 20, 'test': 15, 'record': 10, 'time': 10}


# ======================================================================= 故障注册表
class PartFaults:
    """部件 / I/O 故障：直接用控制单元的故障注入。"""

    @staticmethod
    def inject(rt, f):
        """悄悄注入：不进单元事件日志、不进工厂日志（学员在日志里看到"注入故障：××"就等于告诉答案了）。"""
        from . import scenes
        st = scenes.cell(rt)
        sim = scenes._sim(st) if st else None
        if sim is None:
            return _tr('这个沙箱里没有控制单元')
        n = len(sim.events)
        err = sim.inject(f['target'], f['fault'])
        del sim.events[n:]
        return err or None

    @staticmethod
    def active(rt, f):
        from . import scenes
        return (f['target'], f['fault']) in set(scenes.active_faults(rt))

    @staticmethod
    def clear(rt, f):
        from . import scenes
        st = scenes.cell(rt)
        sim = scenes._sim(st) if st else None
        if sim is not None:
            clear_part(sim, f)


def clear_part(sim, f):
    """排除一个部件 / I/O 故障（处理动作对了时；工单编辑器的无界面试跑也用）。"""
    for d in (sim.faults, sim.io_faults):
        s = d.get(f['target'])
        if s:
            s.discard(f['fault'])
            if not s:
                d.pop(f['target'], None)
    sim.fault_since.clear()
    if f['fault'] == 'motor_overload':
        c = sim.comps.get(f['target'])
        if c is not None and hasattr(c, 'tripped'):
            c.tripped = False


def refill(sim, comp_id):
    """补充物料：换新标签卷 / 加满瓶盖。"""
    c = sim.comps.get(comp_id)
    if c is not None and hasattr(c, 'left'):
        c.left = int(c.p.get('roll') or 400)
    if c is not None and hasattr(c, 'caps'):
        c.caps = int(c.p.get('caps') or 500)


class ProgramFaults:
    """程序缺陷：在 PLC 现在的程序里把 find 换成 replace（比如延时 T#950MS → T#1500MS），重新下载运行。
    学员改回来并下载（程序里不再有 replace 那段）才算排除。"""

    @staticmethod
    def _src(prog):
        s = (prog or {}).get('source')
        return s if isinstance(s, str) else json.dumps(s, ensure_ascii=False)

    @staticmethod
    def inject(rt, f):
        from . import scenes
        prog = scenes.get_program(rt)
        if not prog or not isinstance(prog.get('source'), str) or f.get('find') not in prog['source']:
            return _tr('PLC 程序里找不到要改的内容：{v}', v=f.get('find'))
        prog = copy.deepcopy(prog)
        prog['source'] = prog['source'].replace(f['find'], f['replace'], 1)
        return load_program(rt, prog)

    @staticmethod
    def active(rt, f):
        from . import scenes
        prog = scenes.get_program(rt)
        return bool(prog) and f.get('replace') in ProgramFaults._src(prog)

    @staticmethod
    def clear(rt, f):
        pass                       # 程序缺陷只能学员自己改


CATEGORIES = {'part': PartFaults, 'program': ProgramFaults}


def register_category(name, handler):
    """电路层（circuit）、变频器（vfd）等后挂上的故障类：handler 有 inject(rt, f) → 错误文字或 None、active(rt, f) → bool、clear(rt, f)。"""
    CATEGORIES[name] = handler


def handler(f):
    return CATEGORIES.get(f.get('cat') or 'part')


def fault_kind(f):
    """注入的故障在"原因 / 处理"词汇里算哪一种。"""
    if (f.get('cat') or 'part') == 'program':
        return f.get('kind') or 'prog_param'
    return f.get('fault')


def load_program(rt, prog):
    """把程序下载进沙箱的 PLC 并运行（和学员点"下载"一样记进软 PLC 的存储）。"""
    from . import scenes
    p = scenes.plc_station(rt)
    if p is None or getattr(p, 'plc', None) is None:
        return _tr('沙箱里没有 PLC')
    try:
        p.wire(force=True)
    except Exception:                                   # noqa: BLE001
        pass
    r = p.plc.load(prog, cold=False, io=getattr(p, 'io', None))
    if not r.get('ok'):
        return _tr('程序编译不过：{e}', e=(r.get('errors') or [{}])[0].get('msg'))
    p.plc.run()
    try:
        from ..plc.api import upd
        upd(rt.pid, p, program=prog, downloaded=prog, run=True, mode='internal', downloaded_at=db.store.now())
    except Exception:                                   # noqa: BLE001
        pass
    return None


# ======================================================================= 工单定义
_defs: dict = {}
_defs_t = 0.0


def add_dir(path):
    if path not in DIRS:
        DIRS.append(path)
        _defs.clear()


def _load_all():
    global _defs_t
    if _defs and time.time() - _defs_t < 5:
        return _defs
    out = {}
    for d in DIRS:
        for p in sorted(glob.glob(os.path.join(d, '*.json'))):
            try:
                with open(p, encoding='utf-8') as f:
                    w = json.load(f)
                w.setdefault('id', os.path.basename(p)[:-5])
                w['_dir'] = d
                w['_src'] = p
                out[w['id']] = w
            except (OSError, ValueError):
                continue
    _defs.clear()
    _defs.update(out)
    _defs_t = time.time()
    return _defs


def get(wid):
    """工单定义（英文界面时文字按 workorders/i18n/<id>.en.json 换成英文，维修记录关键词也一样）。"""
    w = _load_all().get(wid)
    return _content(w, w.get('_src')) if w else None


def all_defs():
    return [_content(w, w.get('_src')) for w in _load_all().values()]


def summary(w):
    return {'id': w['id'], 'title': w.get('title'), 'scene': w.get('scene'), 'level': w.get('level'), 'minutes': w.get('minutes', 30),
            'skills': w.get('skills') or [], 'variants': len(w.get('variants') or []), 'report': (w.get('report') or {}).get('text', '')[:80]}


def pick_variant(w, aid, username, attempt):
    """按"作业 + 学员 + 第几次"确定地抽一个变体（权重 weight）。"""
    vs = w.get('variants') or []
    if not vs:
        return None
    seed = int(hashlib.sha256(f'{aid}:{username}:{attempt}:{w["id"]}'.encode()).hexdigest()[:12], 16)
    r = random.Random(seed)
    tot = sum(max(0.0, float(v.get('weight', 1))) for v in vs) or 1.0
    u = r.random() * tot
    acc = 0.0
    for v in vs:
        acc += max(0.0, float(v.get('weight', 1)))
        if u <= acc:
            return v
    return vs[-1]


def variant(w, vid):
    return next((v for v in w.get('variants') or [] if v.get('id') == vid), None)


def answer_of(v):
    """变体的标准答案：{target, cause}（没写时由第一个注入的故障推出来）。"""
    a = dict(v.get('answer') or {})
    f = (v.get('inject') or [{}])[0]
    a.setdefault('target', f.get('target'))
    a.setdefault('cause', CAUSE_OF_KIND.get(fault_kind(f)))
    return a


# ======================================================================= 运行记录
def run_of(aid, username):
    return q("select * from wo_runs where assignment_id=? and username=? order by id desc limit 1", (aid, username), one=True)


def run_by_id(rid):
    return q('select * from wo_runs where id=?', (rid,), one=True)


def events(rid):
    rows = q('select * from wo_events where run_id=? order by id', (rid,))
    for r in rows:
        r['data'] = db.jl(r['data'], {})
    return rows


def log_event(run, kind, target=None, sim_t=None, **data):
    x('insert into wo_events(run_id, at_ts, sim_t, kind, target, data) values(?,?,?,?,?,?)',
      (run['id'], time.time(), sim_t, kind, target, json.dumps(data, ensure_ascii=False, default=str)))


def active_run_for_pid(pid):
    """沙箱上有没有进行中的工单（防泄露：进行中时封掉故障列表、参考答案、讲解、AI 助教、演示）。"""
    r = q("select id from wo_runs where pid=? and status='active' order by id desc limit 1", (pid,), one=True)
    return r['id'] if r else None


def active_run_for_user(username):
    r = q("select id from wo_runs where username=? and status='active' order by id desc limit 1", (username,), one=True)
    return r['id'] if r else None


# ======================================================================= 状态（由事件推出来）
def state_of(evs):
    """从事件日志推出现在的状态：电源、挂牌、验电、判断次数、处理、试车、记录。"""
    s = {'accepted': False, 'power': True, 'tag': False, 'verified': False, 'diagnoses': [], 'fixes': [], 'tests': [], 'record': None,
         'vetoes': [], 'cost': 0, 'field_min': 0, 'testing': None}
    for e in evs:
        k, d = e['kind'], e['data'] or {}
        if k == 'accept':
            s['accepted'] = True
        elif k == 'power':
            s['power'] = bool(d.get('on'))
            if s['power']:
                s['verified'] = False
        elif k == 'tag':
            s['tag'] = bool(d.get('on'))
        elif k == 'verify_dead':
            s['verified'] = not s['power']
        elif k == 'diagnose':
            s['diagnoses'].append({'target': e['target'], 'cause': d.get('cause'), 'ok': d.get('ok'), 'near': d.get('near'), 'at': e['at_ts']})
        elif k == 'fix':
            s['fixes'].append({'target': e['target'], 'action': d.get('action'), 'effect': d.get('effect'), 'credit': d.get('credit', 0),
                               'vetoes': d.get('vetoes') or [], 'at': e['at_ts']})
            s['vetoes'] += d.get('vetoes') or []
            s['cost'] += d.get('cost') or 0
            s['field_min'] += d.get('min') or 0
        elif k == 'test_start':
            s['testing'] = {'at': e['at_ts'], 'sim': e['sim_t'], 'base': d.get('base') or {}}
        elif k == 'test_end':
            s['tests'].append(d)
            s['testing'] = None
        elif k == 'record':
            s['record'] = d
    return s


# ======================================================================= 评分
def _kw_hit(text, kws):
    t = (text or '').replace(' ', '').lower()
    return any(k.replace(' ', '').lower() in t for k in kws or [])


def score_run(w, v, run, evs, now=None):
    """按事件日志打分 → {score, max, details[{key, label, got, weight, text}], vetoes[], passed}。"""
    rub = dict(RUBRIC)
    rub.update(w.get('rubric') or {})
    s = state_of(evs)
    ans = answer_of(v)
    det = []

    # 1 判断：第一次就对满分；每次判错扣 1/5；部件对原因错算"接近"
    ds = s['diagnoses']
    first_ok = next((i for i, d in enumerate(ds) if d['ok']), None)
    if first_ok is None:
        g = 0.0
        txt = _tr('没有判断出故障点和原因') if not ds else _tr('判断了 {n} 次，都不对', n=len(ds))
    else:
        g = max(0.2, 1.0 - 0.2 * first_ok)
        txt = _tr('第 {n} 次判断正确', n=first_ok + 1)
    det.append({'key': 'diagnose', 'label': _tr('故障判断（故障点 + 原因）'), 'weight': rub['diagnose'], 'got': round(rub['diagnose'] * g, 1), 'text': txt})

    # 2 处理：排除故障的那次处理的信用分；多做的无效处理每次扣 2 分；没判断就动手扣一半
    fx = s['fixes']
    good = next((f for f in fx if f['effect'] == 'fixed'), None)
    if good is None:
        g, txt = 0.0, _tr('故障没有排除')
    else:
        g = float(good.get('credit') or 0)
        wasted = sum(1 for f in fx if f['effect'] != 'fixed')
        g = max(0.0, g - 2.0 * wasted / max(1, rub['fix']))
        txt = _tr('用"{a}"排除了故障', a=ACTIONS.get(good['action'], {}).get('label', good['action']))
        if g < 1:
            txt += _tr('（不是最合适的办法，或做了 {n} 次无效处理）', n=wasted) if wasted else _tr('（能修好，但不是最合适的办法）')
        if first_ok is None or ds[first_ok]['at'] > good['at']:
            g *= 0.5
            txt += _tr('；动手前没有判断清楚')
    det.append({'key': 'fix', 'label': _tr('处理方法'), 'weight': rub['fix'], 'got': round(rub['fix'] * g, 1), 'text': txt,
                'cost': s['cost']})

    # 3 安全：每次违规扣一半；★ 项列出来
    vet = sorted(set(s['vetoes']))
    g = 1.0 if not vet else max(0.0, 1.0 - 0.5 * len([f for f in fx if f['vetoes']]))
    if s['power'] is False or s['tag']:
        g = max(0.0, g - 0.25)
    txt = _tr('断电、挂牌、验电后才动手，试车前摘牌送电') if g >= 1 else _tr('；').join(VETO.get(k, k) for k in vet) or _tr('交单时没有摘牌送电')
    det.append({'key': 'safety', 'label': _tr('安全规范'), 'weight': rub['safety'], 'got': round(rub['safety'] * g, 1), 'text': txt})

    # 4 试车：故障排除以后做过一次合格的试车
    t_ok = next((t for t in s['tests'] if t.get('ok') and good is not None and t.get('at', 0) >= good['at']), None)
    g = 1.0 if t_ok else 0.0
    last = s['tests'][-1] if s['tests'] else None
    txt = (_tr('试车合格：{n} 瓶合格品，异常 0', n=t_ok.get('good')) if t_ok else
           (_tr('试车不合格：{m}', m=last.get('msg')) if last else _tr('没有试车')))
    det.append({'key': 'test', 'label': _tr('试车验证'), 'weight': rub['test'], 'got': round(rub['test'] * g, 1), 'text': txt})

    # 5 维修记录：四栏都写了（各至少 4 个字）+ 原因、处理写到点子上
    rec = s['record'] or {}
    rk = v.get('record') or {}
    parts = [len((rec.get(k) or '').strip()) >= 4 for k in ('phenomenon', 'cause', 'action', 'prevention')]
    g = 0.5 * sum(parts) / 4
    g += 0.25 if _kw_hit(rec.get('cause'), rk.get('cause')) else 0
    g += 0.25 if _kw_hit(rec.get('action'), rk.get('action')) else 0
    txt = _tr('没写维修记录') if not s['record'] else _tr('写了 {n}/4 栏', n=sum(parts))
    det.append({'key': 'record', 'label': _tr('维修记录'), 'weight': rub['record'], 'got': round(rub['record'] * g, 1), 'text': txt})

    # 6 用时：现场动作用时也算进去；限时内满分，到 2 倍限时降到 0
    lim = float(w.get('minutes') or 30)
    end = run.get('finished_ts') or now or time.time()
    mins = (end - (run.get('started_ts') or end)) / 60 + s['field_min']
    g = 1.0 if mins <= lim else max(0.0, 1.0 - (mins - lim) / lim)
    det.append({'key': 'time', 'label': _tr('用时'), 'weight': rub['time'], 'got': round(rub['time'] * g, 1),
                'text': _tr('{m} 分钟（含现场作业 {f} 分钟），限时 {lim} 分钟', m=round(mins, 1), f=s['field_min'], lim=int(lim)), 'minutes': round(mins, 1)})

    mx = sum(d['weight'] for d in det)
    sc = sum(d['got'] for d in det)
    exam = (run.get('mode') == 'exam')
    if exam and vet:
        sc = 0.0
    return {'score': round(sc, 1), 'max': mx, 'details': det, 'vetoes': [VETO.get(k, k) for k in vet], 'veto_fail': bool(exam and vet),
            'cost': s['cost'], 'fixed': good is not None, 'diagnosed': first_ok is not None}


# ======================================================================= 接口
def submit_run(a, w, sp, run, username, rt=None, by=None):
    """交单：按事件日志评分，记进提交（成绩册、教学控制台和普通作业一样）。学员点"交单"和考试收卷（by = 收卷）都走这里。"""
    from .rubric import apply as rubric_apply           # 7.0 T3：老师调过这个任务的评分权重，按新权重算
    log_event(run, 'submit', **({'by': by} if by else {}))
    now = time.time()
    x("update wo_runs set finished_ts=? where id=?", (now, run['id']))
    run = run_by_id(run['id'])
    v = variant(w, run['variant'])
    r = score_run(w, v, run, events(run['id']), now)
    late = 1 if a['due'] and db.store.now()[:16] > a['due'] else 0
    details = {'max': r['max'], 'details': [{'key': d['key'], 'kind': 'wo', 'label': d['label'], 'weight': d['weight'], 'got': d['got'], 'points': d['got'], 'value': d['got'],
                                             'ok': d['got'] >= d['weight'] - 1e-6, 'text': d['text']} for d in r['details']],
               'vetoes': r['vetoes'], 'veto_fail': r['veto_fail'], 'cost': r['cost'], 'wo': w['id'], 'variant': v['id'], 'run': run['id'],
               'raw_score': r['score']}
    sc = round(r['score'] / (r['max'] or 100) * 100, 1)
    sid = db.x('insert into submissions(assignment_id,username,created,status,program,late,trial,source,auto_score,details) values(?,?,?,?,?,?,?,?,?,?)',
               (a['id'], username, db.store.now(), 'scored', json.dumps({'kind': 'workorder', 'run': run['id']}), late,
                1 if a.get('_teacher') else 0, 'collect' if by else 'workorder', sc, json.dumps(details, ensure_ascii=False, default=str)))
    s2 = rubric_apply(a, sid)
    sc = sc if s2 is None else s2
    x("update wo_runs set status='submitted', score=?, details=?, submission_id=? where id=?",
      (sc, json.dumps(r, ensure_ascii=False, default=str), sid, run['id']))
    if rt is not None:
        sim = _sim_of(rt)
        if sim is not None:
            sim.power_off = False
    return run_by_id(run['id'])


def _sim_of(rt):
    from . import scenes
    st = scenes.cell(rt)
    return scenes._sim(st) if st else None


def _comp_of_target(rt, target):
    """I/O 点 → 它所属的部件编号（部件本身返回自己）。"""
    sim = _sim_of(rt)
    if sim is None:
        return target
    e = sim.io_by_name.get(target)
    return e.get('comp') if e else target


def _same_target(rt, picked, want):
    """同一个故障点：完全相同，或者一个是部件、一个是这个部件上的 I/O 点（点部件或点它的信号都算找对了地方）。"""
    if not picked or not want:
        return False
    if picked == want:
        return True
    return _comp_of_target(rt, want) == picked or _comp_of_target(rt, picked) == want


def _stats(rt):
    from . import scenes
    return scenes.stats(rt) or {}


def _get_path(d, path):
    cur = d
    for k in str(path).split('.'):
        if not isinstance(cur, dict):
            return 0
        cur = cur.get(k)
    return cur if isinstance(cur, (int, float)) else 0


def test_counts(sim, st, vc, base, t0):
    """试车结果：(合格品增量, {必须为 0 的统计: 增量})。断电前就在线上的瓶子跟踪丢了，送电后进错箱不算：只算试车开始（t0）后上线的。"""
    good = _get_path(st, vc['good']) - base.get(vc['good'], 0)
    bad = {k: round(_get_path(st, k) - base.get(k, 0), 3) for k in vc['zero']}
    if 'sorted_wrong' in bad and sim is not None:
        bad['sorted_wrong'] = sum(1 for e in sim.events if e.get('kind') == 'wrong' and (e.get('born') if e.get('born') is not None else e['t']) >= t0 - 0.01)
    return good, bad


def verify_cfg(w):
    v = dict(w.get('verify') or {})
    v.setdefault('seconds', 60)
    v.setdefault('good', 'bins.R_OK.ok')
    v.setdefault('min_ok', 4)
    v.setdefault('zero', ['sorted_wrong'])
    return v


def targets(rt):
    """排故时可以点的东西：整张图上的全部部件和全部 I/O 点（不是从几个候选里选）。"""
    sim = _sim_of(rt)
    if sim is None:
        return []
    from ..control import catalog as K
    out = []
    for c in sim.comps.values():
        out.append({'id': c.id, 'kind': 'comp', 'type': c.type, 'label': (c.d.get('label') or K.COMP_TYPES.get(c.type, {}).get('label', c.type)),
                    'pos': [round(c.x, 3), round(c.y, 3)]})
    for e in sim.io:
        out.append({'id': e['name'], 'kind': 'io', 'comp': e.get('comp'), 'dir': e.get('dir'), 'addr': e.get('addr'), 'label': e.get('comment') or e['name']})
    out.append({'id': 'PLC', 'kind': 'program', 'label': _tr('PLC 程序')})
    return out


def register(app, mgr):
    from fastapi import Body, HTTPException, Request
    from . import scenes
    from .api import me, need_assignment, need_class, need_task, need_teacher, pid_for

    def pool():
        return mgr.teach_pool

    def _need_wo(a):
        if a.get('kind') != 'workorder':
            raise HTTPException(400, _tr('这不是排故工单作业'))
        sp = a.get('spec') or {}
        w = get(sp.get('wo'))
        if not w:
            raise HTTPException(404, _tr('没有这张工单：{v}', v=sp.get('wo')))
        return w, sp

    def _rt(u, aid):
        rt = mgr.sandboxes.get(pid_for(u['username'], aid))
        if rt is None:
            raise HTTPException(400, _tr('先接单（进入现场）'))
        rt.touch()
        return rt

    def _active(u, a):
        r = run_of(a['id'], u['username'])
        if not r or r['status'] != 'active':
            raise HTTPException(400, _tr('没有进行中的工单：先接单'))
        return r

    def _view(a, w, sp, run, rt, teacher=False):
        evs = events(run['id']) if run else []
        s = state_of(evs)
        v = variant(w, run['variant']) if run else None
        d = {'wo': {**summary(w), 'report': w.get('report') or {}}, 'mode': sp.get('mode') or 'practice',
             'causes': [{'id': k, 'label': c['label']} for k, c in CAUSES.items()],
             'actions': [{'id': k, **a_} for k, a_ in ACTIONS.items()], 'verify': verify_cfg(w),
             'run': None}
        if run:
            d['run'] = {'id': run['id'], 'status': run['status'], 'attempt': run['attempt'], 'started_ts': run['started_ts'],
                        'minutes': round(((run['finished_ts'] or time.time()) - (run['started_ts'] or time.time())) / 60 + (s['field_min'] or 0), 1),
                        'power': s['power'], 'tag': s['tag'], 'verified': s['verified'], 'diagnoses': len(s['diagnoses']),
                        'diagnosed': any(x['ok'] for x in s['diagnoses']), 'fixed': any(f['effect'] == 'fixed' for f in s['fixes']),
                        'testing': s['testing'] is not None, 'tests': s['tests'], 'record': s['record'], 'cost': s['cost'],
                        'field_min': s['field_min'], 'log': [_ev_public(e) for e in evs][-60:]}
            from .api import blind
            if run['status'] == 'submitted' and not teacher and blind(a, run['username']):
                d['run']['blind'] = True                   # 7.0 X：考试里的工单：收卷前不显示得分和标准答案
            elif run['status'] == 'submitted':
                d['run']['result'] = _relabel(db.jl(run['details'], {}), w, v, run, evs)
                d['run']['answer'] = {**answer_of(v), 'cause_label': CAUSES.get(answer_of(v).get('cause'), {}).get('label')} if v else None
        if rt is not None:
            d['targets'] = targets(rt)
        if teacher and v:
            d['variant'] = {'id': v['id'], 'title': v.get('title'), 'answer': answer_of(v)}
        return d

    def _relabel(res, w, v, run, evs):
        """存下来的细则文字是交单时的语言：按事件重算一遍，换成现在看的人的语言（分数仍用存的）。"""
        if not v or not res:
            return res
        try:
            fresh = {x['key']: x for x in score_run(w, v, run, evs, run['finished_ts'])['details']}
        except Exception:
            return res
        for dd in res.get('details') or []:
            f = fresh.get(dd.get('key'))
            if f is not None:
                dd['label'], dd['text'] = f['label'], f['text']
        return res

    def _ev_public(e):
        d = e['data'] or {}
        out = {'kind': e['kind'], 'target': e['target'], 'at': e['at_ts'], 'sim': e['sim_t']}
        for k in ('cause', 'action', 'on', 'what', 'msg', 'effect', 'ok', 'near', 'good', 'vetoes'):
            if k in d:
                out[k] = d[k]
        return out

    @app.get('/api/teach/workorders')
    async def wo_list(request: Request):
        u = need_teacher(request)
        from .wo_author import visible                  # 7.0 T7：老师编的工单只给本单位看
        return {'workorders': [{**summary(w), 'authored': bool(w.get('_owner')), 'mine': w.get('_owner') == u['username']}
                               for w in all_defs() if visible(u, w)],
                'causes': CAUSES, 'actions': ACTIONS}

    @app.get('/api/teach/assignments/{aid}/wo')
    async def wo_get(aid: int, request: Request):
        u = me(request)
        a = need_assignment(u, aid)
        w, sp = _need_wo(a)
        rt = mgr.sandboxes.get(pid_for(u['username'], aid))
        return _view(a, w, sp, run_of(aid, u['username']), rt)

    @app.post('/api/teach/assignments/{aid}/wo/accept')
    async def wo_accept(aid: int, request: Request, body: dict = Body(default={})):
        """接单：建（或重建）现场沙箱、按"作业 + 学员 + 第几次"抽故障变体、开线、注入故障。restart = 放弃当前这次重新开。"""
        u = me(request)
        a = need_assignment(u, aid)
        w, sp = _need_wo(a)
        t = need_task(a)
        cur = run_of(aid, u['username'])
        if cur and cur['status'] == 'active' and not (body or {}).get('restart'):
            rt = await pool().ensure(u['username'], a, t)
            return _view(a, w, sp, cur, rt)
        if cur and cur['status'] == 'active':
            x("update wo_runs set status='abandoned', finished_ts=? where id=?", (time.time(), cur['id']))
        n = q('select count(*) n from wo_runs where assignment_id=? and username=?', (aid, u['username']), one=True)['n']
        if a.get('max_subs') and not a['_teacher'] and n >= int(a['max_subs']):
            raise HTTPException(400, _tr('这张工单最多做 {n} 次', n=a['max_subs']))
        v = pick_variant(w, aid, u['username'], n + 1)
        if a['_teacher'] and (body or {}).get('variant'):            # 老师试做：可以指定变体
            v = variant(w, body['variant']) or v
        if v is None:
            raise HTTPException(500, _tr('工单没有故障变体'))
        rt = await pool().reset(u['username'], a, t, clear_program=True)
        sim = _sim_of(rt)
        rid = x('insert into wo_runs(assignment_id, username, pid, wo, variant, attempt, mode, status, started_ts, sim0) values(?,?,?,?,?,?,?,?,?,?)',
                (aid, u['username'], rt.pid, w['id'], v['id'], n + 1, sp.get('mode') or 'practice', 'active', time.time(), sim.t if sim else 0))
        run = run_by_id(rid)
        errs = []
        for f in v.get('inject') or []:
            h = handler(f)
            e = h.inject(rt, f) if h else _tr('不认识的故障类：{c}', c=f.get('cat'))
            if e:
                errs.append(e)
        st = w.get('start') or {}
        if st.get('run', True) and sim is not None and 'START' in sim.comps:
            sim.panel('START', 'press')
        log_event(run, 'accept', sim_t=sim.t if sim else None, variant=v['id'], errors=errs)
        return _view(a, w, sp, run, rt)

    @app.post('/api/teach/assignments/{aid}/wo/observe')
    async def wo_observe(aid: int, request: Request, body: dict = Body(...)):
        """排查过程（给回放用）：看了哪个部件、开了 I/O 监控 / 趋势 / 程序、量了什么。"""
        u = me(request)
        a = need_assignment(u, aid)
        run = _active(u, a)
        rt = mgr.sandboxes.get(pid_for(u['username'], aid))
        sim = _sim_of(rt) if rt else None
        what = str(body.get('what') or 'look')[:20]
        log_event(run, 'observe', target=str(body.get('target') or '')[:60] or None, sim_t=sim.t if sim else None, what=what,
                  value=body.get('value'))
        return {'ok': True}

    @app.post('/api/teach/assignments/{aid}/wo/diagnose')
    async def wo_diagnose(aid: int, request: Request, body: dict = Body(...)):
        """判断：故障点（整张图上任意部件 / I/O 点 / PLC 程序）+ 原因。练习模式马上告诉对错；考试模式只记录。"""
        u = me(request)
        a = need_assignment(u, aid)
        w, sp = _need_wo(a)
        run = _active(u, a)
        rt = _rt(u, aid)
        tgt, cause = str(body.get('target') or ''), str(body.get('cause') or '')
        if cause not in CAUSES:
            raise HTTPException(400, _tr('请选择故障原因'))
        v = variant(w, run['variant'])
        ans = answer_of(v)
        ok = _same_target(rt, tgt, ans['target']) and cause == ans['cause']
        credit = 1.0 if ok else 0.0
        if not ok:
            for alt in v.get('alt') or []:
                if _same_target(rt, tgt, alt.get('target')) and cause == alt.get('cause'):
                    ok, credit = True, float(alt.get('credit', 0.8))
        near = (not ok) and _same_target(rt, tgt, ans['target'])
        sim = _sim_of(rt)
        log_event(run, 'diagnose', target=tgt, sim_t=sim.t if sim else None, cause=cause, ok=ok, near=near, credit=credit)
        if (sp.get('mode') or 'practice') == 'exam':
            return {'ok': None, 'msg': _tr('已记录你的判断')}
        if ok:
            return {'ok': True, 'msg': _tr('判断正确。按安全规程断电、挂牌、验电后再处理。')}
        return {'ok': False, 'near': near,
                'msg': _tr('故障点找对了，但原因不对：再看看现象（信号是一直没有、时有时无，还是动作慢？）') if near
                else _tr('不是这里。回到现象：哪个信号或动作和正常时不一样？')}

    @app.post('/api/teach/assignments/{aid}/wo/power')
    async def wo_power(aid: int, request: Request, body: dict = Body(...)):
        """主电源：断开 / 送电。挂着牌不能送电。"""
        u = me(request)
        a = need_assignment(u, aid)
        run = _active(u, a)
        rt = _rt(u, aid)
        on = bool(body.get('on'))
        s = state_of(events(run['id']))
        if on and s['tag']:
            raise HTTPException(400, _tr('还挂着"禁止合闸"牌：先摘牌再送电'))
        sim = _sim_of(rt)
        if sim is not None:
            sim.power_off = not on
            sim.log(_tr('主电源送电') if on else _tr('主电源断开'), kind='power')
        log_event(run, 'power', sim_t=sim.t if sim else None, on=on)
        return {'ok': True, 'power': on}

    @app.post('/api/teach/assignments/{aid}/wo/tag')
    async def wo_tag(aid: int, request: Request, body: dict = Body(...)):
        """挂牌上锁 / 摘牌（只有断电时才能挂）。"""
        u = me(request)
        a = need_assignment(u, aid)
        run = _active(u, a)
        rt = _rt(u, aid)
        on = bool(body.get('on'))
        s = state_of(events(run['id']))
        if on and s['power']:
            raise HTTPException(400, _tr('先断开主电源，再挂牌上锁'))
        sim = _sim_of(rt)
        log_event(run, 'tag', sim_t=sim.t if sim else None, on=on)
        return {'ok': True, 'tag': on}

    @app.post('/api/teach/assignments/{aid}/wo/verify_dead')
    async def wo_verify(aid: int, request: Request):
        """验电：确认已经没电（断电后、动手前）。"""
        u = me(request)
        a = need_assignment(u, aid)
        run = _active(u, a)
        rt = _rt(u, aid)
        sim = _sim_of(rt)
        dead = bool(sim is not None and sim.power_off)
        log_event(run, 'verify_dead', sim_t=sim.t if sim else None, dead=dead)
        return {'ok': True, 'dead': dead, 'msg': _tr('验电：无电压，可以作业') if dead else _tr('验电：有电！先断开主电源')}

    @app.post('/api/teach/assignments/{aid}/wo/fix')
    async def wo_fix(aid: int, request: Request, body: dict = Body(...)):
        """处理：对某个部件 / I/O 点做一个处理动作。动作对了故障排除；不对没效果（白花时间和备件钱）。要断电挂牌验电的动作没做到记 ★。"""
        u = me(request)
        a = need_assignment(u, aid)
        w, sp = _need_wo(a)
        run = _active(u, a)
        rt = _rt(u, aid)
        tgt, act = str(body.get('target') or ''), str(body.get('action') or '')
        if act not in ACTIONS or act == 'edit_program':
            raise HTTPException(400, _tr('请选择处理动作（改程序请直接在 PLC 编程窗口里改并下载）'))
        meta = ACTIONS[act]
        s = state_of(events(run['id']))
        vet = []
        if meta['loto']:
            if s['power']:
                vet.append('live_work')
            else:
                if not s['tag']:
                    vet.append('no_tag')
                if not s['verified']:
                    vet.append('no_verify')
        v = variant(w, run['variant'])
        effect, credit = 'none', 0.0
        for f in v.get('inject') or []:
            h = handler(f)
            if h is None or not h.active(rt, f):
                continue
            if not _same_target(rt, tgt, f['target']):
                continue
            c = FIXES.get(fault_kind(f), {}).get(act)
            if c:
                h.clear(rt, f)
                effect, credit = 'fixed', float(c)
                break
        sim = _sim_of(rt)
        if effect == 'fixed' and act == 'refill' and sim is not None:     # 换了新标签卷 / 加满瓶盖
            refill(sim, _comp_of_target(rt, tgt))
        log_event(run, 'fix', target=tgt, sim_t=sim.t if sim else None, action=act, effect=effect, credit=credit, vetoes=vet,
                  cost=meta['cost'], min=meta['min'])
        exam = (sp.get('mode') or 'practice') == 'exam'
        msg = _tr('已{a}', a=meta['label'])
        if vet:
            msg += _tr('。安全违规：{v}', v=_tr('；').join(VETO[k] for k in vet))
        if not exam:
            msg += _tr('。设备好像正常了，送电试车确认。') if effect == 'fixed' else _tr('。处理完了，但故障好像还在。')
        return {'ok': True, 'effect': None if exam else effect, 'vetoes': [VETO[k] for k in vet], 'msg': msg}

    def _metric_label(k):
        from ..control.scoring import KEY_CN
        from ..control.sim import METRIC_CN
        lab = KEY_CN.get(k) or METRIC_CN.get(k)
        return _tr(lab) if lab else k

    def _program_fixed(run, w, rt):
        """程序缺陷：学员自己改程序下载后（程序里不再有缺陷那段），补记一次"修改程序"处理。"""
        v = variant(w, run['variant'])
        evs = events(run['id'])
        if any(e['kind'] == 'fix' and (e['data'] or {}).get('effect') == 'fixed' for e in evs):
            return
        for f in v.get('inject') or []:
            if (f.get('cat') or 'part') != 'program':
                continue
            if not ProgramFaults.active(rt, f):
                sim = _sim_of(rt)
                log_event(run, 'fix', target='PLC', sim_t=sim.t if sim else None, action='edit_program', effect='fixed', credit=1.0, vetoes=[], cost=0, min=0)
                return

    @app.post('/api/teach/assignments/{aid}/wo/test')
    async def wo_test(aid: int, request: Request, body: dict = Body(...)):
        """试车：phase=start 记下起点（要先摘牌送电、按启动让线跑起来）；phase=end 看这段时间里的合格品和异常。"""
        u = me(request)
        a = need_assignment(u, aid)
        w, sp = _need_wo(a)
        run = _active(u, a)
        rt = _rt(u, aid)
        sim = _sim_of(rt)
        s = state_of(events(run['id']))
        vc = verify_cfg(w)
        _program_fixed(run, w, rt)
        if body.get('phase') == 'start':
            if s['tag'] or not s['power']:
                raise HTTPException(400, _tr('试车前先摘牌、送电'))
            st = _stats(rt)
            base = {k: _get_path(st, k) for k in [vc['good']] + list(vc['zero'])}
            log_event(run, 'test_start', sim_t=sim.t if sim else None, base=base)
            return {'ok': True, 'msg': _tr('开始试车：按启动让线跑起来，至少观察 {n} 秒（仿真时间）。只看试车开始后上线的瓶子', n=vc['seconds'])}
        if s['testing'] is None:
            raise HTTPException(400, _tr('还没开始试车'))
        el = (sim.t if sim else 0) - (s['testing']['sim'] or 0)
        if el < vc['seconds'] - 0.5:
            raise HTTPException(400, _tr('试车时间不够：已经 {a} 秒，至少 {b} 秒', a=int(el), b=vc['seconds']))
        st = _stats(rt)
        good, bad = test_counts(sim, st, vc, s['testing']['base'], s['testing']['sim'] or 0)
        v = variant(w, run['variant'])
        left = [f for f in v.get('inject') or [] if handler(f) and handler(f).active(rt, f)]
        ok = good >= vc['min_ok'] and not any(bad.values()) and not left
        if ok:
            msg = _tr('试车合格：{n} 瓶合格品，没有异常', n=int(good))
        elif left:
            msg = _tr('故障还在：设备没有恢复正常')
        elif good < vc['min_ok']:
            msg = _tr('合格品只有 {n} 件（至少 {m} 件）：线跑起来了吗？', n=int(good), m=vc['min_ok'])
        else:
            msg = _tr('有异常：{v}', v=_tr('，').join(f'{_metric_label(k)} {val:g}' for k, val in bad.items() if val))
        log_event(run, 'test_end', sim_t=sim.t if sim else None, ok=ok, good=int(good), bad=bad, msg=msg, at=time.time())
        return {'ok': ok, 'good': int(good), 'bad': bad, 'msg': msg}

    @app.post('/api/teach/assignments/{aid}/wo/record')
    async def wo_record(aid: int, request: Request, body: dict = Body(...)):
        """维修记录：故障现象、原因、处理、预防措施。"""
        u = me(request)
        a = need_assignment(u, aid)
        run = _active(u, a)
        rec = {k: str(body.get(k) or '')[:1000] for k in ('phenomenon', 'cause', 'action', 'prevention')}
        log_event(run, 'record', **rec)
        x('update wo_runs set record=? where id=?', (json.dumps(rec, ensure_ascii=False), run['id']))
        return {'ok': True}

    @app.post('/api/teach/assignments/{aid}/wo/submit')
    async def wo_submit(aid: int, request: Request):
        """交单：按事件日志评分，记进提交（成绩册、教学控制台和普通作业一样）。"""
        u = me(request)
        a = need_assignment(u, aid)
        w, sp = _need_wo(a)
        run = _active(u, a)
        rt = mgr.sandboxes.get(pid_for(u['username'], aid))
        if rt is not None:
            _program_fixed(run, w, rt)
        run = submit_run(a, w, sp, run, u['username'], rt)
        return _view(a, w, sp, run, rt)

    def collect_run(a, username):
        """7.0 X：考试收卷：这个学员这张工单还在做（进行中）就按现在的事件日志交单评分；没接单 → None。"""
        w, sp = _need_wo(a)
        run = run_of(a['id'], username)
        if not run or run['status'] != 'active':
            return None
        rt = mgr.sandboxes.get(pid_for(username, a['id']))
        if rt is not None:
            _program_fixed(run, w, rt)
        return submit_run(a, w, sp, run, username, rt, by='collect')

    app.state.teach_collect_wo = collect_run

    @app.get('/api/teach/wo/runs/{rid}/replay')
    async def wo_replay(rid: int, request: Request):
        """路径回放：事件时间轴（每一步的目标在图上高亮）+ 标准答案 + 评分。学员只能看自己交过的；老师看本班的。"""
        u = me(request)
        run = run_by_id(rid)
        if not run:
            raise HTTPException(404, _tr('没有这次工单记录'))
        a = need_assignment(u, run['assignment_id'])
        teacher = a['_teacher']
        if not teacher and (run['username'] != u['username'] or run['status'] != 'submitted'):
            raise HTTPException(403, _tr('交单以后才能回放'))
        w, sp = _need_wo(a)
        v = variant(w, run['variant'])
        evs = events(rid)
        t0 = run['started_ts'] or (evs[0]['at_ts'] if evs else 0)
        steps = []
        for e in evs:
            p = _ev_public(e)
            p['t'] = round(e['at_ts'] - t0, 1)
            steps.append(p)
        res = _relabel(db.jl(run['details'], None), w, v, run, evs) or (score_run(w, v, run, evs) if v else None)
        from . import scenes as sc_
        s = sc_.load_scene(w.get('scene'))
        return {'run': {k: run[k] for k in ('id', 'username', 'status', 'attempt', 'mode', 'score', 'started_ts', 'finished_ts')},
                'wo': {**summary(w), 'report': w.get('report') or {}}, 'answer': {**answer_of(v), 'title': v.get('title')} if v else None,
                'path': v.get('path') if v and (teacher or run['status'] == 'submitted') else None, 'steps': steps, 'result': res,
                'cell': (s or {}).get('cell'), 'io': [{'name': e.get('name'), 'comp': e.get('comp')} for e in (s or {}).get('io') or []], 'causes': {k: c['label'] for k, c in CAUSES.items()}, 'actions': {k: a_['label'] for k, a_ in ACTIONS.items()}}

    @app.get('/api/teach/assignments/{aid}/wo/runs')
    async def wo_runs(aid: int, request: Request):
        """老师：每个学员最近一次工单（进行到哪一步、判断次数、用时、得分、★）。"""
        u = need_teacher(request)
        a = need_assignment(u, aid, teacher=True)
        w, sp = _need_wo(a)
        out = []
        for name in db.members(a['class_id']):
            r = run_of(aid, name)
            if not r:
                out.append({'username': name, 'status': 'none'})
                continue
            s = state_of(events(r['id']))
            step = ('submitted' if r['status'] == 'submitted' else 'record' if s['record'] else 'test' if s['tests'] or s['testing']
                    else 'fix' if s['fixes'] else 'loto' if s['tag'] or not s['power'] else 'diagnose' if s['diagnoses'] else 'investigate')
            out.append({'username': name, 'run': r['id'], 'status': r['status'], 'step': step, 'attempt': r['attempt'], 'variant': r['variant'],
                        'diagnoses': len(s['diagnoses']), 'diagnosed': any(d['ok'] for d in s['diagnoses']),
                        'fixed': any(f['effect'] == 'fixed' for f in s['fixes']), 'vetoes': sorted(set(s['vetoes'])),
                        'minutes': round(((r['finished_ts'] or time.time()) - (r['started_ts'] or time.time())) / 60 + (s['field_min'] or 0), 1), 'score': r['score']})
        return {'wo': summary(w), 'rows': out}

    @app.post('/api/teach/workorders/publish')
    async def wo_publish(request: Request, body: dict = Body(...)):
        """发布工单作业：{class_id, wo, title?, due?, mode: practice|exam, max_subs?}。工单作业关 AI 助教、关提示。"""
        u = need_teacher(request)
        cid = int(body.get('class_id') or 0)
        need_class(u, cid)
        w = get(body.get('wo'))
        from .wo_author import visible
        if not w or not visible(u, w):
            raise HTTPException(404, _tr('没有这张工单'))
        mode = 'exam' if body.get('mode') == 'exam' else 'practice'
        title = str(body.get('title') or w.get('title') or w['id'])[:80]
        aid = db.x('insert into assignments(class_id,scene,title,descr,due,faults,start_faults,hints,tutor,status,teacher,created,updated,'
                   'max_subs,kind,spec) values(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                   (cid, w.get('scene'), title, str(body.get('descr') or '')[:2000], body.get('due') or None, '[]', '[]', 0, 0, 'published',
                    u['username'], db.store.now(), db.store.now(), int(body['max_subs']) if body.get('max_subs') else None, 'workorder',
                    json.dumps({'wo': w['id'], 'mode': mode}, ensure_ascii=False)))
        return {'ok': True, 'id': aid}
