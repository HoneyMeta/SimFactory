"""Record gold data from the gold program running in PLCSIM Advanced: python tests/gold/plcsim/record.py <ip> <out.json>
(download Sources/ + tags.csv to the instance first, CPU in RUN; see README.md).
Part 1 (vectors): write all inputs (MB100..MB130) in one write, wait until >= 3 more OB1 scans, read all outputs (MB200..MB341).
Part 2 (scenarios): drive the timer / counter / edge inputs (M130.0..3) on a time line, sample the outputs every ~20 ms.
Raw bytes are stored next to the decoded values, so the comparison never depends on this decoder."""
import asyncio, hashlib, json, math, os, struct, sys, time
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.abspath(os.path.join(HERE, '..', '..', '..')))
sys.path.insert(0, HERE)
from vfactory.plc.drivers import s7 as S
from layout import IN, OUT, IN_START, IN_LEN, OUT_START, OUT_LEN, addr
M = 0x83
NAN, INF = float('nan'), float('inf')
DEF = {'in_r1': 0.0, 'in_r2': 1.0, 'in_i1': 0, 'in_i2': 1, 'in_lo': 0, 'in_hi': 27648, 'in_d1': 0, 'in_d2': 1, 'in_w1': 0, 'in_w2': 0x0F0F,
       'in_n': 0, 'in_x1': False, 'in_x2': False, 'in_x3': False, 'in_x4': False}
FMT = {'Real': '>f', 'DInt': '>i', 'Time': '>i', 'Int': '>h', 'UInt': '>H', 'Word': '>H'}


def vectors():
    v = []
    for r in (0.5, 1.5, 2.5, 3.5, -0.5, -1.5, -2.5, 0.49999997, 2.4999998, 2.5000002, 3.7, -3.7, 0.0, 100.25, 32767.4, 32767.5, -32768.5,
              40000.0, -40000.0, 3e9, -3e9, 1e20, NAN, INF, -INF):
        v.append({'in_r1': r})
    for lo, hi, rs in ((0, 27648, (0.0, 0.25, 0.5, 1.0, 1.0000001, -0.1, 1.2, 0.123456)), (0, 100, (0.005, 0.015, 0.025, 0.035, 0.125, 0.995)),
                       (100, 0, (0.25,)), (-27648, 27648, (0.5, 0.75)), (10, 10, (0.5,))):
        for r in rs:
            v.append({'in_r1': r, 'in_lo': lo, 'in_hi': hi})
    for lo, hi, iv in ((0, 27648, (0, 13824, 27648, 30000, -100)), (10, 10, (10, 11)), (0, 100, (-5, 50, 150)), (100, 0, (50,))):
        for i in iv:
            v.append({'in_i1': i, 'in_lo': lo, 'in_hi': hi})
    for r2 in (50.0, 150.0, -1.0):
        v.append({'in_r2': r2, 'in_lo': 0, 'in_hi': 100})
    for a, b in ((100, 7), (-7, 3), (7, -3), (-7, -3), (32767, 1), (-32768, -1), (-32768, 1), (300, 200), (-300, 200), (5, 0), (0, 0),
                 (-32768, 0), (12345, -1), (11, 22)):
        v.append({'in_i1': a, 'in_i2': b})
    for x in (False, True):
        v.append({'in_i1': 11, 'in_i2': 22, 'in_x1': x})
    for a, b in ((2147483647, 1), (-2147483648, -1), (100, 7), (-100, 7), (100, 0), (70000, 3), (-70000, 3), (32768, 1), (-32769, 1), (65535, 1)):
        v.append({'in_d1': a, 'in_d2': b})
    for w in (0x1234, 0x8001, 0xFFFF):
        for n in (0, 1, 4, 15, 16, 17, 255, 300):
            v.append({'in_w1': w, 'in_n': n})
    for a, b in ((1.0, 0.0), (-1.0, 0.0), (0.0, 0.0), (1.0, 3.0), (-1.0, 1.0), (NAN, NAN), (NAN, 1.0), (2.0, 2.0), (1e38, 10.0)):
        v.append({'in_r1': a, 'in_r2': b})
    return v


def pack_inputs(vec):
    buf = bytearray(IN_LEN)
    full = {**DEF, **vec}
    for e in IN:
        name, t, byte = e[:3]
        o = byte - IN_START
        if t == 'Bool':
            if full[name]:
                buf[o] |= 1 << e[3]
        else:
            struct.pack_into(FMT[t], buf, o, full[name])
    return bytes(buf), full


def jf(x):
    if isinstance(x, float):
        if math.isnan(x):
            return 'NaN'
        if math.isinf(x):
            return 'Infinity' if x > 0 else '-Infinity'
    return x


def decode(raw, start, entries):
    out = {}
    for e in entries:
        name, t, byte = e[:3]
        o = byte - start
        if o < 0 or o >= len(raw):
            continue
        out[name] = bool(raw[o] >> e[3] & 1) if t == 'Bool' else jf(struct.unpack_from(FMT[t], raw, o)[0])
    return out


async def scans(c):
    return struct.unpack('>i', (await c.read_multi([(M, 0, 310, 4)]))[0])[0]


async def settle(c, n=3, timeout=2.0):
    s0 = await scans(c)
    t0 = time.perf_counter()
    while time.perf_counter() - t0 < timeout:
        await asyncio.sleep(0.01)
        if await scans(c) - s0 >= n:
            return
    raise RuntimeError('PLC is not scanning (STOP?)')


async def main(host, path):
    c = S.S7Client(host, 102, 0, 1, timeout=5)
    await c.connect()
    info = await c.cpu_info()
    if info.get('state') != 'RUN':
        raise SystemExit(f'CPU not in RUN: {info}')
    srcsha = {}
    paths = [os.path.join(dp, f) for dp, _, fn in os.walk(os.path.join(HERE, 'Sources')) for f in fn] + [os.path.join(HERE, 'tags.csv')]
    for p in sorted(paths):
        srcsha[os.path.relpath(p, HERE).replace('\\', '/')] = hashlib.sha1(open(p, 'rb').read()).hexdigest()[:16]
    gold = {'format': 'vf-plc-gold', 'version': 1, 'recorded': time.strftime('%Y-%m-%d %H:%M:%S'),
            'target': {'simulator': 'PLCSIM Advanced V21', 'order': info.get('order'), 'firmware': info.get('firmware'), 'pdu': c.pdu},
            'sources': srcsha, 'layout': {'in': [list(e) + [addr(e)] for e in IN], 'out': [list(e) + [addr(e)] for e in OUT]},
            'defaults': {k: jf(v) for k, v in DEF.items()}, 'vectors': [], 'scenarios': []}
    # ---------------- part 1: vectors
    for vec in vectors():
        raw_in, full = pack_inputs(vec)
        await c.write_multi([(M, 0, IN_START, None, raw_in)])
        await settle(c, 3)
        back, raw = await c.read_multi([(M, 0, IN_START, IN_LEN), (M, 0, OUT_START, OUT_LEN)])
        if back != raw_in:
            raise RuntimeError(f'inputs changed by the program? {back.hex()} != {raw_in.hex()}')
        gold['vectors'].append({'set': {k: jf(v) for k, v in vec.items()}, 'in_hex': raw_in.hex(), 'out_hex': raw.hex(),
                                'out': {k: v for k, v in decode(raw, OUT_START, OUT).items() if k != 'out_scans'}})
    print('vectors', len(gold['vectors']))
    # ---------------- part 2: scenarios on M130.0..3 (x1 = IN / CU / CD / CLK, x2 = R / LD, x3 = CTUD.CD, x4 = CTUD.LD)
    base_in, _ = pack_inputs({})
    await c.write_multi([(M, 0, IN_START, None, base_in)])
    seq = [e for e in OUT if e[2] >= 310]

    async def bits(x1=0, x2=0, x3=0, x4=0):
        await c.write_multi([(M, 0, 130, None, bytes([x1 | x2 << 1 | x3 << 2 | x4 << 3]))])

    async def run(name, steps, sample_ms=20):
        """steps: [(t_s, {x1..x4}) ...] then sampling until the last t."""
        sc = {'name': name, 'events': [], 'samples': []}
        t0 = time.perf_counter()
        end = steps[-1][0]
        i = 0
        cur = {'x1': 0, 'x2': 0, 'x3': 0, 'x4': 0}
        nxt = 0.0
        while True:
            t = time.perf_counter() - t0
            while i < len(steps) and steps[i][0] <= t:
                cur.update(steps[i][1])
                await bits(**cur)
                sc['events'].append({'t': round(time.perf_counter() - t0, 4), 'plan': steps[i][0], 'set': dict(cur)})
                i += 1
            if t >= nxt:
                raw = (await c.read_multi([(M, 0, 310, 32)]))[0]
                d = decode(raw, 310, seq)
                sc['samples'].append({'t': round(time.perf_counter() - t0, 4), 'scans': d.pop('out_scans'), 'hex': raw.hex(), 'out': d})
                nxt += sample_ms / 1000
            if i >= len(steps) and t >= end:
                break
            await asyncio.sleep(0.002)
        gold['scenarios'].append(sc)
        print(name, 'samples', len(sc['samples']))

    reset = [(0.0, {'x1': 0, 'x2': 1, 'x3': 0, 'x4': 1}), (0.3, {'x2': 0, 'x4': 0}), (1.2, {})]
    await run('reset', reset, 100)
    await run('on_1000_off_1000', [(0.0, {'x1': 1}), (1.0, {'x1': 0}), (2.0, {})])
    await run('pulse_200', [(0.0, {'x1': 1}), (0.2, {'x1': 0}), (1.0, {})])
    await run('tonr_accumulate', [(0.0, {'x2': 1}), (0.2, {'x2': 0}), (0.4, {'x1': 1}), (0.7, {'x1': 0}), (1.0, {'x1': 1}), (1.3, {'x1': 0}),
                                  (1.6, {'x2': 1}), (1.8, {'x2': 0}), (2.0, {})])
    await run('reset2', reset, 100)
    p = []
    for k in range(5):
        p += [(0.3 + 0.2 * k, {'x1': 1}), (0.4 + 0.2 * k, {'x1': 0})]
    await run('count_up_5', [(0.0, {'x2': 1, 'x4': 1}), (0.2, {'x2': 0, 'x4': 0})] + p + [(1.6, {})], 25)
    p = []
    for k in range(7):
        p += [(0.1 + 0.2 * k, {'x3': 1}), (0.2 + 0.2 * k, {'x3': 0})]
    await run('ctud_down_7', p + [(1.6, {'x4': 1}), (1.8, {'x4': 0}), (2.0, {'x2': 1}), (2.2, {'x2': 0}), (2.4, {})], 25)
    await run('cu_cd_same_scan', [(0.0, {'x1': 1, 'x3': 1}), (0.3, {'x1': 0, 'x3': 0}), (0.6, {})], 25)
    await bits()
    await c.write_multi([(M, 0, IN_START, None, base_in)])
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(gold, f, ensure_ascii=False, indent=1)
    print('saved', path, os.path.getsize(path), 'bytes')


asyncio.run(main(sys.argv[1], sys.argv[2]))
