"""7.0 T1 班级看板：一个班 40 人，每人现在在做哪个任务、到了哪一步、这一步多久了、是不是卡住了。

GET /api/teach/classes/{cid}/board
  → {class, assignments, rows: [...], counts, stuck_min, ms}
  每行：username, name, online, seen, cur {aid, title, kind, seq} | null,
        step（稳定代码）, step_min（这一步已经多少分钟）, total_min（这个任务一共多少分钟）,
        stuck（是否卡住）, why（卡住的原因代码，可能有几个）, detail（报警或故障的文字）,
        score（当前任务最高分）, done / total（全班已发布任务里，几个达到及格分）,
        faults（未排除的故障数）, circuit {on, locked, tag, cabinet} | null
"现在在做哪个任务"：学员最近访问过的、已发布的任务（内存里的访问时间，服务重启后用 sandboxes.last_access）。
"这一步多久了"：工单按事件日志算；别的任务按看板第一次看到这一步的时间算（服务重启后从头计）。
卡住（why）：
  alarm     现场报警、PLC 停机、卡料（和任务视图里的"卡住"同一套规则）
  fault     老师下发的故障超过 stuck_min 分钟还没排除
  veto      工单里出现 ★ 否决项（带电操作、没验电……）
  retries   判断错 2 次以上还没判断对，或交了 3 次以上还不及格
  slow      在线，同一步停了 stuck_min 分钟以上，任务还没完成
另外，任务可以用 register_kind(kind, fn) 接自己的状态（考试 X1 用）。
"""
import time

from fastapi import Request

from . import db, student_seen
from .api import need_class, need_teacher, pid_for, best_scores, state_code
from .. import store
from ..i18n import _tr

STUCK_MIN = 10          # 同一步停多久算卡住（分钟）；老师可以在看板上改（?stuck_min=）
PASS = 60
ACTIVE_S = 300
WO_STEP = {'investigate': 'wo_investigate', 'diagnose': 'wo_diagnose', 'loto': 'wo_loto', 'fix': 'wo_fix', 'test': 'wo_test',
           'record': 'wo_record', 'submitted': 'wo_submitted'}
DONE_STEPS = {'full_score', 'submitted', 'graded', 'wo_submitted', 'exam_submitted'}
_since: dict = {}       # (aid, username) -> (step, ts)：看板第一次看到这一步的时间
KINDS: dict = {}        # kind -> fn(a, username, rt) -> dict（step, step_ts?, total_min?, why?, detail?, score?）


def register_kind(kind, fn):
    KINDS[kind] = fn


def _step_since(aid, username, step, ts=None):
    k = (aid, username)
    old = _since.get(k)
    if ts is not None:
        _since[k] = (step, ts)
        return ts
    if not old or old[0] != step:
        _since[k] = (step, time.time())
    return _since[k][1]


def judge(code, why, faults, n_sub, score, online, step, step_min, stuck_min=STUCK_MIN):
    """卡住的原因（见模块说明）→ (why, stuck)。做完了的（满分、已提交）不算卡住。"""
    why = list(why or [])
    if code == 'stuck':
        why.append('alarm')
    if any((f.get('since_min') or 0) >= stuck_min for f in faults or []):
        why.append('fault')
    if n_sub >= 3 and (score or 0) < PASS and 'retries' not in why:
        why.append('retries')
    if online and step not in DONE_STEPS and step_min is not None and step_min >= stuck_min and not why:
        why.append('slow')
    return why, bool(why) and step not in DONE_STEPS


def _wo_status(a, username):
    from . import workorder as W
    r = W.run_of(a['id'], username)
    if not r:
        return {'step': 'not_started'}
    evs = W.events(r['id'])
    s = W.state_of(evs)
    step = ('submitted' if r['status'] == 'submitted' else 'record' if s['record'] else 'test' if s['tests'] or s['testing']
            else 'fix' if s['fixes'] else 'loto' if s['tag'] or not s['power'] else 'diagnose' if s['diagnoses'] else 'investigate')
    if r['status'] == 'abandoned':
        step = 'abandoned'
    why = []
    if s['vetoes']:
        why.append('veto')
    wrong = [d for d in s['diagnoses'] if not d['ok']]
    if len(wrong) >= 2 and not any(d['ok'] for d in s['diagnoses']):
        why.append('retries')
    last = evs[-1]['at_ts'] if evs else (r['started_ts'] or time.time())
    end = r['finished_ts'] or time.time()
    return {'step': WO_STEP.get(step, step), 'step_ts': last, 'why': why, 'score': r['score'],
            'total_min': round((end - (r['started_ts'] or end)) / 60 + (s['field_min'] or 0), 1),
            'detail': ' / '.join(_tr(W.VETO.get(k, k)) for k in sorted(set(s['vetoes'])))}


def _circuit(rt):
    """沙箱里有电路（7.0 E）就给一个摘要：带电、上锁挂牌、柜门。"""
    if rt is None:
        return None
    try:
        from ..control.sim import CircuitComp
        for st in rt.plant.stations.values():
            for c in getattr(getattr(st, 'sim', None), 'comps', {}).values():
                if isinstance(c, CircuitComp) and c.ckt is not None:
                    k = c.ckt
                    return {'on': bool(k.powered()), 'locked': bool(k.locked), 'tag': k.tag or '', 'cabinet': bool(k.cabinet)}
    except Exception:                                   # noqa: BLE001 — 看板不能因为一个沙箱出错就整张挂掉
        return None
    return None


def build(app, mgr, cid, stuck_min=STUCK_MIN):
    t0 = time.perf_counter()
    c = db.q('select * from classes where id=?', (cid,), one=True)
    users = db.members(cid)
    names = {r['username']: r['name'] for r in store.q('select username,name from users')}
    asg = [a for a in db.q("select * from assignments where class_id=? and status='published' order by id", (cid,))]
    every = {a['id']: db.assignment(a['id']) for a in asg}
    parent = {k: db.spec_of(a).get('parent') for k, a in every.items() if db.is_child(a)}     # 7.0 X：考试里的实操题 → 考试
    by_id = {k: a for k, a in every.items() if k not in parent}
    last_db = {}
    if users and asg:
        for r in db.q('select pid, username, assignment_id, last_access from sandboxes where assignment_id in (%s)' % ','.join('?' * len(asg)),
                      tuple(a['id'] for a in asg)):
            last_db[(r['username'], r['assignment_id'])] = r['last_access'] or ''
    best = {aid: best_scores(aid) for aid in by_id}
    subs = {}
    for r in db.q('select assignment_id, username, count(*) n from submissions where assignment_id in (%s) group by assignment_id, username'
                  % ','.join('?' * len(by_id)), tuple(by_id)) if by_id else []:
        subs.setdefault(r['assignment_id'], {})[r['username']] = r['n']
    row_of = app.state.teach_student_row
    now = time.time()
    rows = []
    for u in users:
        seen = {aid: student_seen.get(pid_for(u, aid)) or 0 for aid in every}
        aid = max(seen, key=seen.get) if seen and max(seen.values()) > 0 else None
        if aid is None:                                 # 服务重启后：用数据库里最近一次进沙箱的时间
            cand = [(v, k[1]) for k, v in last_db.items() if k[0] == u and v]
            aid = max(cand)[1] if cand else None
        if aid in parent:
            aid = parent[aid] if parent[aid] in by_id else None
        last_seen = max(seen.values()) if seen else 0
        done = sum(1 for x in by_id if ((best[x].get(u) or {}).get('score') or 0) >= PASS)
        row = {'username': u, 'name': names.get(u) or u, 'online': bool(last_seen and now - last_seen < ACTIVE_S),
               'seen': time.strftime('%H:%M', time.localtime(last_seen)) if last_seen else None, 'cur': None, 'step': 'not_started',
               'step_min': None, 'total_min': None, 'stuck': False, 'why': [], 'detail': '', 'score': None, 'done': done, 'total': len(by_id),
               'faults': 0, 'circuit': None}
        if aid is not None:
            a = by_id[aid]
            kind = a.get('kind') or 'cell'
            row['cur'] = {'aid': aid, 'title': a['title'], 'kind': kind, 'seq': a.get('seq'), 'course': a.get('course')}
            base = row_of(a, u, names, best[aid], subs.get(aid, {}))
            rt = mgr.sandboxes.get(pid_for(u, aid))
            row['score'] = base.get('best')
            row['faults'] = len(base.get('faults') or [])
            row['circuit'] = _circuit(rt)
            code = state_code(base.get('state') or '')
            info = {'step': code}
            if kind == 'workorder':
                info = _wo_status(a, u)
            elif kind in KINDS:
                info = KINDS[kind](a, u, rt) or info
            row['step'] = info.get('step') or code
            if info.get('step_label'):
                row['step_label'] = info['step_label']       # 扩展的任务类型（考试）自己给这一步的文字
            if info.get('score') is not None:
                row['score'] = info['score']
            ts = _step_since(aid, u, row['step'], info.get('step_ts'))
            row['step_min'] = round((now - ts) / 60, 1)
            row['total_min'] = info.get('total_min')
            if code == 'stuck':
                row['detail'] = base.get('alarm') or ''
            elif any(f['since_min'] >= stuck_min for f in base.get('faults') or []):
                row['detail'] = base['faults'][0]['label']
            row['detail'] = row['detail'] or info.get('detail') or ''
            row['why'], row['stuck'] = judge(code, info.get('why'), base.get('faults'), subs.get(aid, {}).get(u, 0), row['score'],
                                             row['online'], row['step'], row['step_min'], stuck_min)
        rows.append(row)
    counts = {'students': len(rows), 'online': sum(r['online'] for r in rows), 'stuck': sum(r['stuck'] for r in rows),
              'done': sum(1 for r in rows if r['step'] in DONE_STEPS), 'idle': sum(1 for r in rows if not r['online'])}
    return {'class': {'id': cid, 'name': (c or {}).get('name')}, 'rows': rows, 'counts': counts, 'stuck_min': stuck_min,
            'assignments': [{'id': a['id'], 'title': a['title'], 'kind': a.get('kind') or 'cell', 'seq': a.get('seq')} for a in by_id.values()],
            'ms': round((time.perf_counter() - t0) * 1000, 1)}


def register(app, mgr):
    @app.get('/api/teach/classes/{cid}/board')
    async def class_board(cid: int, request: Request, stuck_min: int = STUCK_MIN):
        u = need_teacher(request)
        need_class(u, cid)
        return build(app, mgr, cid, max(1, min(120, stuck_min)))
