"""Sim classes of the acquisition training. The gateway part owns the field devices of its task and the running gateway and steps
both; a field_device part only shows the state of the device with the same id. Registered into control/sim.py CLASSES."""
from __future__ import annotations

from ..control import sim as S
from . import engine as E
from . import field as F

STEP = 0.05                        # s: the devices and the gateway move in steps of this size, the same as in a grading run


class GatewayComp(S.Comp):
    def init(self):
        from . import tasks as T
        self.task = T.load(self.p.get('task'), translated=False)
        self.field = F.Field((self.task or {}).get('devices') or [], task=self.task)
        self.gw = E.Gateway(self.field, self.p.get('work'))
        self.acc = 0.0

    def step(self, dt):
        if self.sim.power_off:
            return
        self.acc += dt
        while self.acc >= STEP - 1e-9:
            self.acc -= STEP
            self.field.step(STEP)
            self.gw.step(STEP)

    def load(self, work):
        """Take over a changed configuration without a restart (points that did not change keep their values)."""
        self.p['work'] = work
        self.d.setdefault('params', {})['work'] = work
        self.gw.load(work)

    def view(self):
        cs = self.gw.conns.values()
        return {'n': len(self.gw.conns), 'on': sum(c.state == 'online' for c in cs), 'err': sum(c.state in ('error', 'offline') for c in cs)}

    def add_stats(self, s):
        s.setdefault('daq', {})[self.id] = {'conns': len(self.gw.conns), 'online': sum(c.state == 'online' for c in self.gw.conns.values()),
                                            'points': len(self.gw.points), 'good': sum(p.quality(self.gw.t) == 'good' for p in self.gw.points.values())}


class FieldDeviceComp(S.Comp):
    def dev(self):
        for c in self.sim.comps.values():
            if isinstance(c, GatewayComp) and self.id in c.field.devs:
                return c.field.devs[self.id]
        return None

    def view(self):
        d = self.dev()
        if d is None:
            return {}
        v = d.model.v
        out = {'run': int(bool(v.get('run', v.get('state', 1)))) if d.power else 0, 'on': int(d.power)}
        if 'mix' in v:                         # mixing tank: the shaft, the level on the load cells and the inlet valve can be seen
            out.update(run=int(bool(v['mix'] and d.power)), lv=round(v['w'] / 1000, 2), vo=int(v['valve']))
        return out


CLASSES = {'daq_gateway': GatewayComp, 'field_device': FieldDeviceComp}
