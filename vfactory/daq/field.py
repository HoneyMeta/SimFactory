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
from collections import deque

from ..i18n import content
from . import codec as C
from . import upload as U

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


class Filler(Model):
    """Rotary filling machine: ramps to the set speed, counts bottles, rejects one now and then; the tank is refilled when it runs low."""
    ops = ('start', 'stop')

    def start(self):
        self.v = {'speed': 118.0, 'speed_set': 120.0, 'state': 2, 'good': 48210, 'reject': 37, 'temp': 8.4, 'level': 71.0, 'level_low': 55.0, 'feed': 1}
        self.acc, self.bad = 0.0, 23.0

    def step(self, dt):
        super().step(dt)
        v = self.v
        tgt = v['speed_set'] if self.on else 0.0
        v['speed'] += max(-25 * dt, min(12 * dt, tgt - v['speed']))
        if self.on:
            v['speed'] += self.r.gauss(0, 0.6) * math.sqrt(dt)
        v['speed'] = max(0.0, v['speed'])
        v['state'] = 0 if v['speed'] < 0.5 else 2 if abs(v['speed'] - tgt) < 6 else 1
        self.acc += v['speed'] / 60 * dt
        while self.acc >= 1:
            self.acc -= 1
            self.bad -= 1
            if self.bad <= 0:
                v['reject'] += 1
                self.bad = self.r.uniform(15, 40)
            else:
                v['good'] += 1
        v['feed'] = 1 if v['level'] < v['level_low'] or (v['feed'] and v['level'] < 88) else 0
        v['level'] = max(0.0, min(100.0, v['level'] + dt * (0.9 * v['feed'] - 0.35 * v['speed'] / 120)))
        self.noise('temp', 8.4 + 0.8 * math.sin(self.t / 25), 10, 0.03, dt)

    def operate(self, op, value=None):
        self.on = op == 'start'
        return True


class Vibration(Model):
    """Battery-powered vibration and temperature sensor on a bearing."""

    def start(self):
        self.v = {'t': 41.2, 'rms': 2.1, 'peak': 6.4, 'bat': 87.0, 'rssi': -67}

    def step(self, dt):
        super().step(dt)
        base = getattr(self, 'base', None)
        if base is None:
            base = self.base = (self.v['t'], self.v['rms'])
        self.noise('t', base[0] + 2.2 * math.sin(self.t / 30), 12, 0.05, dt)
        self.noise('rms', base[1] + 0.35 * math.sin(self.t / 8), 2, 0.05, dt)
        self.v['rms'] = max(0.1, self.v['rms'])
        self.v['peak'] = self.v['rms'] * 3.05
        self.v['bat'] = max(0.0, self.v['bat'] - dt / 36000)
        self.v['rssi'] = -67 + round(3 * math.sin(self.t / 13))


class Moulding(Model):
    """Injection moulding machine: a cycle of about 14 s, one shot per cycle."""
    ops = ('start', 'stop')

    def start(self):
        self.v = {'cycle': 14.2, 'shots': 90417, 'z1': 221.0, 'z2': 228.0, 'clamp': 0.0, 'clamp_max': 1250.0, 'state': 2, 'set1': 220.0, 'mould': 1}
        self.x, self.len = 0.0, 14.2

    def step(self, dt):
        super().step(dt)
        v = self.v
        if self.on:
            self.x += dt
            if self.x >= self.len:
                v['cycle'], v['shots'] = self.len, v['shots'] + 1
                self.x, self.len = 0.0, self.r.uniform(13.6, 14.9)
        else:
            self.x = 0.0
        shut = self.on and 1.5 < self.x < 11
        v['mould'] = 0 if shut else 1
        v['clamp'] += ((v['clamp_max'] if shut else 0.0) - v['clamp']) * min(1.0, dt / 0.4)
        v['state'] = 2 if self.on else 0
        self.noise('z1', 221 + 2 * math.sin(self.t / 21), 8, 0.08, dt)
        self.noise('z2', 228 + 2 * math.sin(self.t / 27), 8, 0.08, dt)

    def operate(self, op, value=None):
        self.on = op == 'start'
        return True


class WaterMeter(Model):
    """Smart water meter in the cooling circuit."""

    def start(self):
        self.v = {'q': 6.2, 'total': 20571.38, 'press': 0.42}

    def step(self, dt):
        super().step(dt)
        self.noise('q', 6.2 + 1.4 * math.sin(self.t / 17), 3, 0.08, dt)
        self.v['q'] = max(0.0, self.v['q'])
        self.v['total'] += self.v['q'] * dt / 3600
        self.noise('press', 0.42, 10, 0.002, dt)


class HotWater(Model):
    """Hot water station: a burner holds the supply temperature at the set value, a pump runs at a varying speed."""
    ops = ('start', 'stop', 'sp_up', 'sp_down')

    def start(self):
        self.v = {'sp': 60.0, 'ts': 59.6, 'tr': 50.4, 'p': 0.412, 'f': 42.0, 'a': 7.9, 'burn': 38, 'state': 2, 'ta': 21.3, 'sec': 1234.0, 'fw': 263, 'sta': 5, 'hi': 85.0, 'hys': 2.0}

    def step(self, dt):
        super().step(dt)
        v, on = self.v, self.on
        v['sec'] = (v['sec'] + dt) % 65536
        v['burn'] = max(0.0, min(100.0, 38 + (v['sp'] - v['ts']) * 9)) if on else 0
        self.noise('ts', v['sp'] + 0.5 * math.sin(self.t / 7) if on else v['ta'], 9 if on else 90, 0.03, dt)
        self.noise('tr', v['ts'] - 9.2 if on else v['ta'], 12 if on else 80, 0.03, dt)
        self.noise('f', 42 + 4 * math.sin(self.t / 15) if on else 0.0, 1.2, 0.05 if on else 0.0, dt)
        v['f'] = max(0.0, v['f']) if on or v['f'] > 0.05 else 0.0
        self.noise('a', 7.9 * (v['f'] / 42) ** 2, 0.8, 0.02 if on else 0.0, dt)
        v['a'] = max(0.0, v['a'])
        self.noise('p', 0.412 + 0.012 * math.sin(self.t / 11) if on else 0.21, 2, 0.0006, dt)
        v['state'] = 0 if not on else 1 if v['ts'] < v['sp'] - 0.8 else 2
        self.noise('ta', 21.3, 60, 0.01, dt)

    def operate(self, op, value=None):
        if op in ('sp_up', 'sp_down'):
            self.v['sp'] = max(40.0, min(75.0, self.v['sp'] + (1.0 if op == 'sp_up' else -1.0)))
        else:
            self.on = op == 'start'
        return True


class Mixer(Model):
    """Mixing tank on load cells: an inlet valve, a mixer, a heated jacket; a little product is always drawn off."""
    ops = ('valve_open', 'valve_close', 'mix_on', 'mix_off', 'heat_on', 'heat_off')

    def start(self):
        self.v = {'w': 412.6, 'target': 800.0, 'total': 183264.5, 't': 31.8, 'tj': 33.0, 'rpm': 62.0, 'a': 5.8, 'sec': 40211.0, 'power': 1, 'mix': 1, 'valve': 0, 'heat': 0, 'remote': 1}

    def step(self, dt):
        super().step(dt)
        v = self.v
        v['sec'] = (v['sec'] + dt) % 65536
        q = 4.2 if v['valve'] and v['w'] < 980 else 0.0
        v['w'] = max(60.0, v['w'] + (q - 0.35) * dt)
        v['total'] += q * dt
        self.noise('tj', 78.0 if v['heat'] else v['t'] + 0.8, 14 if v['heat'] else 25, 0.03, dt)
        v['t'] += (v['tj'] - v['t']) * dt / 70 - (v['t'] - 24) * dt / 900 + self.r.gauss(0, 0.01) * math.sqrt(dt)
        self.noise('rpm', 62.0 if v['mix'] else 0.0, 1.5, 0.15 if v['mix'] else 0.0, dt)
        v['rpm'] = max(0.0, v['rpm'])
        self.noise('a', 5.8 * v['rpm'] / 62 * (0.8 + v['w'] / 2000), 0.6, 0.03 if v['mix'] else 0.0, dt)
        v['a'] = max(0.0, v['a'])

    def operate(self, op, value=None):
        k, x = op.split('_')
        self.v[k] = 1 if x in ('open', 'on') else 0
        return True


class Chiller(Model):
    """Water chiller: the compressor holds the outlet near 7 °C."""
    ops = ('start', 'stop')

    def start(self):
        self.v = {'tout': 7.1, 'tin': 12.3, 'a': 41.3, 'hours': 8342.7, 'state': 2, 'fw': 230, 'typ': 7}

    def step(self, dt):
        super().step(dt)
        v = self.v
        self.noise('tout', 7.1 + 0.5 * math.sin(self.t / 9) if self.on else 14.0, 8 if self.on else 40, 0.02, dt)
        self.noise('tin', v['tout'] + 5.2 + 0.4 * math.sin(self.t / 13) if self.on else 15.0, 8 if self.on else 40, 0.02, dt)
        self.noise('a', 41.3 + 4 * math.sin(self.t / 9) if self.on else 0.0, 1.2, 0.1 if self.on else 0.0, dt)
        v['a'] = max(0.0, v['a'])
        v['hours'] += dt / 3600 if self.on else 0
        v['state'] = 2 if self.on else 0

    def operate(self, op, value=None):
        self.on = op == 'start'
        return True


MODELS = {'hot_water': HotWater, 'mixer': Mixer, 'chiller': Chiller, 'filler': Filler, 'vibration': Vibration, 'moulding': Moulding, 'water': WaterMeter, 'compressor': Compressor, 'meter': Meter, 'cold_room': ColdRoom, 'pump_drive': PumpDrive, 'flow': FlowMeter, 'climate': ClimateSensor}


EPOCH = 1793606400                        # time stamp in the messages when the simulation starts
EMPTY_S = 54000                           # s: how long ago a sensor with an empty battery sent its last message
# work that can be done at a device: key -> (lowest, highest value). In troubleshooting tasks 'found' says how things are at the start
SITE = {'power': (0, 1), 'battery': (0, 1), 'module': (0, 1), 'unit': (1, 247), 'baud': (300, 921600)}


# ---------------------------------------------------------------- devices
class Device:
    """One device of a task: d = {id, type, label, net, init?}, net = {ip, port, unit} | {com, unit, baud, parity, stop} |
    {proto: opcua, ip, port, user?, password?} | {proto: mqtt, ip, port (the broker), topic, user?, password?}."""

    def __init__(self, d, seed=1):
        self.d, self.id, self.net = d, str(d['id']), dict(d.get('net') or {})
        self.typ = device_type(d['type'])
        self.model = MODELS[self.typ['model']](seed, d.get('init'))
        self.regs = {r['key']: r for r in self.typ['regs']}
        self.proto = 'modbus_rtu' if 'com' in self.net else self.net.get('proto') or 'modbus_tcp'
        self.nodes = {r['node']: r for r in self.typ['regs'] if r.get('node')}
        self.power = True
        self.frozen = None                   # the communication part hangs: it keeps answering with these values
        self.delay = float(self.typ.get('delay_ms') or 6) / 1000

    @property
    def serial(self):
        return 'com' in self.net

    def true(self, key):
        """True value of a register map entry in engineering units (what the instrument's own display shows)."""
        r = self.regs[key]
        x = self.model.v[r.get('src') or key]
        return x

    @property
    def img(self):
        """The values the registers are filled from."""
        return self.frozen or self.model.v

    def raw(self, r) -> bytes:
        v = (float(self.img[r.get('src') or r['key']]) - float(r.get('offset') or 0)) / float(r.get('scale') or 1)
        return C.encode(v, r['dtype'], r.get('order') or 'ABCD')

    def plain(self, r):
        """The value as an OPC UA node or a field of a message holds it (number, truth value or text)."""
        if 'text' in r:
            return r['text']
        v = (float(self.model.v[r.get('src') or r['key']]) - float(r.get('offset') or 0)) / float(r.get('scale') or 1)
        t = r['dtype'].lower()
        if t == 'boolean':
            return bool(v)
        if t[0] in 'iu':
            return int(math.floor(v + 0.5))
        if r.get('digits') is not None:
            return round(v, int(r['digits'])) if int(r['digits']) else int(math.floor(v + 0.5))
        return v

    def node(self, nid):
        """Read one OPC UA node: ('ok', value, type) | ('bad', status code)."""
        r = self.nodes.get(str(nid or '').strip())
        if r is None:
            return 'bad', 'BadNodeIdUnknown'
        return ('bad', 'BadAttributeIdInvalid') if r['dtype'] == 'Folder' else ('ok', self.plain(r), r['dtype'])

    def message(self, now):
        """The JSON message an MQTT device publishes: the template of its type with '@key' replaced by values."""
        def fill(x):
            if isinstance(x, dict):
                return {k: fill(v) for k, v in x.items()}
            if isinstance(x, list):
                return [fill(v) for v in x]
            if isinstance(x, str) and x.startswith('@'):
                return int(EPOCH + now) if x == '@ts' else self.d.get('serial') or self.id if x == '@id' else self.plain(self.regs[x[1:]])
            return x
        return json.dumps(fill(self.typ['payload']), ensure_ascii=False, separators=(',', ':'))

    def _word_bits(self, r):
        """A status word: its bits come from the values named in r['bits'] = {bit: value key}."""
        w = 0
        for b, k in r['bits'].items():
            if self.img.get(k):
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
            on = {r['addr']: bool(self.img[r.get('src') or r['key']]) for r in self.typ['regs'] if r['area'] == area}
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
    def __init__(self, devices, seed=1, task=None):
        self.devs = {str(d['id']): Device(d, seed + 17 * i) for i, d in enumerate(devices)}
        self.t = 0.0
        # MQTT: recent messages, the last one of every topic, the ones the broker keeps (retained)
        self.mq: deque = deque(maxlen=300)
        self.mseq = 0
        self.last: dict = {}
        self.retained: dict = {}
        self.pub = {k: 0.3 + 0.45 * i for i, (k, d) in enumerate(self.devs.items()) if d.proto == 'mqtt'}
        # troubleshooting tasks: what is wrong at the devices, other clients on the broker, messages of devices that are gone
        t = task or {}
        self.epoch, self.wan = EPOCH, True                      # wan: the line to the outside, where the platform is
        self.plat = U.Platform(t['platform'], EPOCH) if t.get('platform') else None
        self.found = t.get('found')
        self.clients = {(c['ip'], int(c.get('port') or 1883), c['client']) for c in t.get('clients') or []}
        for k in t.get('kept') or []:
            self._keep((k['ip'], int(k.get('port') or 1883)), k['topic'], json.dumps(k['payload'], separators=(',', ':')).replace('"@ts"', str(int(EPOCH - k['age_s']))), -k['age_s'])
        for d in self.devs.values():
            if d.id in self.pub and not (self.found or {}).get(d.id, {}).get('battery', 1) and d.typ.get('retain'):
                self._keep((d.net.get('ip'), int(d.net.get('port') or 1883)), d.net['topic'], d.message(-EMPTY_S), -EMPTY_S)
        self.site({})

    def _keep(self, at, topic, payload, t):
        self.retained.setdefault(at, {})[topic] = self.last.setdefault(at, {})[topic] = {'n': 0, 'at': at, 't': t, 'topic': topic, 'payload': payload}

    def site(self, done):
        """Put the devices into the state they were found in, changed by the work done on site: {device: {power, unit, …}}."""
        if self.found is None:
            return
        for d in self.devs.values():
            was, x = self.found.get(d.id) or {}, done.get(d.id) or {}
            now = {**was, **x}
            net = d.d.get('net') or {}
            d.power = bool(now.get('power', 1) and now.get('battery', 1))
            if d.serial:
                d.net.update(unit=now.get('unit', net.get('unit', 1)), baud=now.get('baud', net.get('baud', 9600)))
            hangs = was.get('module') == 0 and not x.get('module') and not x.get('power')       # switching it off and on again helps as well
            d.frozen = (d.frozen or {**d.model.v, **(was.get('was') or {})}) if hangs else None
            if x.get('battery') and not was.get('battery', 1) and d.model.v.get('bat', 100) < 50:
                d.model.v['bat'] = 100.0

    def step(self, dt):
        self.t += dt
        for d in self.devs.values():
            if d.power:
                d.model.step(dt)
                if d.id in self.pub and self.t >= self.pub[d.id]:
                    if self.t - self.pub[d.id] > 1:                       # it was off for a while
                        self.pub[d.id] = self.t
                    self.pub[d.id] += float(d.typ.get('every_s') or 2)
                    self.publish(d)

    def publish(self, d):
        self.mseq += 1
        at = (d.net.get('ip'), int(d.net.get('port') or 1883))
        m = {'n': self.mseq, 'at': at, 't': self.t, 'topic': d.net['topic'], 'payload': d.message(self.t)}
        self.mq.append(m)
        self.last.setdefault(at, {})[m['topic']] = m
        if d.typ.get('retain'):
            self.retained.setdefault(at, {})[m['topic']] = m

    def tcp(self, host, port):
        """Devices behind an IP address: (reachable, device listening on the port)."""
        at = [d for d in self.devs.values() if not d.serial and d.net.get('ip') == host and (d.power or d.proto == 'mqtt')]      # the address of an MQTT device is its broker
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
