"""The field devices of an acquisition task: small process models, their register maps and how they answer.

A device type (manuals/devices.json) has a process model (MODELS) that keeps the true values `v` in engineering units, and a register
map: {key, label, unit, area, addr, dtype, order, scale, dec, …}. The raw register content is always computed from the true value,
so what a correct gateway shows is the value on the instrument's own display.
"""
from __future__ import annotations

import json
import math
import os
import random

from ..i18n import content
from . import codec as C

HERE = os.path.dirname(os.path.abspath(__file__))
DEV_FILE = os.path.join(HERE, 'manuals', 'devices.json')
_cache: dict = {}


def _types():
    mt = os.path.getmtime(DEV_FILE)
    if _cache.get('mt') != mt:
        with open(DEV_FILE, encoding='utf-8') as f:
            _cache.update(mt=mt, d=json.load(f))
    return _cache['d']


def device_type(tid, translated=False):
    """One device type (register map, notes); translated: display texts in the current language."""
    d = _types().get(str(tid))
    return content(d, DEV_FILE) if translated and d else d


def device_types():
    return list(_types())


# ---------------------------------------------------------------- process models: step(dt) moves the true values v
class Model:
    ops: tuple = ()                       # what the operator can do at the device: (operation, …)

    def __init__(self, seed=1, init=None):
        self.r = random.Random(seed)
        self.t = 0.0
        self.v: dict = {}
        self.on = True
        self.start()
        if init:
            self.v.update(init)

    def start(self):
        pass

    def noise(self, key, target, tau, sigma, dt):
        """First-order drift towards a target with a little noise."""
        x = self.v[key]
        self.v[key] = x + (target - x) * min(1.0, dt / tau) + self.r.gauss(0, sigma) * math.sqrt(dt)

    def step(self, dt):
        self.t += dt

    def operate(self, op, value=None):
        return False


class Compressor(Model):
    """Screw compressor: loads up to 0.75 MPa, unloads down to 0.62 MPa."""
    ops = ('start', 'stop')

    def start(self):
        self.v = {'p': 0.688, 't': 78.0, 'state': 2, 'run': 1, 'load': 1, 'alarm': 0, 'hours': 12846.3, 'kw': 36.5}
        self.use = 0.5

    def step(self, dt):
        super().step(dt)
        v = self.v
        self.use += (0.5 - self.use) * dt / 30 + self.r.gauss(0, 0.05) * math.sqrt(dt)
        self.use = max(0.2, min(0.8, self.use))
        if self.on:
            if v['load'] and v['p'] >= 0.75:
                v['load'] = 0
            elif not v['load'] and v['p'] <= 0.62:
                v['load'] = 1
            v['hours'] += dt / 3600
        else:
            v['load'] = 0
        v['p'] = max(0.0, v['p'] + dt * ((0.018 if v['load'] else 0.0) - 0.014 * self.use * (1 if v['p'] > 0.02 else 0)))
        self.noise('t', (84.0 if v['load'] else 74.0) if self.on else 26.0, 40, 0.05, dt)
        self.noise('kw', (37.0 if v['load'] else 14.5) if self.on else 0.0, 1.5, 0.12 if self.on else 0.0, dt)
        v['kw'] = max(0.0, v['kw'])
        v['run'] = 1 if self.on else 0
        v['state'] = 0 if not self.on else 2 if v['load'] else 1

    def operate(self, op, value=None):
        self.on = op == 'start'
        return True


class Meter(Model):
    """Three-phase power meter behind 100/5 A current transformers: the register holds the current on the 5 A side."""

    def start(self):
        self.v = {'ua': 230.4, 'ub': 231.1, 'uc': 229.8, 'ia': 58.0, 'hz': 50.0, 'pf': 0.91, 'kw': 36.0, 'kwh': 184263.57}

    def step(self, dt):
        super().step(dt)
        v = self.v
        for k, u in (('ua', 230.4), ('ub', 231.1), ('uc', 229.8)):
            self.noise(k, u, 20, 0.15, dt)
        self.noise('hz', 50.0, 10, 0.008, dt)
        self.noise('ia', 62 + 16 * math.sin(self.t / 9), 4, 0.6, dt)
        self.noise('pf', 0.91, 15, 0.002, dt)
        v['pf'] = min(0.99, v['pf'])
        v['kw'] = 3 * v['ua'] * v['ia'] * v['pf'] / 1000
        v['kwh'] += v['kw'] * dt / 3600


class ColdRoom(Model):
    """Cold store controller: about -18 °C, cooling between -18.8 and -17.4, a defrost heater, a door."""
    ops = ('door_open', 'door_close')

    def start(self):
        self.v = {'t': -18.1, 'te': -24.5, 'sp': -18.0, 'cool': 1, 'door': 0, 'hum': 82.0}

    def step(self, dt):
        super().step(dt)
        v = self.v
        if v['cool'] and v['t'] <= -18.8:
            v['cool'] = 0
        elif not v['cool'] and v['t'] >= -17.4:
            v['cool'] = 1
        v['t'] += dt * ((-0.055 if v['cool'] else 0.028) + (0.09 if v['door'] else 0.0)) + self.r.gauss(0, 0.004) * math.sqrt(dt)
        self.noise('te', -27.0 if v['cool'] else -19.0, 25, 0.03, dt)
        self.noise('hum', 90.0 if v['door'] else 82.0, 20, 0.05, dt)

    def operate(self, op, value=None):
        self.v['door'] = 1 if op == 'door_open' else 0
        return True


class PumpDrive(Model):
    """Pump on a frequency converter: the set frequency changes every 12 s."""
    ops = ('start', 'stop')

    def start(self):
        self.v = {'f': 38.0, 'fs': 38.0, 'a': 11.8, 'rpm': 1094, 'run': 1, 'fwd': 1, 'fault': 0, 'code': 0, 'at_speed': 1}
        self.next = 12.0

    def step(self, dt):
        super().step(dt)
        v = self.v
        if self.t >= self.next:
            self.next += 12.0
            v['fs'] = round(self.r.uniform(28, 49), 1)
        tgt = v['fs'] if self.on else 0.0
        d = max(-3.0 * dt, min(3.0 * dt, tgt - v['f']))
        v['f'] += d
        v['at_speed'] = 1 if self.on and abs(tgt - v['f']) < 0.05 else 0
        v['run'] = 1 if v['f'] > 0.2 else 0
        v['fwd'] = v['run']
        self.noise('a', (4.6 + 7.4 * (v['f'] / 38) ** 2) if v['run'] else 0.0, 0.8, 0.04 if v['run'] else 0.0, dt)
        v['a'] = max(0.0, v['a'])
        v['rpm'] = v['f'] * 60 / 2 * 0.96

    def operate(self, op, value=None):
        self.on = op == 'start'
        return True


class FlowMeter(Model):
    """Water flow meter: rate and running total."""

    def start(self):
        self.v = {'q': 42.0, 'total': 86120.418, 'tw': 21.4}

    def step(self, dt):
        super().step(dt)
        self.noise('q', 42 + 9 * math.sin(self.t / 11), 3, 0.35, dt)
        self.v['q'] = max(0.0, self.v['q'])
        self.v['total'] += self.v['q'] * dt / 3600
        self.noise('tw', 21.4, 60, 0.01, dt)


class ClimateSensor(Model):
    """Workshop temperature and humidity."""

    def start(self):
        self.v = {'t': 24.6, 'h': 51.0}

    def step(self, dt):
        super().step(dt)
        self.noise('t', 24.6 + 1.5 * math.sin(self.t / 40), 15, 0.04, dt)
        self.noise('h', 51 + 5 * math.sin(self.t / 55), 15, 0.12, dt)


MODELS = {'compressor': Compressor, 'meter': Meter, 'cold_room': ColdRoom, 'pump_drive': PumpDrive, 'flow': FlowMeter, 'climate': ClimateSensor}


# ---------------------------------------------------------------- devices
class Device:
    """One device of a task: d = {id, type, label, net: {ip, port, unit} | {com, unit, baud, parity, stop}, init?}."""

    def __init__(self, d, seed=1):
        self.d, self.id, self.net = d, str(d['id']), dict(d.get('net') or {})
        self.typ = device_type(d['type'])
        self.model = MODELS[self.typ['model']](seed, d.get('init'))
        self.regs = {r['key']: r for r in self.typ['regs']}
        self.power = True
        self.delay = float(self.typ.get('delay_ms') or 6) / 1000

    @property
    def serial(self):
        return 'com' in self.net

    def true(self, key):
        """True value of a register map entry in engineering units (what the instrument's own display shows)."""
        r = self.regs[key]
        x = self.model.v[r.get('src') or key]
        return x

    def raw(self, r) -> bytes:
        v = (float(self.model.v[r.get('src') or r['key']]) - float(r.get('offset') or 0)) / float(r.get('scale') or 1)
        return C.encode(v, r['dtype'], r.get('order') or 'ABCD')

    def _word_bits(self, r):
        """A status word: its bits come from the values named in r['bits'] = {bit: value key}."""
        w = 0
        for b, k in r['bits'].items():
            if self.model.v.get(k):
                w |= 1 << int(b)
        return C.encode(w, 'uint16', r.get('order') or 'ABCD')

    def read(self, fc, addr, qty):
        """Answer of the device to a read request: ('ok', data bytes) | ('exc', code) | None (no answer)."""
        if not self.power:
            return None
        area = C.FC_AREA.get(fc)
        spans = (self.typ.get('ranges') or {}).get(area)
        if not spans:
            return 'exc', 1
        if qty < 1 or qty > (2000 if area in C.BIT_AREAS else 125):
            return 'exc', 3
        if not any(a <= addr and addr + qty - 1 <= b for a, b in spans):
            return 'exc', 2
        if area in C.BIT_AREAS:
            on = {r['addr']: bool(self.model.v[r.get('src') or r['key']]) for r in self.typ['regs'] if r['area'] == area}
            return 'ok', C.pack_bits([on.get(a, False) for a in range(addr, addr + qty)])
        buf = bytearray(qty * 2)
        for r in self.typ['regs']:
            if r['area'] != area or not (r['addr'] < addr + qty and r['addr'] + C.regs_of(r['dtype']) > addr):
                continue
            data = self._word_bits(r) if r.get('bits') else self.raw(r)
            for i in range(0, len(data), 2):
                a = r['addr'] + i // 2 - addr
                if 0 <= a < qty:
                    buf[a * 2:a * 2 + 2] = data[i:i + 2]
        return 'ok', bytes(buf)


class Field:
    def __init__(self, devices, seed=1):
        self.devs = {str(d['id']): Device(d, seed + 17 * i) for i, d in enumerate(devices)}
        self.t = 0.0

    def step(self, dt):
        self.t += dt
        for d in self.devs.values():
            if d.power:
                d.model.step(dt)

    def tcp(self, host, port):
        """Devices behind an IP address: (reachable, device listening on the port)."""
        at = [d for d in self.devs.values() if not d.serial and d.net.get('ip') == host and d.power]
        return bool(at), next((d for d in at if int(d.net.get('port') or 502) == port), None)

    def on_bus(self, com):
        return [d for d in self.devs.values() if d.serial and d.net.get('com') == com]

    def panel(self, dev, dec=True):
        """The instrument's own display: [{key, value}] of the register map entries marked for it."""
        out = []
        for k in dev.typ.get('panel') or []:
            r = dev.regs[k]
            x = dev.true(k)
            out.append({'key': k, 'value': round(float(x), int(r.get('dec') or 0)) if dec else x})
        return out if dev.power else []
