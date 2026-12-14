"""7.0 T5 远程设故障、T6 课堂控制。

T5 远程设故障
  GET  /api/teach/assignments/{aid}/faults/menu?user=
       → {points, faults, students, active, queued}
       points：编号故障开关（任务里电气控制电路的网表 fault_points），和考核台上按编号拨故障开关一样用；
       faults：场景的故障清单（发布任务时选过的，没选就是场景全部）；
       active：给了 user 是这个学员现在有的故障 [{comp, kind}]；没给是每个故障全班几个人有 {"comp|kind": n}。
  POST /api/teach/assignments/{aid}/faults/dispatch
       {users?: [...]（不给 = 全班）, comp?, kind? | point?: n, vary?: bool, pool?: [{comp, kind}]}
       → {ok, batch, applied: [{username, label}], queued: [...], failed: [{username, error}], already: [...], ms}
  POST /api/teach/assignments/{aid}/faults/clear   {users?, comp?, kind?}：清掉一个（给了 kind）或全部，排队的一起取消。
  学员沙箱在内存里（运行或休眠）：马上生效，学员端 2 秒轮询一次，3 秒内看到；沙箱没加载或还没开始：排队，学员进沙箱时注入。
  注入是"悄悄的"：不写进单元事件和工厂日志（日志里写着"注入故障：××"就等于告诉答案了）。
  每人不同（vary）：按"作业 + 第几轮 + 学员"洗牌，再从故障池里轮流分配，人数不超过故障数时人人不同。
  谁拿到哪个故障记在 fault_log（batch = 第几轮），服务器复评按记录复现。

T6 课堂控制
  GET  /api/teach/classes/{cid}/control → {paused, by, name, since, broadcast, sandboxes}
  POST /api/teach/classes/{cid}/control {action: pause | resume | broadcast | stop_broadcast | reset, aid?, users?}
  pause      班上学员在内存里的沙箱全部暂停，学员端整屏提示"老师暂停了全班"；暂停期间学员对自己沙箱的写操作被挡（teach.guard），
             之后才启动的沙箱启动时也暂停。resume 只恢复这次暂停的（学员自己先暂停的不动）。
  broadcast  老师这个任务的试做沙箱（没有就新建）给全班只读观看：学员端自动切过去，停止广播后回到自己的沙箱。
  reset      这个任务全班（或 users）的沙箱回到起点，PLC 程序保留；排故工单进行中的学员跳过。
  状态只在内存里：服务重启后暂停和广播自动解除。学员端从 GET /api/teach/assignments/{aid}/live 的 ctl 读状态。
"""
import asyncio
import hashlib
import os
import time

from fastapi import Body, HTTPException, Request

from . import broadcast_pids, class_ctl, db, scenes, sandbox_owner
from .api import need_assignment, need_class, need_task, need_teacher
from .sandbox import pid_for
from .tasks import LessonTask
from .. import store
from ..i18n import _tr

NO_FAULTS = ('factory', 'workorder')
BC_GRACE_S = float(os.environ.get('VF_BC_GRACE_S', 10))    # 停止广播后学员还能读老师沙箱几秒（学员端 2 秒轮询一次才切回去）


# ======================================================================= 故障清单
def points_of(t):
    """任务里电气控制电路的编号故障开关 → [{no, comp, kind: 'circuit:point@N', label, symptom, fault, target}]。"""
    sc = getattr(t, 'scene', None)
    if not isinstance(sc, dict):
        return []
    comps = [c for c in ((sc.get('cell') or {}).get('components') or []) if c.get('type') == 'circuit']
    if not comps:
        return []
    from ..circuit import faults as F, netlist as N
    out = []
    for c in comps:
        try:
            nl = N.translated(N.load((c.get('params') or {}).get('netlist')))
        except Exception:                                   # noqa: BLE001  网表坏了：这台没有故障开关
            continue
        for fp in nl.get('fault_points') or []:
            no = fp.get('no')
            sym = fp.get('symptom') or F.label(fp.get('kind'))
            lab = _tr('故障开关 {no}：{s}', no=no, s=sym)
            out.append({'no': no, 'comp': c['id'], 'kind': f'circuit:point@{no}', 'label': lab if len(comps) == 1 else f"{c['id']} {lab}",
                        'symptom': sym, 'fault': fp.get('kind'), 'target': fp.get('target')})
    return out


def faults_of(a, t):
    """场景故障清单（发布时选过的；没选就是场景全部），带名字。故障开关另列（points_of）。"""
    full = t.faults() if hasattr(t, 'faults') else []
    out = []
    for f in (a.get('faults') or full):
        kind = f.get('kind')
        if not kind or str(kind).startswith('circuit:point@'):
            continue
        lab = f.get('label') or next((x.get('label') for x in full if x['kind'] == kind and x.get('comp') in (None, f.get('comp'))), None)
        out.append({'comp': f.get('comp'), 'kind': kind, 'label': lab or scenes._fault_cn(f.get('comp'), kind)})
    return out


def _match(menu, comp, kind):
    return next((m for m in menu if m['kind'] == kind and (comp is None or m.get('comp') in (None, comp))), None)


def spread(aid, rnd, users, pool):
    """每人不同：按"作业 + 第几轮 + 学员"洗牌后轮流分配（确定的，同样的输入同样的结果）。"""
    order = sorted(users, key=lambda u: hashlib.sha256(f'{aid}:{rnd}:{u}'.encode()).hexdigest())
    base = int(hashlib.sha256(f'{aid}:{rnd}'.encode()).hexdigest()[:8], 16) % len(pool)
    return {u: pool[(i + base) % len(pool)] for i, u in enumerate(order)}


def _next_round(aid):
    r = db.q("select max(cast(substr(batch, 2) as integer)) m from (select batch from fault_log where assignment_id=? and batch is not null "
             "union all select batch from fault_queue where assignment_id=?)", (aid, aid), one=True)
    return int((r and r['m']) or 0) + 1


# ======================================================================= 注入和清除（悄悄的）
def inject_quiet(t, rt, comp, kind):
    """注入一个故障，不写单元事件和工厂日志。产线课（设备停机本来就看得见）走任务自己的注入。返回错误文字或 None。"""
    if isinstance(t, LessonTask) or not scenes.cells(rt):
        return t.inject(rt, comp, kind)
    st = scenes.cell(rt)
    sim = scenes._sim(st) if st else None
    if sim is None:
        return _tr('这个沙箱里没有控制单元')
    ev = getattr(sim, 'events', None)
    n = len(ev) if isinstance(ev, list) else None
    try:
        err = sim.inject(comp, kind)
    except Exception as e:                                  # noqa: BLE001
        return _tr('注入失败：{e}', e=e)
    if n is not None:
        del ev[n:]
    return err or None


def clear_one(t, rt, comp, kind):
    """只清掉一个故障（任务自带的 clear_one 会把这个部件的故障全清掉）。"""
    if isinstance(t, LessonTask) or not scenes.cells(rt):
        return t.clear_one(rt, comp, kind)
    st = scenes.cell(rt)
    sim = scenes._sim(st) if st else None
    if sim is None:
        return None
    if str(kind).startswith('circuit:'):
        c = sim.comps.get(comp)
        if c is not None and getattr(c, 'ckt', None) is not None:
            for r in c.fault_rows():
                if r['kind'] == kind:
                    c.ckt.clear(r['circuit'])
                    c.tags.pop(r['circuit'], None)
        return None
    for d in (sim.faults, sim.io_faults):
        s = d.get(comp)
        if s:
            s.discard(kind)
            if not s:
                d.pop(comp, None)
    if hasattr(sim, 'clear_link_fault'):                    # 断线在 PLC I/O 接线图上（7.0 E2）
        sim.clear_link_fault(comp, kind)
    fs = getattr(sim, 'fault_since', None)
    if isinstance(fs, dict):
        for k in [k for k in fs if isinstance(k, tuple) and k and k[0] == comp]:
            fs.pop(k, None)
    if kind == 'motor_overload':
        c = sim.comps.get(comp)
        if c is not None and hasattr(c, 'tripped'):
            c.tripped = False
    return None


def _log(a, username, rt, comp, kind, label, by, batch):
    db.x('insert into fault_log(assignment_id, username, pid, comp, kind, label, at, at_ts, by, batch) values(?,?,?,?,?,?,?,?,?,?)',
         (a['id'], username, rt.pid, comp, kind, label, store.now(), time.time(), by, batch))


def apply_queue(rt):
    """沙箱启动后（pool.after_start）：注入排队的故障；班级暂停中就把它也暂停。"""
    own = sandbox_owner(rt.pid)
    if not own:
        return
    username, aid, cid = own
    rows = db.q('select * from fault_queue where assignment_id=? and username=? order by id', (aid, username))
    if rows:
        a = db.assignment(aid)
        t = need_task(a) if a else None
        for r in rows:
            err = inject_quiet(t, rt, r['comp'], r['kind']) if t else _tr('没有这个任务')
            if not err:
                _log(a, username, rt, r['comp'], r['kind'], r['label'], r['by'], r['batch'])
        db.x('delete from fault_queue where assignment_id=? and username=?', (aid, username))
    c = class_ctl.get(cid)
    if c and c.get('paused') and username in db.members(cid):
        if not rt.plant.paused:
            rt.plant.paused = True
            c.setdefault('pids', set()).add(rt.pid)


# ======================================================================= 课堂控制状态
def view(cid):
    """学员端和老师端看到的课堂控制状态。"""
    c = class_ctl.get(cid) or {}
    b = c.get('broadcast')
    return {'cid': cid, 'paused': bool(c.get('paused')), 'by': c.get('name') or c.get('by') or '', 'since': c.get('since') or '',
            'broadcast': {k: b.get(k) for k in ('pid', 'bid', 'aid', 'title', 'name', 'since')} if b else None}


def register(app, mgr):
    pool = app.state.teach_pool
    pool.after_start.append(apply_queue)

    def _members(a, users):
        mem = db.members(a['class_id'])
        if not users:
            return mem
        bad = [x for x in users if x not in mem]
        if bad:
            raise HTTPException(404, _tr('这些账号不在班级里：{v}', v=_tr('、').join(bad[:5])))
        return list(dict.fromkeys(users))

    def _fault_task(a):
        t = need_task(a)
        if a.get('kind') in NO_FAULTS or getattr(t, 'kind', '') in NO_FAULTS or getattr(t, 'sandbox', True) is False:
            raise HTTPException(400, _tr('这种任务不能远程设故障（工单的故障按工单变体自动下发）'))
        return t

    def _active(t, rt):
        try:
            return set(t.active_faults(rt))
        except Exception:                                   # noqa: BLE001
            return set()

    @app.get('/api/teach/assignments/{aid}/faults/menu')
    async def fault_menu(aid: int, request: Request, user: str = ''):
        u = need_teacher(request)
        a = need_assignment(u, aid, teacher=True)
        t = _fault_task(a)
        mem = db.members(a['class_id'])
        if user:
            rt = mgr.sandboxes.get(pid_for(user, aid))
            act = [{'comp': c, 'kind': k} for c, k in sorted(_active(t, rt))] if rt is not None else []
            q = db.q('select comp, kind, label from fault_queue where assignment_id=? and username=?', (aid, user))
            return {'points': points_of(t), 'faults': faults_of(a, t), 'students': len(mem), 'active': act, 'queued': q,
                    'sandbox': 'none' if rt is None else ('sleeping' if rt.hibernating else 'running')}
        cnt: dict = {}
        for m in mem:
            rt = mgr.sandboxes.get(pid_for(m, aid))
            if rt is None:
                continue
            for c, k in _active(t, rt):
                key = f'{c}|{k}'
                cnt[key] = cnt.get(key, 0) + 1
        q = db.q('select count(*) n from fault_queue where assignment_id=?', (aid,), one=True)['n']
        return {'points': points_of(t), 'faults': faults_of(a, t), 'students': len(mem), 'active': cnt, 'queued': q}

    @app.post('/api/teach/assignments/{aid}/faults/dispatch')
    async def fault_dispatch(aid: int, request: Request, body: dict = Body(...)):
        t0 = time.time()
        u = need_teacher(request)
        a = need_assignment(u, aid, teacher=True)
        t = _fault_task(a)
        users = _members(a, body.get('users'))
        if not users:
            raise HTTPException(400, _tr('班里还没有学员'))
        pts, fl = points_of(t), faults_of(a, t)
        menu = pts + fl
        admin = u['role'] == 'admin'
        rnd = _next_round(aid)
        if body.get('vary'):
            pool_ = []
            for f in body.get('pool') or []:
                m = _match(menu, f.get('comp'), f.get('kind'))
                if m is None:
                    raise HTTPException(400, _tr('这个故障不在本任务允许的故障清单里'))
                pool_.append(m)
            pool_ = pool_ or pts or fl
            if not pool_:
                raise HTTPException(400, _tr('这个任务没有可以下发的故障'))
            plan = spread(aid, rnd, users, pool_)
            batch = f'v{rnd}'
        else:
            if body.get('point') is not None:
                m = next((x for x in pts if str(x['no']) == str(body['point']) and body.get('comp') in (None, x['comp'])), None)
                if m is None:
                    raise HTTPException(400, _tr('没有故障开关 {n}', n=body['point']))
            else:
                kind = body.get('kind')
                m = _match(menu, body.get('comp'), kind)
                if m is None:
                    if not (admin and kind and body.get('comp')):
                        raise HTTPException(400, _tr('这个故障不在本任务允许的故障清单里'))
                    m = {'comp': body['comp'], 'kind': kind, 'label': scenes._fault_cn(body['comp'], kind)}
                if m.get('comp') is None:
                    m = {**m, 'comp': body.get('comp')}
            plan = {x: m for x in users}
            batch = f's{rnd}'
        by = u['username']
        applied, queued, failed, already = [], [], [], []
        for x in users:
            f = plan[x]
            rt = mgr.sandboxes.get(pid_for(x, aid))
            item = {'username': x, 'label': f['label'], 'comp': f['comp'], 'kind': f['kind']}
            if rt is None:
                if not db.q('select 1 from fault_queue where assignment_id=? and username=? and comp is ? and kind=?', (aid, x, f['comp'], f['kind']), one=True):
                    db.x('insert into fault_queue(assignment_id, username, comp, kind, label, by, at, batch) values(?,?,?,?,?,?,?,?)',
                         (aid, x, f['comp'], f['kind'], f['label'], by, store.now(), batch))
                queued.append(item)
                continue
            if (f['comp'], f['kind']) in _active(t, rt):
                already.append(item)
                continue
            err = inject_quiet(t, rt, f['comp'], f['kind'])
            if err:
                failed.append({**item, 'error': err})
                continue
            rt.touch()
            _log(a, x, rt, f['comp'], f['kind'], f['label'], by, batch)
            applied.append(item)
        return {'ok': True, 'batch': batch, 'applied': applied, 'queued': queued, 'failed': failed, 'already': already,
                'ms': round((time.time() - t0) * 1000, 1)}

    @app.post('/api/teach/assignments/{aid}/faults/clear')
    async def fault_clear(aid: int, request: Request, body: dict = Body(default={})):
        u = need_teacher(request)
        a = need_assignment(u, aid, teacher=True)
        t = _fault_task(a)
        body = body or {}
        users = _members(a, body.get('users'))
        comp, kind = body.get('comp'), body.get('kind')
        for x in users:
            rt = mgr.sandboxes.get(pid_for(x, aid))
            if kind:
                if rt is not None:
                    clear_one(t, rt, comp, kind)
                db.x('update fault_log set cleared_at=?, cleared_by=? where assignment_id=? and username=? and comp is ? and kind=? and cleared_at is null',
                     (store.now(), u['username'], aid, x, comp, kind))
                db.x('delete from fault_queue where assignment_id=? and username=? and comp is ? and kind=?', (aid, x, comp, kind))
            else:
                if rt is not None:
                    t.clear(rt)
                db.x('update fault_log set cleared_at=?, cleared_by=? where assignment_id=? and username=? and cleared_at is null',
                     (store.now(), u['username'], aid, x))
                db.x('delete from fault_queue where assignment_id=? and username=?', (aid, x))
        return {'ok': True, 'users': len(users)}

    # ------------------------------------------------------------------ 课堂控制
    def _class_pids(cid):
        """班上学员在内存里的沙箱（老师自己的试做沙箱、复核沙箱不算）。"""
        mem = set(db.members(cid))
        for pid, rt in list(mgr.sandboxes.items()):
            own = sandbox_owner(pid)
            if own and own[2] == cid and own[0] in mem and not pid.startswith('sb-review-'):
                yield pid, rt

    @app.get('/api/teach/classes/{cid}/control')
    async def ctl_get(cid: int, request: Request):
        u = need_teacher(request)
        need_class(u, cid)
        v = view(cid)
        v['sandboxes'] = sum(1 for _ in _class_pids(cid))
        return v

    @app.post('/api/teach/classes/{cid}/control')
    async def ctl_post(cid: int, request: Request, body: dict = Body(...)):
        t0 = time.time()
        u = need_teacher(request)
        need_class(u, cid)
        act = (body or {}).get('action')
        c = class_ctl.setdefault(cid, {})
        name = u.get('name') or u['username']
        out = {'ok': True, 'action': act}
        if act == 'pause':
            if not c.get('paused'):
                c.update(paused=True, by=u['username'], name=name, since=store.now()[11:16], pids=set())
            for pid, rt in _class_pids(cid):
                if not rt.plant.paused:
                    rt.plant.paused = True
                    c['pids'].add(pid)
            out['n'] = len(c['pids'])
        elif act == 'resume':
            n = 0
            for pid in c.get('pids') or ():
                rt = mgr.sandboxes.get(pid)
                if rt is not None and rt.plant.paused:
                    rt.plant.paused = False
                    n += 1
            for k in ('paused', 'by', 'name', 'since', 'pids'):
                c.pop(k, None)
            out['n'] = n
        elif act == 'broadcast':
            a = need_assignment(u, int(body.get('aid') or 0), teacher=True)
            if a['class_id'] != cid:
                raise HTTPException(400, _tr('这个任务不是这个班的'))
            t = need_task(a)
            if a.get('kind') == 'factory' or getattr(t, 'sandbox', True) is False:
                raise HTTPException(400, _tr('这种任务没有沙箱，不能广播'))
            rt = await pool.ensure(u['username'], a, t)
            old = c.get('broadcast')
            if old and old['pid'] != rt.pid:
                broadcast_pids[old['pid']] = {'cid': cid, 'until': time.time() + BC_GRACE_S}
            cell = scenes.cell(rt) if scenes.cells(rt) else None
            c['broadcast'] = {'pid': rt.pid, 'bid': cell.id if cell else None, 'aid': a['id'], 'title': a['title'], 'teacher': u['username'],
                              'name': name, 'since': store.now()[11:16]}
            broadcast_pids[rt.pid] = {'cid': cid, 'until': None}
            out['broadcast'] = view(cid)['broadcast']
        elif act == 'stop_broadcast':
            old = c.pop('broadcast', None)
            if old:
                broadcast_pids[old['pid']] = {'cid': cid, 'until': time.time() + BC_GRACE_S}
            out['grace_s'] = BC_GRACE_S
        elif act == 'reset':
            a = need_assignment(u, int(body.get('aid') or 0), teacher=True)
            if a['class_id'] != cid:
                raise HTTPException(400, _tr('这个任务不是这个班的'))
            t = need_task(a)
            if a.get('kind') == 'factory' or getattr(t, 'sandbox', True) is False:
                raise HTTPException(400, _tr('这种任务没有沙箱'))
            users = _members(a, body.get('users'))
            from . import workorder
            from ..server import SANDBOXES, clear_editor_state
            done, cold, skipped = [], [], []
            sem = asyncio.Semaphore(8)

            async def one(x):
                pid = pid_for(x, a['id'])
                if workorder.active_run_for_pid(pid):
                    skipped.append({'username': x, 'why': 'wo_active'})
                    return
                db.x('delete from fault_queue where assignment_id=? and username=?', (a['id'], x))
                db.x("update fault_log set cleared_at=?, cleared_by='reset' where assignment_id=? and username=? and cleared_at is null",
                     (store.now(), a['id'], x))
                if pid in mgr.sandboxes:
                    async with sem:
                        await pool.reset(x, a, t)
                    done.append(x)
                    return
                path = os.path.join(SANDBOXES, f'{pid}.yaml')
                if os.path.exists(path):
                    for p in (path, path + '.bak'):
                        if os.path.exists(p):
                            os.remove(p)
                    clear_editor_state(pid)
                    cold.append(x)
                    return
                skipped.append({'username': x, 'why': 'not_started'})
            await asyncio.gather(*(one(x) for x in users))
            out.update(reset=sorted(done), reset_cold=sorted(cold), skipped=sorted(skipped, key=lambda s: s['username']))
        else:
            raise HTTPException(400, _tr('不认识的操作 {v}', v=act))
        if not c:
            class_ctl.pop(cid, None)
        now = time.time()
        for p in [p for p, b in broadcast_pids.items() if b['until'] is not None and b['until'] < now]:
            broadcast_pids.pop(p, None)
        out['ctl'] = view(cid)
        out['ms'] = round((time.time() - t0) * 1000, 1)
        return out
