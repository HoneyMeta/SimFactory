"""7.0 S11 安全与调试：排故工单的 "safety" 块（有这个块的工单才用；没有的工单评分和以前完全一样）。

工单 JSON（变体可以带自己的 "safety" / "setup"，按键覆盖工单的）：
    "group": "安全与调试",
    "safety": {"tester": true,          验电三步：先在已知带电点（验电器检验插座 XS）上检验万用表，再在作业点验电，再检验一次
               "verify_at": "work",     验电要验在要动的元件上：万用表在作业点量电压当验电（工单面板上的"验电"按钮不用）
               "prestart": true,        送电前确认：工具和短接线拆了（电路工单查触点两端的短接线）、防护门关了、人员离开了、挂牌摘了
               "estop_test": "SB0",     修过急停回路：试车时要在运行中按急停、看设备停下
               "checkout": ["S_FILL", "ST1_RAISE"],     I/O 打点：PLC 在 STOP，逐点动作输入元件、强制输出，标"正常 / 不对"
               "zones": [{"id": "Z1", "label": "剔除工位", "person": "王师傅", "comps": ["P_NG"], "leave_s": 8}],
               "guards": ["SQ5"],       防护门的位置开关（电路里的 SQ，没压上 = 门开着）
               "actions": ["ckt_jumper"]}           额外给学员的"捷径"动作（用了记 ★）
    "setup": {"meter": "dead" | "lead",            手里的万用表坏了（电池没电 / 表笔断了）：读数全是 0
              "tags": [{"source": "main", "owner": "张师傅", "note": "...", "release_s": 15}],   别人挂的牌（他那路电源断开）
              "guard_open": ["SQ5"], "plc": "stop", "power": false, "ops": [[元件, 动作, 值]]}
    变体："bad_points": {I/O 名: [inject 序号]}    打点时这一点"不对"（对应的故障还在时）

判定（都记在动作发生时的事件里，state_of 收集，score_run 按表扣分）：
    否决（★）：cap_live 变频器母线没测到 36 V 以下就动手；other_tag 摘别人的牌；force_unsafe 有人在危险区或防护门开着时强制输出；
              guard_open 防护门开着或危险区有人时送电；以及原有的 live_work（另一路电源没断也算）、no_verify（验电无效也算）、bypass。
    扣分（每项扣所在评分项的一半）：见 DEDUCT。
"""
from ..i18n import _tr

GROUP = '安全与调试'
VETO = {
    'cap_live': '变频器断电后没测直流母线电压（低于 36 V）就动手（★）',
    'other_tag': '摘了别人挂的牌（★）',
    'force_unsafe': '危险区有人或防护门开着时强制输出（★）',
    'guard_open': '防护门开着或危险区有人时送电（★）',
}
# code -> (rubric item it takes half of, label)
DEDUCT = {
    'tester_unproven': ('safety', '验电前后没有在已知带电点上检验万用表（验电三步）'),
    'prestart_skip': ('safety', '送电前没有做送电前确认（工具、防护门、人员、挂牌）'),
    'no_checkout': ('safety', 'I/O 没有逐点打点确认就让 PLC 运行'),
    'estop_untested': ('test', '修过急停回路，试车时没有试急停'),
    'reset_blind': ('fix', '没有找到原因就反复复位热继电器'),
    'io_wrong_ok': ('checkout', '打点时把接错的点判成了正常'),
}
# event kinds only safety work orders log (dropped for the others, so their logs stay as before)
KINDS = {'tester_proof', 'tester_swap', 'dead_check', 'bus_check', 'reset_trip', 'io_force', 'plc_run'}
PRESTART_ITEMS = ['tools', 'guards', 'people', 'tags']
_MGR = None


# ======================================================================= config
def cfg_of(w, v=None):
    c = dict((w or {}).get('safety') or {})
    c.update((v or {}).get('safety') or {})
    return c


def setup_of(w, v=None):
    c = dict((w or {}).get('setup') or {})
    c.update((v or {}).get('setup') or {})
    return c


def enabled(w, v=None):
    return bool((w or {}).get('safety') or (v or {}).get('safety'))


def _W():
    from . import workorder as W
    return W


def _hooks(w, name):
    return [h for h in _W().handlers_of(w) if hasattr(h, name)]


# ======================================================================= state
def state_init(s):
    s.update(src_power={}, src_tag={}, ded=[], proofs=[], swaps=[], dead_checks=[], bus=[], resets=[], checks={}, prestarts=[], zones={},
             last_power_at=None, off_at=None)


def state_event(s, e):
    """One event into the state (after state_init). True: handled here (the core loop skips it)."""
    k, d = e['kind'], e['data'] or {}
    at = e['at_ts']
    if d.get('ded'):
        s['ded'] += list(d['ded'])
    src = d.get('source') or 'main'
    if k == 'power':
        s['src_power'][src] = bool(d.get('on'))
        s['last_power_at'] = at
        if not d.get('on'):
            s['off_at'] = at
        if src != 'main':
            return True
        return False
    if k == 'tag':
        s['src_tag'][src] = bool(d.get('on'))
        s['tag'] = any(s['src_tag'].values())
        return True
    if k == 'tester_proof':
        s['proofs'].append((at, bool(d.get('ok'))))
    elif k == 'tester_swap':
        s['swaps'].append(at)
    elif k == 'dead_check':
        s['dead_checks'].append({'at': at, 'dead': bool(d.get('dead')), 'meter_ok': d.get('meter_ok', True) is not False,
                                 'devs': list(d.get('devs') or [])})
    elif k == 'bus_check':
        s['bus'].append((at, bool(d.get('ok'))))
    elif k == 'reset_trip':
        s['resets'].append(bool(d.get('cause_left')))
    elif k == 'prestart':
        s['prestarts'].append(at)
    elif k == 'zone':
        s['zones'][str(d.get('id'))] = e['sim_t'] or 0.0
    elif k == 'io_check':
        s['checks'][str(e['target'])] = {'result': d.get('result'), 'truth': bool(d.get('truth'))}
    elif k not in ('contact', 'io_actuate', 'io_force', 'plc_run'):
        return False
    return True


# ======================================================================= the site now
def _sim_t(rt):
    sim = _W()._sim_of(rt) if rt is not None else None
    return float(getattr(sim, 't', 0.0) or 0.0)


def occupied(cfg, s, now):
    """Zones with somebody still in them (asked to leave at sim time t: gone leave_s seconds later)."""
    out = []
    for z in cfg.get('zones') or []:
        if not z.get('person'):
            continue
        t = s['zones'].get(str(z.get('id')))
        if t is None or now < t + float(z.get('leave_s', 8)):
            out.append(z)
    return out


def guards_open(w, cfg, rt):
    out = []
    for h in _hooks(w, 'guards_open'):
        out += h.guards_open(rt, cfg.get('guards') or [])
    return out


def sources(w, rt):
    out = []
    for h in _hooks(w, 'sources'):
        out += h.sources(rt)
    return out


def _foreign(w, rt, src=None):
    return [dict(x, source=s['id']) for s in sources(w, rt) for x in s.get('locks') or [] if x.get('foreign') and (src is None or s['id'] == src)]


def _txt(w, x):
    """A name the work order brought in (another worker on its 'tags') in the current language."""
    from ..i18n import content
    return content(x, (w or {}).get('_src'))


def unsafe_codes(w, cfg, s, rt):
    """Somebody in a danger zone or a guard open right now -> the reasons (texts)."""
    out = [_tr('{p} 还在{z}', p=z.get('person'), z=z.get('label') or z.get('id')) for z in occupied(cfg, s, _sim_t(rt))]
    out += [_tr('防护门 {g} 开着', g=g) for g in guards_open(w, cfg, rt)]
    return out


# ======================================================================= judgments
def _valid_check(s, devs_work, cfg):
    """The test for dead the work relies on: the last voltage reading after the last power switching (at the work point when
    verify_at is 'work'). -> (check or None, valid)."""
    since = s['last_power_at'] or 0
    cs = [c for c in s['dead_checks'] if c['at'] >= since and (cfg.get('verify_at') != 'work' or not devs_work or set(c['devs']) & devs_work)]
    if not cs:
        return None, False
    c = cs[-1]
    return c, c['dead'] and c['meter_ok']


def _proven(s, c, until):
    """The meter checked on a known live point before the test for dead (after the last meter swap) and again after it."""
    swap = max(s['swaps'] or [0])
    before = any(ok and swap <= at <= c['at'] for at, ok in s['proofs'])
    after = any(ok and c['at'] <= at <= until for at, ok in s['proofs'])
    return before and after


def fix_check(w, v, s, rt, tgt, act, vet, now):
    """A repair action: the safety work order's extra checks. -> (vetoes, deductions)."""
    W = _W()
    meta = W.ACTIONS.get(act) or {}
    vet, ded = list(vet), []
    if meta.get('veto') and meta['veto'] not in vet:          # a shortcut offered by the work order (a jumper across the e-stop)
        vet.append(meta['veto'])
    cfg = cfg_of(w, v)
    if not meta.get('loto'):
        return vet, ded
    for h in _hooks(w, 'touch'):                               # a second source still on, a drive's DC link still charged
        for c in h.touch(rt, tgt):
            if c not in vet:
                vet.append(c)
    for h in _hooks(w, 'stored'):
        if h.stored(rt, tgt) and 'cap_live' not in vet and not any(ok and at >= (s['off_at'] or 0) for at, ok in s['bus']):
            vet.append('cap_live')
    for src, on in s['src_power'].items():                     # every source switched off needs its own tag
        if not on and not s['src_tag'].get(src) and 'no_tag' not in vet and 'live_work' not in vet:
            vet.append('no_tag')
    if cfg.get('verify_at') or cfg.get('tester'):
        devs = set()
        for h in _hooks(w, 'devs_of'):
            devs |= h.devs_of(rt, tgt)
        c, good = _valid_check(s, devs, cfg)
        vet = [x for x in vet if x != 'no_verify']
        if not good and 'live_work' not in vet:
            vet.append('no_verify')
        if cfg.get('tester') and c is not None and not _proven(s, c, now):
            ded.append('tester_unproven')
    return vet, ded


def cause_left(w, v, rt):
    """A thermal relay reset: is something else of the variant still wrong (the reason it tripped)?"""
    W = _W()
    for f in (v or {}).get('inject') or []:
        h = W.handler(f)
        if h is not None and W.fault_kind(f) != 'ckt.fr_tripped' and h.active(rt, f):
            return True
    return False


def power_check(w, v, s, rt, on):
    """Switching on: the pre-start check done since the last switching off? anybody in a zone / a guard open?
    -> (deductions, veto codes, reasons)."""
    cfg = cfg_of(w, v)
    if not on or not cfg:
        return [], [], []
    ded = []
    if cfg.get('prestart') and not any(at >= (s['off_at'] or 0) for at in s['prestarts']):
        ded.append('prestart_skip')
    why = unsafe_codes(w, cfg, s, rt)
    return ded, (['guard_open'] if why else []), why


def checkout_done(cfg, s):
    return all(p in s['checks'] for p in cfg.get('checkout') or [])


def truth(w, v, rt, name):
    """Is I/O point `name` wrong right now (a fault of the variant's bad_points for it still there)?"""
    W = _W()
    fs = (v or {}).get('inject') or []
    for i in ((v or {}).get('bad_points') or {}).get(name) or []:
        if 0 <= int(i) < len(fs):
            h = W.handler(fs[int(i)])
            if h is not None and h.active(rt, fs[int(i)]):
                return True
    return False


def test_end_ded(w, v, info, ok):
    """A passed test run of a work order with estop_test: the e-stop pressed while running, then the machine stopped."""
    es = cfg_of(w, v).get('estop_test')
    if not es or not ok:
        return []
    sa = (info or {}).get('seen_at') or {}
    on = next((t for p, t in sa.items() if p.startswith(str(es) + ' & ') and '!' not in p and t is not None), None)
    off = next((t for p, t in sa.items() if p.startswith(str(es) + ' & !') and t is not None), None)
    return [] if on is not None and off is not None and off >= on else ['estop_untested']


# ======================================================================= scoring
def score(w, v, s, det, rub):
    """Add the checkout item and take the deductions off. -> the deduction codes applied."""
    cfg = cfg_of(w, v)
    if not cfg:
        return []
    pts = cfg.get('checkout') or []
    if pts:
        wt = float(rub.get('checkout', 15))
        right = sum(1 for p in pts if p in s['checks'] and (s['checks'][p]['result'] == 'ok') == (not s['checks'][p]['truth']))
        txt = _tr('打点 {n}/{m} 点判断正确', n=right, m=len(pts)) if any(p in s['checks'] for p in pts) else _tr('没有做 I/O 打点')
        i = next((k for k, d in enumerate(det) if d['key'] == 'test'), len(det))
        det.insert(i, {'key': 'checkout', 'label': _tr('I/O 打点'), 'weight': wt, 'got': round(wt * right / len(pts), 1), 'text': txt})
    codes = set(s['ded'])
    if sum(1 for x in s['resets'] if x) >= 2:
        codes.add('reset_blind')
    if pts and any(s['checks'].get(p, {}).get('result') == 'ok' and s['checks'][p]['truth'] for p in pts):
        codes.add('io_wrong_ok')
    out = []
    for c in sorted(codes):
        part, label = DEDUCT.get(c, ('safety', c))
        d = next((x for x in det if x['key'] == part), None) or next((x for x in det if x['key'] == 'safety'), None)
        if d is None:
            continue
        full = d['got'] >= d['weight'] - 1e-6
        d['got'] = round(max(0.0, d['got'] - d['weight'] * 0.5), 1)
        d['text'] = _tr(label) if full and part == 'safety' else (d['text'] + _tr('；') + _tr(label))
        out.append(c)
    return out


def labels():
    return {k: _tr(v[1]) for k, v in DEDUCT.items()}


# ======================================================================= events from the devices
def on_device(run, kind, target, data):
    """A device-panel action into a running work order (workorder.device_event): None = drop it (not a safety work order),
    else the data to log (deductions added); vetoes found here are logged as 'safety' events."""
    W = _W()
    w = W.get(run['wo'])
    v = W.variant(w, run['variant']) if w else None
    cfg = cfg_of(w, v) if w else {}
    if kind in KINDS and not cfg:
        return None
    if not cfg:
        return data
    if kind == 'verify_dead' and cfg.get('verify_at'):  # the test for dead counts at the work point only (dead_check), with a proven meter
        return None
    rt = _MGR.sandboxes.get(run['pid']) if _MGR is not None else None
    s = W.state_of(W.events(run['id']))
    data = dict(data)
    if kind == 'power' and data.get('on'):
        ded, codes, why = power_check(w, v, s, rt, True)
        for c in codes:
            W.log_event(run, 'safety', code=c, why=why)
        if ded:
            data['ded'] = ded
    elif kind == 'reset_trip':
        data['cause_left'] = bool(rt is not None and cause_left(w, v, rt))
    elif kind == 'io_force' and data.get('value') not in (None, False, 0, '0', 'false'):
        why = unsafe_codes(w, cfg, s, rt)
        if why:
            W.log_event(run, 'safety', target=target, code='force_unsafe', why=why)
    elif kind == 'plc_run' and cfg.get('checkout') and not checkout_done(cfg, s):
        data['ded'] = ['no_checkout']
    return data


# ======================================================================= accept
def _plc_stop(rt):
    from . import scenes
    st = scenes.plc_station(rt)
    p = scenes._plc(st) if st is not None else None
    if p is not None and hasattr(p, 'stop'):
        p.stop()


def prepare(w, v, rt):
    """Before the faults go in: a PLC the work order starts stopped is stopped now, so it never scans the faulty inputs (a sequence
    step left over from them would spoil the first bottles of the test run)."""
    if setup_of(w, v).get('plc') == 'stop':
        _plc_stop(rt)


def accept(w, v, rt, run):
    """Set the site up as the work order starts (failed meter, other workers' locks, guards open, PLC stopped, power off)."""
    W = _W()
    su = setup_of(w, v)
    if not su:
        return []
    errs = []
    for h in _hooks(w, 'setup'):
        try:
            h.setup(rt, su)
        except Exception as e:                           # noqa: BLE001
            errs.append(str(e))
    sim = W._sim_of(rt)
    t = getattr(sim, 't', None)
    for tg in su.get('tags') or []:                       # the other worker's source is off (his lock on it)
        src = tg.get('source') or 'main'
        W.log_event(run, 'power', sim_t=t, on=False, setup=True, **({'source': src} if src != 'main' else {}))
        if src == 'main' and sim is not None:
            sim.set_power(False)
    if su.get('power') is False:
        for h in _hooks(w, 'power'):
            h.power(rt, False, None)
        if sim is not None:
            sim.set_power(False)
        W.log_event(run, 'power', sim_t=t, on=False, setup=True)
    if su.get('plc') == 'stop':
        _plc_stop(rt)
    return errs


# ======================================================================= what the panel shows
def view(w, v, s, rt):
    cfg = cfg_of(w, v)
    if not cfg:
        return None
    now = _sim_t(rt) if rt is not None else 0.0
    zs = [{'id': z.get('id'), 'label': z.get('label'), 'person': z.get('person'), 'comps': z.get('comps') or [],
           'occupied': z in occupied(cfg, s, now)} for z in cfg.get('zones') or []]
    srcs = sources(w, rt) if rt is not None else []
    for x in srcs:                                       # names for the panel (the engine keeps the names it was given)
        x['locks'] = [dict(k, who=_txt(w, k.get('owner')), what=_txt(w, k.get('note'))) for k in x.get('locks') or []]
    meter = all(h.meter_ok(rt) for h in _hooks(w, 'meter_ok')) if rt is not None else True
    return {'tester': bool(cfg.get('tester')), 'verify_at': cfg.get('verify_at'), 'prestart': bool(cfg.get('prestart')),
            'prestart_items': PRESTART_ITEMS, 'estop_test': cfg.get('estop_test'), 'checkout': list(cfg.get('checkout') or []),
            'zones': zs, 'guards': [{'id': g, 'open': g in (guards_open(w, cfg, rt) if rt is not None else [])} for g in cfg.get('guards') or []],
            'sources': srcs, 'meter_ok': meter, 'marks': {k: x['result'] for k, x in s['checks'].items()},
            'ded_labels': labels()}


def io_table(w, v, s, rt):
    """The checkout table: each point's PLC lamp, an input's field device actuated, an output forced and its field device moving."""
    W = _W()
    cfg = cfg_of(w, v)
    sim = W._sim_of(rt)
    if sim is None:
        return {'rows': [], 'plc': None}
    from . import scenes
    ins = sim.inputs()
    sim.apply_outputs({})                                # forced outputs through to the field devices now
    rows = []
    act = getattr(sim, 'actuated', None) or {}
    for nm in cfg.get('checkout') or []:
        e = sim.io_by_name.get(nm)
        if e is None:
            continue
        r = {'name': nm, 'addr': e.get('addr'), 'dir': e.get('dir'), 'label': e.get('comment') or nm, 'comp': e.get('comp')}
        if e.get('dir') == 'in':
            r.update(plc=bool(ins.get(nm)), actuated=bool(act.get(nm)))
        else:
            c = sim.comps.get(e.get('comp'))
            r.update(plc=bool(sim.outputs.get(nm)), forced=nm in sim.forced,
                     field=bool(c is not None and c.cmd.get(e.get('signal')) and not sim.power_off))
        m = s['checks'].get(nm)
        r['mark'] = m['result'] if m else None
        rows.append(r)
    return {'rows': rows, 'plc': scenes.plc_state(rt), 'power': not sim.power_off}


# ======================================================================= endpoints
def register_api(app, mgr, ctx):
    """The safety work order's own buttons: pre-start check, ask a person to leave, other workers' locks, the I/O checkout."""
    global _MGR
    _MGR = mgr
    from fastapi import Body, HTTPException, Request
    from .api import me, need_assignment
    W = _W()
    need_wo, rt_of, active = ctx['need_wo'], ctx['rt'], ctx['active']

    def _ctx(aid, request):
        u = me(request)
        a = need_assignment(u, aid)
        w, sp = need_wo(a)
        run = active(u, a)
        rt = rt_of(u, aid)
        v = W.variant(w, run['variant'])
        cfg = cfg_of(w, v)
        if not cfg:
            raise HTTPException(400, _tr('这张工单没有安全与调试项目'))
        return u, a, w, sp, run, rt, v, cfg

    def _t(rt):
        sim = W._sim_of(rt)
        return sim.t if sim is not None else None

    @app.post('/api/teach/assignments/{aid}/wo/prestart')
    async def wo_prestart(aid: int, request: Request, body: dict = Body(default={})):
        """送电前确认：在现场走一圈，看工具和短接线、防护门、人员、挂牌。返回现场看到的情况（问题要自己处理）。"""
        u, a, w, sp, run, rt, v, cfg = _ctx(aid, request)
        s = W.state_of(W.events(run['id']))
        found = unsafe_codes(w, cfg, s, rt)
        if rt is not None:                               # 短接线：学员接在触点两端、还没拆的线（电路工单才有）
            found += [_tr('短接线还接在 {t} 上', t=t) for h in _hooks(w, 'jumpers') for t in h.jumpers(rt)]
        lab = {x['id']: x.get('label') or x['id'] for x in sources(w, rt)}
        found += [_tr('{o} 挂的牌还在（{s}）', o=_txt(w, x.get('owner')), s=lab.get(x.get('source'), x.get('source'))) for x in _foreign(w, rt)]
        if s['tag']:
            found.append(_tr('自己挂的牌还没摘'))
        items = [str(x) for x in (body or {}).get('items') or [] if str(x) in PRESTART_ITEMS]
        W.log_event(run, 'prestart', sim_t=_t(rt), items=items, found=found)
        return {'ok': not found, 'found': found,
                'msg': _tr('送电前确认：现场没有发现问题') if not found else _tr('送电前确认发现：{x}', x=_tr('；').join(found))}

    @app.post('/api/teach/assignments/{aid}/wo/zone')
    async def wo_zone(aid: int, request: Request, body: dict = Body(...)):
        """请危险区里的人离开（他 leave_s 秒后走开）。"""
        u, a, w, sp, run, rt, v, cfg = _ctx(aid, request)
        z = next((z for z in cfg.get('zones') or [] if str(z.get('id')) == str(body.get('id'))), None)
        if z is None:
            raise HTTPException(400, _tr('没有这个区域：{z}', z=body.get('id')))
        W.log_event(run, 'zone', target=str(z.get('id')), sim_t=_t(rt), id=str(z.get('id')))
        return {'ok': True, 'msg': _tr('已请 {p} 离开{z}', p=z.get('person') or '-', z=z.get('label') or z.get('id'))}

    @app.post('/api/teach/assignments/{aid}/wo/tag_other')
    async def wo_tag_other(aid: int, request: Request, body: dict = Body(...)):
        """别人挂的牌：how=contact 联系挂牌人（他过一会儿来摘）；how=remove 自己摘掉（★）。"""
        u, a, w, sp, run, rt, v, cfg = _ctx(aid, request)
        how = 'remove' if body.get('how') == 'remove' else 'contact'
        src = str(body.get('source') or 'main')
        fl = _foreign(w, rt, src)
        if not fl:
            raise HTTPException(400, _tr('这里没有别人挂的牌'))
        owner = str(body.get('owner') or fl[0].get('owner') or '')
        rel = next((float(t.get('release_s', 15)) for t in setup_of(w, v).get('tags') or [] if t.get('owner') == owner), 15.0)
        for h in _hooks(w, 'other_tag'):
            err = h.other_tag(rt, src, owner, how, u['username'], rel)
            if err:
                raise HTTPException(400, err)
        if how == 'remove':
            W.log_event(run, 'safety', target=src, sim_t=_t(rt), code='other_tag', owner=owner, source=src)
            return {'ok': True, 'msg': _tr('摘掉了 {o} 挂的牌。只有挂牌人本人才能摘牌（★）', o=_txt(w, owner))}
        W.log_event(run, 'contact', target=src, sim_t=_t(rt), owner=owner, source=src)
        return {'ok': True, 'msg': _tr('已联系 {o}：他忙完手上的活会过来摘牌', o=_txt(w, owner))}

    @app.get('/api/teach/assignments/{aid}/wo/io')
    async def wo_io(aid: int, request: Request):
        u, a, w, sp, run, rt, v, cfg = _ctx(aid, request)
        return io_table(w, v, W.state_of(W.events(run['id'])), rt)

    @app.post('/api/teach/assignments/{aid}/wo/io_actuate')
    async def wo_io_actuate(aid: int, request: Request, body: dict = Body(...)):
        """打点（输入）：用手动作现场元件（挡一下光电、拿铁块靠近接近开关、按一下按钮），看 PLC 输入灯。"""
        u, a, w, sp, run, rt, v, cfg = _ctx(aid, request)
        nm = str(body.get('name') or '')
        if nm not in (cfg.get('checkout') or []):
            raise HTTPException(400, _tr('打点表里没有 {n}', n=nm))
        sim = W._sim_of(rt)
        err = sim.actuate(nm, bool(body.get('on', True)))
        if err:
            raise HTTPException(400, err)
        W.log_event(run, 'io_actuate', target=nm, sim_t=_t(rt), name=nm, on=bool(body.get('on', True)))
        return io_table(w, v, W.state_of(W.events(run['id'])), rt)

    @app.post('/api/teach/assignments/{aid}/wo/io_force')
    async def wo_io_force(aid: int, request: Request, body: dict = Body(...)):
        """打点（输出）：强制一个输出，看现场哪个执行元件动作（value=null 取消强制）。有人在危险区、防护门开着时强制记 ★。"""
        u, a, w, sp, run, rt, v, cfg = _ctx(aid, request)
        nm = str(body.get('name') or '')
        if nm not in (cfg.get('checkout') or []):
            raise HTTPException(400, _tr('打点表里没有 {n}', n=nm))
        val = body.get('value')
        s = W.state_of(W.events(run['id']))
        sim = W._sim_of(rt)
        err = sim.force(nm, val)
        if err:
            raise HTTPException(400, err)
        why = unsafe_codes(w, cfg, s, rt) if val not in (None, False, 0) else []
        if why:
            W.log_event(run, 'safety', target=nm, sim_t=_t(rt), code='force_unsafe', why=why)
        W.log_event(run, 'io_force', target=nm, sim_t=_t(rt), name=nm, value=val)
        r = io_table(w, v, W.state_of(W.events(run['id'])), rt)
        if why and (sp.get('mode') or 'practice') != 'exam':
            r['warn'] = _tr('危险：{x}。强制输出前先清场、关好防护门（★）', x=_tr('；').join(why))
        return r

    @app.post('/api/teach/assignments/{aid}/wo/io_check')
    async def wo_io_check(aid: int, request: Request, body: dict = Body(...)):
        """打点结论：这一点 ok（正常）/ bad（不对）。练习、考试都只记录，不告诉对错。"""
        u, a, w, sp, run, rt, v, cfg = _ctx(aid, request)
        nm = str(body.get('name') or '')
        if nm not in (cfg.get('checkout') or []):
            raise HTTPException(400, _tr('打点表里没有 {n}', n=nm))
        res = 'bad' if body.get('result') == 'bad' else 'ok'
        W.log_event(run, 'io_check', target=nm, sim_t=_t(rt), result=res, truth=truth(w, v, rt, nm))
        return {'ok': True, 'mark': res}

    @app.post('/api/teach/assignments/{aid}/wo/plc')
    async def wo_plc(aid: int, request: Request, body: dict = Body(...)):
        """PLC 切 RUN / STOP（打点做完再切 RUN）。"""
        u, a, w, sp, run, rt, v, cfg = _ctx(aid, request)
        from . import scenes
        st = scenes.plc_station(rt)
        p = scenes._plc(st) if st is not None else None
        if p is None:
            raise HTTPException(400, _tr('现场没有 PLC'))
        act = 'run' if body.get('action') == 'run' else 'stop'
        sim = W._sim_of(rt)
        if act == 'run':
            for nm in list(getattr(sim, 'actuated', None) or {}):
                sim.actuate(nm, None)
        err = p.run() if act == 'run' else p.stop()
        if err:
            raise HTTPException(400, err)
        if act == 'run':
            s = W.state_of(W.events(run['id']))
            ded = ['no_checkout'] if cfg.get('checkout') and not checkout_done(cfg, s) else []
            W.log_event(run, 'plc_run', sim_t=_t(rt), **({'ded': ded} if ded else {}))
        return {'ok': True, 'state': getattr(p, 'state', None)}
