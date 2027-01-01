"""OPC UA and MQTT connections of the gateway (no Modbus frames: a session with named data).

OPC UA   The gateway logs in, then reads nodes: by polling (Read, every period) or by subscription (the server samples at the period and
         sends only what changed). A point names a node: ns=2;s=Filler.Status.SpeedAct.
MQTT     The gateway logs in to the broker and subscribes to the topics of its points. The devices publish when they want to; a point
         names a topic and the place of its value in the JSON message: d.vib.rms or values.0.v.
The messages are shown the way a protocol analyser lists them: service or packet name, a summary, the content.
"""
from __future__ import annotations

import json
import re

RETRY_S = 5.0
TAKEN_S = 3.0                             # MQTT: how soon another client with the same ID pushes this one out


def login_error(net, d):
    """'' | 'anon' (a user name is needed) | 'login' (wrong user name or password)."""
    if not net.get('user'):
        return ''
    if not d.get('user'):
        return 'anon'
    return '' if (d.get('user'), d.get('password')) == (net['user'], net.get('password') or '') else 'login'


def _reach(gw, c, dev_ok):
    """Open the TCP connection: True, or the error is noted and the line is busy for the returned seconds."""
    up, dev = gw.field.tcp(c.d['host'], c.d['port'])
    code = 'unreachable' if not up else 'refused' if dev is None else '' if dev_ok(dev) else 'protocol'
    if code:
        gw._frame(c, 'err', code=code)
        gw._fail(c, {'code': code, 'host': c.d['host'] or '—', 'port': c.d['port']}, hold=RETRY_S)
        return None, 3.0 if code == 'unreachable' else 0.05
    return dev, 0


# ---------------------------------------------------------------- OPC UA
def show(x):
    return ('true' if x else 'false') if isinstance(x, bool) else f'{x:.6g}' if isinstance(x, float) else str(x)


def read_ua(gw, c, b):
    """One Read, or one publishing cycle of a subscription; -> how long the connection was busy (s)."""
    d, t = c.d, gw.t
    if not c.open:
        dev, busy = _reach(gw, c, lambda x: x.proto == 'opcua')
        if dev is None:
            return busy
        gw._frame(c, 'tx', op='CreateSession', sum=f"opc.tcp://{d['host']}:{d['port']}", body='UserIdentity: ' + (d['user'] or 'Anonymous'))
        why = login_error(dev.net, d)
        if why:
            gw._frame(c, 'rx', op='ActivateSession', sum='BadIdentityTokenRejected' if why == 'anon' else 'BadUserAccessDenied')
            gw._fail(c, {'code': 'ua_' + why}, hold=RETRY_S)
            c.state = 'offline'
            return 0.05
        gw._frame(c, 'rx', op='ActivateSession', sum='Good')
        c.open, c.sent, c.subs = True, {}, set()
    up, dev = gw.field.tcp(d['host'], d['port'])
    if dev is None:                                            # the device went away while the session was open
        c.polls += 1
        gw._frame(c, 'err', code='timeout', ms=d['timeout_ms'])
        gw._fail(c, {'code': 'timeout', 'ms': d['timeout_ms']}, b)
        if c.state == 'offline':
            c.open = False
        return d['timeout_ms'] / 1000
    c.polls += 1
    got = [(p, dev.node(p.d['node'])) for p in b.points if p.d.get('node')]
    if got and d['mode'] == 'sub' and b.period not in c.subs:
        c.subs.add(b.period)
        gw._frame(c, 'tx', op='CreateSubscription', sum=f'{b.period * 1000:g} ms')
    dur = 0.004 + 0.0003 * len(got) + dev.delay
    line = lambda p, r: f"{p.d['node'] or '—'} = {show(r[1])} ({r[2]})" if r[0] == 'ok' else f"{p.d['node'] or '—'}  {r[1]}"  # noqa: E731
    if d['mode'] == 'sub':
        new = [(p, r) for p, r in got if c.sent.get(p.d['id']) != (p.d['node'], r)]
        if new:
            gw._frame(c, 'rx', op='Publish', sum=f'DataChange · {len(new)}', body='\n'.join(line(p, r) for p, r in new))
        c.sent.update({p.d['id']: (p.d['node'], r) for p, r in new})
    elif got:
        gw._frame(c, 'tx', op='Read', sum=str(len(got)), body='\n'.join(p.d['node'] or '—' for p, _r in got))
        gw._frame(c, 'rx', op='Read', sum=str(len(got)), body='\n'.join(line(p, r) for p, r in got), ms=round(dur * 1000, 1))
    c.ms = dur * 1000 if c.ms is None else c.ms + (dur * 1000 - c.ms) * 0.2
    c.fails, c.state = 0, 'online'
    for p in b.points:
        if not p.d.get('node'):
            p.bad({'code': 'ua_none'})
    for p, r in got:
        if r[0] == 'ok' and not isinstance(r[1], str):
            p.take(int(r[1]) if isinstance(r[1], bool) else r[1], f'{show(r[1])} ({r[2]})', t)
            if gw.on_sample:
                gw.on_sample(p)
        else:
            p.bad({'code': 'ua_text'} if r[0] == 'ok' else {'code': {'BadNodeIdUnknown': 'ua_node', 'BadAttributeIdInvalid': 'ua_folder'}[r[1]], 'node': p.d['node'] or '—'})
            c.errs += 1
    c.err = next((p.err for p in b.points if p.err), None)
    return dur


# ---------------------------------------------------------------- MQTT
def matches(flt, topic):
    """Does a topic fit a subscription (+ one level, # the rest)?"""
    f, t = str(flt or '').split('/'), topic.split('/')
    for i, x in enumerate(f):
        if x == '#':
            return True
        if i >= len(t) or x not in ('+', t[i]):
            return False
    return len(f) == len(t)


def keys(path):
    """'d.vib.rms', '$.values[0].v' -> the keys one after the other."""
    return [k for k in re.split(r'[.\[\]]+', re.sub(r'^\$\.?', '', str(path or '').strip())) if k]


def dig(msg, path):
    """The value at a path in a JSON message -> ('ok', number, text) | ('path' | 'notnum', None, '')."""
    x = msg
    for k in keys(path):
        if isinstance(x, dict) and k in x:
            x = x[k]
        elif isinstance(x, list) and k.isdigit() and int(k) < len(x):
            x = x[int(k)]
        else:
            return 'path', None, ''
    if isinstance(x, bool):
        return 'ok', int(x), json.dumps(x)
    if isinstance(x, str):                                     # many devices send numbers as text
        try:
            return 'ok', float(x), json.dumps(x)
        except ValueError:
            return 'notnum', None, ''
    return ('ok', x, json.dumps(x)) if isinstance(x, (int, float)) else ('notnum', None, '')


def _deliver(gw, c, m, only=None, log=True):
    """Hand a message to the points that want it. only: points that just came, the message is one the broker had kept; its values are
    not from now, so scoring does not look at them."""
    pts = [p for b in c.blocks for p in b.points if matches(p.d.get('topic'), m['topic']) and (only is None or p in only)]
    if not pts:
        return
    if log:
        gw._frame(c, 'rx', op='PUBLISH', sum=m['topic'], body=m['payload'])
        c.polls += 1
    msg = json.loads(m['payload'])
    for p in pts:
        st, x, txt = dig(msg, p.d.get('path'))
        if st == 'ok':
            p.take(x, txt, m['t'])
            if gw.on_sample and only is None:
                gw.on_sample(p)
        else:
            c.errs += 1
            p.bad({'code': 'mq_' + st, 'path': p.d.get('path') or '—'})


def step_mqtt(gw, c):
    """Connect, subscribe, take in what the broker delivers. Runs in every step: messages come when they come."""
    d, t, fld = c.d, gw.t, gw.field
    if not c.blocks:
        c.open, c.subs = False, set()
        return
    if not c.open:
        if t < c.blocks[0].due:
            return
        dev, busy = _reach(gw, c, lambda x: x.proto == 'mqtt')
        if dev is None:
            c.blocks[0].due = max(c.blocks[0].due, t + busy)
            return
        gw._frame(c, 'tx', op='CONNECT', sum=d['client'], body=f"client id: {d['client']}\nuser name: {d['user'] or '—'}")
        if login_error(dev.net, d):
            gw._frame(c, 'rx', op='CONNACK', sum='5 not authorized')
            gw._fail(c, {'code': 'mq_login'}, hold=RETRY_S)
            c.state = 'offline'
            return
        gw._frame(c, 'rx', op='CONNACK', sum='0 accepted')
        c.open, c.state, c.err, c.fails, c.subs, c.msg = True, 'online', None, 0, set(), fld.mseq
        c.kick = t + TAKEN_S if (d['host'], d['port'], d['client']) in fld.clients else None
    if c.kick and t >= c.kick:                                 # a client ID can be logged in only once: the server drops the older connection
        c.kick, c.kicks = None, c.kicks + 1
        gw._frame(c, 'rx', op='DISCONNECT', sum='142 session taken over', body=f"client id: {d['client']}")
        gw._fail(c, {'code': 'mq_taken', 'client': d['client']}, hold=RETRY_S)
        c.open, c.state = False, 'offline'
        return
    at = (d['host'], d['port'])
    if not fld.tcp(*at)[0]:
        c.open = False
        return
    want = {p.d.get('topic') for b in c.blocks for p in b.points if p.d.get('topic')}
    new = sorted(want - c.subs)
    if new:
        gw._frame(c, 'tx', op='SUBSCRIBE', sum=', '.join(new))
    fresh = [p for b in c.blocks for p in b.points if p.q == 'wait']
    if fresh:                                                  # the broker sends the last message it kept for a topic right away
        for m in fld.retained.get(at, {}).values():
            if m['n'] <= c.msg:
                _deliver(gw, c, m, fresh, bool(new))
    c.subs = want
    for m in fld.mq:
        if m['n'] > c.msg and m['at'] == at:
            _deliver(gw, c, m)
    c.msg = fld.mseq
    c.err = next((p.err for b in c.blocks for p in b.points if p.err), None)
