"""7.0 T3 评分细则可调、改分留痕。

GET  /api/teach/assignments/{aid}/rubric   → {rules: [{key, label, weight0, weight}], custom, total0, total, submissions}
PUT  /api/teach/assignments/{aid}/rubric   {weights: {key: 权重} | null, reason}
     → {ok, regraded（重算了几份）, changed（几份自动分变了）, students（几个人的最好成绩变了）, custom}
     改权重：本任务已经评过分的提交按新权重重算自动分（不重跑仿真：每项的得分按"新权重 / 原权重"换算），
     以后交的也按新权重算；weights=null 恢复默认。改权重要写原因，每份分数的变化都记进留痕。
GET  /api/teach/assignments/{aid}/audit    → 改分留痕 [{at, by, by_name, username, name, kind, old, new, reason}]（新的在前）
改分（POST /api/teach/submissions/{sid}/review 带 score，api.py）：改动已有的分数要写原因（reason），记一条 override；
恢复自动分记 restore；还没有分数的（提交工厂作业等老师评分）第一次给分记 grade，不用写原因。

重算：raw' = raw − Σ原得分 + Σ新得分，max' = max − Σ原权重 + Σ新权重，自动分 = raw' / max' × 100。
权重不变时和原来的分数一样；细则以外的加减分原样保留；考试里出现否决项（veto_fail）仍是 0 分。
每项的原权重、原得分第一次重算时存成 weight0 / got0，以后都从它们算，不会越算越偏。
客户端自己报的分（client_reported，没有在服务器上复评）不重算。
"""
import json

from . import db
from .. import store
from ..i18n import _tr

KINDS = ('override', 'restore', 'grade', 'regrade', 'rubric')


def log(aid, sid, username, by, kind, old, new, reason='', data=None):
    db.x('insert into score_audit(assignment_id, submission_id, username, at, by, kind, old, new, reason, data) values(?,?,?,?,?,?,?,?,?,?)',
         (aid, sid, username, store.now(), by, kind, old, new, (reason or '')[:200], json.dumps(data, ensure_ascii=False) if data is not None else None))


def audit_rows(aid=None, sid=None, username=None, limit=500):
    if sid is not None:
        rows = db.q('select * from score_audit where submission_id=? order by id desc limit ?', (sid, limit))
    elif username is not None:
        rows = db.q('select * from score_audit where assignment_id=? and username=? order by id desc limit ?', (aid, username, limit))
    else:
        rows = db.q('select * from score_audit where assignment_id=? order by id desc limit ?', (aid, limit))
    names = {r['username']: r['name'] for r in store.q('select username, name from users')} if rows else {}
    for r in rows:
        r['data'] = db.jl(r.get('data'), None)
        r['name'] = names.get(r['username']) or r['username']
        r['by_name'] = names.get(r['by']) or r['by']
    return rows


def _num(v):
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


SCORE_FIELDS = ('score', 'points', 'pts')       # 明细里"这一项得了几分"的字段（控制/课程/工厂用 score，工单用 got/points）


def _got(d):
    for k in SCORE_FIELDS:
        v = _num(d.get(k))
        if v is not None:
            return v
    if d.get('kind') == 'wo':
        return _num(d.get('got')) or 0.0
    return 0.0


def regrade(det, auto, weights):
    """一份提交的评分明细（submissions.details 解析后的 dict）按新权重重算 → (新自动分 0–100, 新明细) 或 None（不能重算）。
    weights 为空：按原权重（恢复默认）。"""
    if not isinstance(det, dict) or det.get('client_reported'):
        return None
    rows = det.get('details')
    if not rows or not all(isinstance(d, dict) and d.get('key') and _num(d.get('weight0', d.get('weight'))) is not None for d in rows):
        return None
    mx = _num(det.get('max0', det.get('max'))) or 100.0
    raw = _num(det.get('raw0', det.get('raw_score')))
    if raw is None:
        if auto is None:
            return None
        raw = auto / 100.0 * mx
    out = json.loads(json.dumps(det, default=str))
    sw0 = sg0 = sw1 = sg1 = 0.0
    for d in out['details']:
        w0 = _num(d.get('weight0', d.get('weight'))) or 0.0
        g0 = _num(d.get('got0')) if 'got0' in d else _got(d)
        d['weight0'], d['got0'] = w0, g0
        w1 = float((weights or {}).get(d['key'], w0))
        g1 = g0 * w1 / w0 if w0 > 0 else (w1 if d.get('ok') else 0.0)
        d['weight'] = round(w1, 3)
        hit = False
        for k in SCORE_FIELDS:
            if k in d:
                d[k] = round(g1, 2)
                hit = True
        if d.get('kind') == 'wo':
            d['got'] = d['value'] = round(g1, 2)
            hit = True
        if not hit:
            d['score'] = round(g1, 2)
        sw0 += w0
        sg0 += g0
        sw1 += w1
        sg1 += g1
    out['max0'], out['raw0'] = mx, raw
    m1 = mx - sw0 + sw1
    r1 = raw - sg0 + sg1
    out['max'], out['raw_score'] = round(m1, 3), round(r1, 3)
    out['rubric'] = dict(weights) if weights else None
    if det.get('veto_fail'):
        return 0.0, out
    sc = round(max(0.0, min(100.0, r1 / m1 * 100.0)), 1) if m1 > 0 else 0.0
    return sc, out


def weights_of(a):
    w = a.get('rubric')
    if isinstance(w, str):
        w = db.jl(w, None)
    return w if isinstance(w, dict) and w else None


def _sync_wo(sid, sc):
    try:
        db.x('update wo_runs set score=? where submission_id=?', (sc, sid))
    except Exception:                                   # noqa: BLE001  没有排故工单的库没有这张表
        pass


def apply(a, sid):
    """新交的提交：任务设过权重就按它算（各类评分代码不用改）。返回新的自动分或 None（没设权重 / 不能重算）。"""
    w = weights_of(a)
    if not w:
        return None
    r = db.q('select * from submissions where id=?', (sid,), one=True)
    if not r or r['status'] not in ('scored', 'reviewed') or r['auto_score'] is None:
        return None
    res = regrade(db.jl(r['details'], {}) or {}, r['auto_score'], w)
    if res is None:
        return None
    sc, det = res
    db.x('update submissions set auto_score=?, details=? where id=?', (sc, json.dumps(det, ensure_ascii=False, default=str), sid))
    _sync_wo(sid, sc)
    return sc


def rules_of(a):
    """任务的评分项 [{key, label, weight0}]：任务定义里的；没有时从已有提交的明细里取。"""
    out = []
    try:
        from .api import need_task
        t = need_task(a)
        rl = t.public(True).get('rules') or []
        if getattr(t, 'kind', '') == 'workorder':           # 工单自己可以改默认权重（工单文件里的 rubric）
            from . import workorder
            rub = {**workorder.RUBRIC, **(t.wo.get('rubric') or {})}
            rl = [{**r, 'weight': rub.get(r.get('key'), r.get('weight'))} for r in rl]
        out = [{'key': r['key'], 'label': r.get('label') or r.get('title') or r['key'], 'weight0': float(r['weight']),
                'req': '' if r.get('kind') == 'answer' else str(r.get('goal') or r.get('desc') or '')} for r in rl     # 作答题的要求可能带答案：不印
               if isinstance(r, dict) and r.get('key') and _num(r.get('weight')) is not None]
    except Exception:                                       # noqa: BLE001  场景删了等：从提交明细里取
        out = []
    if not out:
        seen = {}
        for s in db.q('select details from submissions where assignment_id=? and details is not null order by id desc limit 20', (a['id'],)):
            for d in (db.jl(s['details'], {}) or {}).get('details') or []:
                if isinstance(d, dict) and d.get('key') and d['key'] not in seen and _num(d.get('weight0', d.get('weight'))) is not None:
                    seen[d['key']] = {'key': d['key'], 'label': d.get('label') or d['key'], 'weight0': float(d.get('weight0', d['weight']))}
        out = list(seen.values())
    return out


def register(app, mgr):
    from fastapi import Body, HTTPException, Request
    from .api import best_scores, final, need_assignment, need_teacher

    @app.get('/api/teach/assignments/{aid}/rubric')
    async def rubric_get(aid: int, request: Request):
        u = need_teacher(request)
        a = need_assignment(u, aid, teacher=True)
        w = weights_of(a) or {}
        rules = [{**r, 'weight': float(w.get(r['key'], r['weight0']))} for r in rules_of(a)]
        n = db.q("select count(*) n from submissions where assignment_id=? and status in ('scored','reviewed') and auto_score is not null", (aid,), one=True)['n']
        return {'rules': rules, 'custom': bool(w), 'total0': round(sum(r['weight0'] for r in rules), 3),
                'total': round(sum(r['weight'] for r in rules), 3), 'submissions': n}

    @app.put('/api/teach/assignments/{aid}/rubric')
    async def rubric_put(aid: int, request: Request, body: dict = Body(...)):
        u = need_teacher(request)
        a = need_assignment(u, aid, teacher=True)
        rules = rules_of(a)
        if not rules:
            raise HTTPException(400, _tr('这个任务没有可以调的评分项'))
        keys = {r['key']: r for r in rules}
        new = body.get('weights')
        if new:
            if not isinstance(new, dict):
                raise HTTPException(400, _tr('权重格式不对'))
            bad = [str(k) for k in new if k not in keys]
            if bad:
                raise HTTPException(400, _tr('没有这个评分项：{v}', v=_tr('、').join(bad[:5])))
            try:
                new = {k: float(v) for k, v in new.items()}
            except (TypeError, ValueError):
                raise HTTPException(400, _tr('权重要是数字'))
            if any(not 0 <= v <= 1000 for v in new.values()):
                raise HTTPException(400, _tr('权重在 0–1000 之间'))
            new = {k: round(v, 3) for k, v in new.items() if abs(v - keys[k]['weight0']) > 1e-9}
            if sum(new.get(k, r['weight0']) for k, r in keys.items()) <= 0:
                raise HTTPException(400, _tr('权重加起来要大于 0'))
        new = new or None
        old = weights_of(a)
        reason = str(body.get('reason') or '').strip()[:200]
        if new != old and not reason:
            raise HTTPException(400, _tr('改评分权重要写原因'))
        before = {k: v['score'] for k, v in best_scores(aid).items()}
        db.x('update assignments set rubric=? where id=?', (json.dumps(new, ensure_ascii=False) if new else None, aid))
        n = changed = 0
        for r in db.q("select * from submissions where assignment_id=? and status in ('scored','reviewed') and auto_score is not null", (aid,)):
            res = regrade(db.jl(r['details'], {}) or {}, r['auto_score'], new)
            if res is None:
                continue
            sc, det = res
            n += 1
            db.x('update submissions set auto_score=?, details=? where id=?', (sc, json.dumps(det, ensure_ascii=False, default=str), r['id']))
            _sync_wo(r['id'], sc)
            if abs(sc - r['auto_score']) > 0.05:
                changed += 1
                log(aid, r['id'], r['username'], u['username'], 'regrade', r['auto_score'], sc, reason,
                    {'final_old': final(r), 'final_new': r['override_score'] if r['override_score'] is not None else sc})
        after = {k: v['score'] for k, v in best_scores(aid).items()}
        moved = sum(1 for k in set(before) | set(after) if before.get(k) != after.get(k))
        if new != old:              # 记在这次重算的各条后面：留痕按新的在前列出时，改权重这一条在它引起的重算上面
            log(aid, None, None, u['username'], 'rubric', None, None, reason,
                {'old': old, 'new': new, 'regraded': n, 'changed': changed, 'students': moved,
                 'labels': {k: keys[k]['label'] for k in {**(old or {}), **(new or {})} if k in keys}})
        return {'ok': True, 'regraded': n, 'changed': changed, 'students': moved, 'custom': bool(new)}

    @app.get('/api/teach/assignments/{aid}/audit')
    async def audit_get(aid: int, request: Request, username: str = ''):
        u = need_teacher(request)
        need_assignment(u, aid, teacher=True)
        return audit_rows(aid=aid, username=username or None)
