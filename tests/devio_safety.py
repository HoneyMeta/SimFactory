"""安全闸和设备替身一起测（WP5）：sort-s7 替身（S7，直通程序 = 命令 AND 心跳 AND 未急停；tests/devrig.py）、
conveyor-modbus 替身（变频器通道，给定频率限幅 0–50 Hz）。

验证：只读连接 → PLC 写入只进影子、实训台写计数 0、没有心跳；可写连接没许可 → 影子；许可只含部分点；到期、撤销、重连各自失效并写安全值；
超限、超频被拒；急停 → 运动输出写安全值、再写被拒、非运动点照写、联锁不满足被拒；工厂暂停 → 安全值；一键停写；主程序停（心跳停）→
实训台在超时内自己断开输出；每次写入、拒绝、安全态都有审计行且字段齐全。临时端口、临时 VF_HOME，不连线上服务。

    python tests/devio_safety.py
"""
import asyncio
import glob
import json
import os
import sys
import tempfile
import time

os.environ['VF_HOME'] = tempfile.mkdtemp(prefix='vf_devio_safety_')
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.stdout.reconfigure(encoding='utf-8')

import i18n_pin  # noqa: E402,F401  (asserts Chinese texts: VF_LANG=zh-CN unless VF_TEST_LANG is set; see tests/i18n_pin.py)
from devrig import DevRig, until                           # noqa: E402
from vfactory import devio                                 # noqa: E402
from vfactory.devio import hub, safety                     # noqa: E402

R = []
WRITE_KEYS = {'t', 'pid', 'event', 'conn', 'tag', 'old', 'new', 'source', 'user', 'block', 'result'}


def ok(name, cond, info=''):
    R.append((name, bool(cond), info))
    print(('PASS ' if cond else 'FAIL ') + name + (f'  {info}' if info and not cond else ''), flush=True)


class FakePlant:
    clock, speed, paused = 'free', 1.0, False

    def log(self, *a, **k):
        pass

    def find(self, _id):
        return None


class RT:
    def __init__(self):
        self.pid, self.plant, self.mgr, self.devio, self.sandbox = 'safety', FakePlant(), None, None, False


class Blk:
    def __init__(self, bid):
        self.id, self.cfg = bid, {}


def face(state, channel='main'):
    return next(f for f in state['faces'] if f['channel'] == channel and not f['mirror'])


async def main():
    site = devio.set_site(hub.Site('safety', persist=False))
    await site.start()
    sort = DevRig('sort-s7')
    conv = DevRig('conveyor-modbus')
    rt = RT()
    pio = devio.attach(rt)
    allowed = []

    async def ticker():                                     # 实时泵：看门狗、急停边沿
        while True:
            await asyncio.sleep(0.02)
            pio.tick()
    tk = asyncio.create_task(ticker())

    def w(conn, name, value, source='plc'):
        v, why = pio.write(conn, name, value, source=source, block='DEV1')
        if v == 'allow':
            allowed.append((conn.id, name, value))
        return v, why

    async def btag(b, name):
        return (await b.astate())['tags'][name]['v']

    try:
        # ---------------------------------------------------------------- 只读连接
        await site.put({'id': 'ro1', 'template': 'sort-s7', 'access': 'ro', 'config': {'host': '127.0.0.1', 'port': sort.ports['main'], 'poll_ms': 20}})
        ro = site.get('ro1')
        c, why = pio.claim(Blk('DEV1'), 'ro1')
        ok('占用只读连接', c is ro, why)
        ok('只读连接上线', await until(lambda: ro.state == 'online', 8), ro.last_error)
        v, why = w(ro, 'C1_FWD', True)
        ok('只读：PLC 写入只进影子', v == 'shadow', (v, why))
        v, why = w(ro, 'C1_FWD', True, source='hmi')
        ok('只读：界面写入直接拒绝', v == 'deny', (v, why))
        try:
            pio.gate.grant(ro, minutes=5, by='t')
            ok('只读连接不能发写许可', False)
        except PermissionError:
            ok('只读连接不能发写许可', True)
        await asyncio.sleep(1.2)
        st = await sort.astate()
        ok('只读：实训台写计数 0', face(st)['writes'] == 0 and ro.stats['writes_ok'] == 0, (face(st), ro.stats))
        ok('只读：没有心跳（直通程序不放行）', not st['passthrough']['alive'], st['passthrough'])
        ok('影子写有记录', any(x['conn'] == 'ro1' and x['tag'] == 'C1_FWD' for x in pio.gate.shadow))
        pio.release('DEV1', 'ro1')
        await site.delete('ro1')

        # ---------------------------------------------------------------- 可写连接
        await site.put({'id': 'rw1', 'template': 'sort-s7', 'access': 'rw', 'config': {'host': '127.0.0.1', 'port': sort.ports['main'], 'poll_ms': 20}})
        cn = site.get('rw1')
        pio.claim(Blk('DEV1'), 'rw1')
        ok('可写连接上线', await until(lambda: cn.state == 'online', 8), cn.last_error)
        ok('有心跳 → 直通程序放行', await until(lambda: sort.state()['passthrough']['alive'], 3))
        v, why = w(cn, 'C1_FWD', True)
        ok('没有写许可 → 影子', v == 'shadow' and '许可' in why, (v, why))
        await asyncio.sleep(0.5)
        ok('没有写许可 → 实训台不动', not await btag(sort, 'C1_FWD'))

        pio.gate.grant(cn, points=['C1_FWD', 'LAMP_RUN'], minutes=5, by='teacher')
        v, why = w(cn, 'C1_FWD', True)
        ok('有写许可 → 写下去', v == 'allow', (v, why))
        ok('实训台命令 C1_FWD = 1', await until(lambda: sort.state()['tags']['C1_FWD']['v'], 2))
        ok('实训台的物理模型跟着动（直通）', await until(lambda: sort.state()['model']['outputs'].get('C1_FWD'), 2))
        v, why = w(cn, 'P1_EXTEND', True)
        ok('许可不含的点 → 影子', v == 'shadow' and 'P1_EXTEND' in why, (v, why))

        # 超频：P1_EXTEND 每秒最多 10 次
        pio.gate.grant(cn, minutes=5, by='teacher')
        res = [w(cn, 'P1_EXTEND', bool(i % 2 == 0))[0] for i in range(15)]
        ok('超频被拒（每秒最多 10 次）', res.count('allow') == 10 and res.count('deny') == 5, res)
        ok('超频的拒绝写进审计', any(a.get('event') == 'deny' and '频繁' in a.get('reason', '') for a in pio.gate.audit))
        await asyncio.sleep(1.1)
        w(cn, 'P1_EXTEND', False)

        # 到期
        w(cn, 'C1_FWD', True)
        await until(lambda: sort.state()['tags']['C1_FWD']['v'], 2)
        pio.gate.permits['rw1'].until = time.time() - 1
        v, why = w(cn, 'C1_FWD', True)
        ok('许可到期 → 不再写', v == 'shadow' and '到期' in why, (v, why))
        ok('许可到期 → 写安全值（C1_FWD = 0）', await until(lambda: not sort.state()['tags']['C1_FWD']['v'], 2))

        # 撤销
        pio.gate.grant(cn, minutes=5, by='teacher')
        w(cn, 'C1_FWD', True)
        ok('重新授权后能写', await until(lambda: sort.state()['tags']['C1_FWD']['v'], 2))
        pio.gate.revoke('rw1', by='teacher', reason='下课')
        ok('撤销 → 写安全值', await until(lambda: not sort.state()['tags']['C1_FWD']['v'], 2))
        v, why = w(cn, 'C1_FWD', True)
        ok('撤销后 → 影子', v == 'shadow', (v, why))

        # 重连
        pio.gate.grant(cn, minutes=5, by='teacher')
        ep = cn.epoch
        await sort.apost('/fault', {'kind': 'disconnect'})
        ok('实训台断开 → 重连（epoch +1）', await until(lambda: cn.epoch > ep and cn.state == 'online', 10), (ep, cn.epoch, cn.state))
        v, why = w(cn, 'C1_FWD', True)
        ok('重连后旧许可失效', v == 'shadow' and '重连' in why, (v, why))

        # 超限（变频器给定频率 0–50 Hz）
        await site.put({'id': 'vfd1', 'template': 'conveyor-modbus', 'channel': 'vfd', 'access': 'rw',
                        'config': {'host': '127.0.0.1', 'port': conv.ports['vfd'], 'poll_ms': 50}})
        vf = site.get('vfd1')
        pio.claim(Blk('DEV2'), 'vfd1')
        ok('变频器通道上线', await until(lambda: vf.state == 'online', 8), vf.last_error)
        pio.gate.grant(vf, minutes=5, by='teacher')
        v1, why1 = w(vf, 'VFD_FREQ_SP', 60)
        v2, why2 = w(vf, 'VFD_FREQ_SP', -1)
        ok('超上限被拒', v1 == 'deny' and '范围' in why1, (v1, why1))
        ok('超下限被拒', v2 == 'deny', (v2, why2))
        v, why = w(vf, 'VFD_FREQ_SP', 35)
        ok('范围内照写', v == 'allow', (v, why))
        ok('实训台给定频率 = 35 Hz', await until(lambda: abs(conv.state()['tags']['VFD_FREQ_SP']['v'] - 35) < 0.05, 2),
           conv.state()['tags']['VFD_FREQ_SP'])

        # 急停
        pio.gate.grant(cn, minutes=5, by='teacher')
        w(cn, 'C1_FWD', True)
        ok('急停前输送线在转', await until(lambda: sort.state()['tags']['C1_FWD']['v'], 2))
        await sort.apost('/estop', {'on': True})
        ok('急停 → 运动输出写安全值', await until(lambda: not sort.state()['tags']['C1_FWD']['v'], 2))
        ok('急停事件进审计', any(a.get('event') == 'estop' and a.get('conn') == 'rw1' for a in pio.gate.audit))
        v, why = w(cn, 'C1_FWD', True)
        ok('急停中 → 运动输出拒绝', v == 'deny' and '急停' in why, (v, why))
        v, why = w(cn, 'LAMP_RUN', True)
        ok('急停中 → 指示灯照写', v == 'allow', (v, why))
        await sort.apost('/estop', {'on': False})
        await until(lambda: cn.read('ESTOP').v is True, 2)
        v, why = w(cn, 'C1_FWD', True)
        ok('急停复位后能写', v == 'allow', (v, why))
        await until(lambda: sort.state()['tags']['C1_FWD']['v'], 2)
        # 联锁：P1_EXTEND 要 ESTOP（常闭，真 = 正常）
        await sort.apost('/estop', {'on': True})
        await until(lambda: cn.read('ESTOP').v is False, 2)
        v, why = w(cn, 'P1_EXTEND', True)
        ok('联锁 / 急停不满足 → 推料拒绝', v == 'deny', (v, why))
        v, why = w(cn, 'P1_EXTEND', False)
        ok('置 0 永远允许（急停、联锁都不挡关断）', v == 'allow', (v, why))
        await sort.apost('/estop', {'on': False})
        await until(lambda: cn.read('ESTOP').v is True, 2)

        # 工厂暂停 → 安全值
        w(cn, 'C1_FWD', True)
        await until(lambda: sort.state()['tags']['C1_FWD']['v'], 2)
        rt.plant.paused = True
        ok('工厂暂停 → 写安全值', await until(lambda: not sort.state()['tags']['C1_FWD']['v'], 2))
        rt.plant.paused = False
        await asyncio.sleep(0.1)

        # 一键停写
        pio.gate.stop_all(by='student', reason='一键停写')
        v, why = w(cn, 'C1_FWD', True)
        ok('一键停写后 → 影子', v == 'shadow' and '停写' in why, (v, why))
        pio.gate.grant(cn, minutes=5, by='teacher')
        v, why = w(cn, 'C1_FWD', True)
        ok('重新授权后恢复', v == 'allow', (v, why))
        ok('实训台输出恢复', await until(lambda: sort.state()['model']['outputs'].get('C1_FWD'), 2))

        # 主程序停（心跳停）→ 实训台自己断输出
        trips = sort.state()['passthrough']['trips']
        t0 = time.time()
        await cn.stop()
        ok('心跳停 → 实训台在超时内断开输出', await until(lambda: not sort.state()['model']['outputs'].get('C1_FWD'), 3), sort.state()['passthrough'])
        dt = time.time() - t0
        ok('断开发生在 timeout_ms（1 s）附近', 0.5 <= dt <= 2.0, round(dt, 2))
        ok('直通程序记了一次跳闸', sort.state()['passthrough']['trips'] > trips)
        ok('实训台上的命令还在（是直通程序断的，不是我们写的）', sort.state()['tags']['C1_FWD']['v'])
        await cn.start()
        await until(lambda: cn.state == 'online', 8)

        # 审计
        tk.cancel()
        recs = []
        for f in glob.glob(os.path.join(safety.audit_dir(), 'audit-*.jsonl')):
            with open(f, encoding='utf-8') as fh:
                recs += [json.loads(x) for x in fh if x.strip()]
        writes = [r for r in recs if r.get('event') == 'write']
        ok('每次放行的写入都有审计行', len(writes) == len(allowed), (len(writes), len(allowed)))
        ok('审计行字段齐全', all(WRITE_KEYS <= set(r) for r in writes), [sorted(WRITE_KEYS - set(r)) for r in writes if not WRITE_KEYS <= set(r)][:3])
        ok('审计里有许可、撤销、拒绝、急停、一键停写、安全态', {'permit', 'revoke', 'deny', 'estop', 'stop_all', 'safe'} <= {r.get('event') for r in recs},
           sorted({r.get('event') for r in recs}))
        ok('安全态的审计带原因和写下的值', any(r.get('event') == 'safe' and r.get('items', {}).get('C1_FWD') is False and r.get('reason') for r in recs))
    finally:
        tk.cancel()
        devio.detach(rt)
        await site.stop()
        sort.stop()
        conv.stop()


if __name__ == '__main__':
    t0 = time.time()
    asyncio.run(main())
    n = sum(1 for _, c, _ in R if c)
    print(f'\n{n}/{len(R)} passed  ({time.time() - t0:.0f} s)')
    sys.exit(0 if n == len(R) else 1)
