"""模式 E：软 PLC 的 S7 服务端（vfactory/plc/s7server.py）。临时端口、临时 VF_HOME，不连线上服务。

layout   变量 → DB1 / I / Q / M 的排法（BOOL 紧排、字和双字对齐到偶数、功能块 / 数组 / STRING / LREAL 不排）；layout.csv 与之一致
live     工厂在跑（sim_loop + 实时泵）：python-snap7 和我们自己的 S7 客户端读 %Q 与在线值一致；写 %M 启动位 → 电机输出置位；
         读 DB1 与 layout 一致；写 DB1（含负数）进 PLC；常量写不进；写 I 区被下一次读输入覆盖；有客户端时登记实时锁、PLC 按墙钟扫描；
         断开后解锁；改端口重开、清空参数关掉；工厂能 deepcopy / pickle；接口 /plc/s7server 与 layout.csv
    python tests/plc_s7server.py [--only layout,live]
"""
import asyncio
import copy
import logging
import os
import pickle
import socket
import struct
import sys
import tempfile
import time

os.environ['VF_HOME'] = tempfile.mkdtemp(prefix='vf_plc_s7srv_')
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.stdout.reconfigure(encoding='utf-8')
logging.getLogger('asyncua').setLevel(logging.CRITICAL)

import i18n_pin  # noqa: E402,F401  (asserts Chinese texts: VF_LANG=zh-CN unless VF_TEST_LANG is set; see tests/i18n_pin.py)
from devrig import until                                    # noqa: E402
from vfactory import devio, server                         # noqa: E402
from vfactory.control.api import pump_rts                  # noqa: E402
from vfactory.core import Plant                            # noqa: E402
from vfactory.plc import s7server                          # noqa: E402
from vfactory.plc.drivers.s7 import S7Client               # noqa: E402
from vfactory.plc.program import compile_program           # noqa: E402

R = []
ONLY = next((a.split('=', 1)[1] if '=' in a else sys.argv[sys.argv.index(a) + 1] for a in sys.argv if a.startswith('--only')), '')
ONLY = set(x for x in ONLY.split(',') if x)


def ok(name, cond, info=''):
    R.append((name, bool(cond), info))
    print(('PASS ' if cond else 'FAIL ') + name + (f'  {info}' if info and not cond else ''), flush=True)


def free_port():
    s = socket.socket()
    s.bind(('127.0.0.1', 0))
    p = s.getsockname()[1]
    s.close()
    return p


def port_open(port):
    s = socket.socket()
    s.settimeout(0.5)
    try:
        s.connect(('127.0.0.1', port))
        return True
    except OSError:
        return False
    finally:
        s.close()


VARS = [{'name': 'Start', 'type': 'BOOL', 'addr': '%MX10.0'}, {'name': 'Speed', 'type': 'INT', 'init': 5},
        {'name': 'Scans', 'type': 'DINT'}, {'name': 'Level', 'type': 'REAL', 'init': 1.5}, {'name': 'Delay', 'type': 'TIME', 'init': 'T#2s'},
        {'name': 'F1', 'type': 'BOOL'}, {'name': 'F2', 'type': 'BOOL'}, {'name': 'Out1', 'type': 'INT', 'addr': '%MW20'},
        {'name': 'Lim', 'type': 'INT', 'init': 7, 'constant': True}, {'name': 'T1', 'type': 'TON'},
        {'name': 'Arr', 'type': 'ARRAY[0..3] OF INT'}, {'name': 'Name', 'type': 'STRING'}, {'name': 'Big', 'type': 'LREAL'}]
SRC = 'Scans := Scans + 1;\nOut1 := Speed * 2;\nF2 := Lim > 3;\n'


# ============================================================ 1. 排法
def case_layout():
    c = compile_program({'lang': 'ST', 'vars': VARS, 'source': SRC}, [])
    ok('排法：程序编译通过', c.ok, c.errors)
    rows = {e.name: e for e in s7server.layout(c)}
    want = {'Start': ('DB1.DBX0.0', 'M10.0'), 'Speed': ('DB1.DBW2', ''), 'Scans': ('DB1.DBD4', ''), 'Level': ('DB1.DBD8', ''),
            'Delay': ('DB1.DBD12', ''), 'F1': ('DB1.DBX16.0', ''), 'F2': ('DB1.DBX16.1', ''), 'Out1': ('DB1.DBW18', 'MW20'),
            'Lim': ('DB1.DBW20', '')}
    got = {k: (rows[k].db, rows[k].s7) for k in want if k in rows}
    ok('排法：BOOL 按位紧排、INT / DINT / REAL / TIME 对齐到偶数、带 %M 地址的也排进 M 区', got == want, got)
    ok('排法：功能块实例、数组、STRING、LREAL 不排', not ({'T1', 'Arr', 'Name', 'Big'} & set(rows)), sorted(rows))
    ok('排法：常量只读', rows['Lim'].ro and not rows['Speed'].ro)
    ok('地址换算 %IX0.0 → I0.0、%QW2 → QW2、%MD10 → MD10、%IL0 不支持',
       (s7server.iec_to_s7('%IX0.0'), s7server.iec_to_s7('%QW2'), s7server.iec_to_s7('%MD10'), s7server.iec_to_s7('%IL0')) == ('I0.0', 'QW2', 'MD10', ''))
    text = s7server.layout_csv(c)
    lines = text.lstrip('﻿').strip().splitlines()
    ok('layout.csv：UTF-8 BOM、表头、每个变量一行', text.startswith('﻿') and lines[0] == '名称,类型,DB 地址,I/Q/M 地址,IEC 地址,说明'
       and len(lines) == 1 + len(rows), lines[:3])
    csv_map = {ln.split(',')[0]: (ln.split(',')[2], ln.split(',')[3]) for ln in lines[1:]}
    ok('layout.csv 与排法一致', all(csv_map.get(k) == v for k, v in want.items()), csv_map)
    io = [{'name': 'Btn', 'type': 'BOOL', 'dir': 'in', 'addr': '%IX0.3'}, {'name': 'Lamp', 'type': 'BOOL', 'dir': 'out', 'addr': '%QX1.2'},
          {'name': 'Cnt', 'type': 'INT', 'dir': 'in', 'addr': '%IW64'}]
    c2 = compile_program({'lang': 'ST', 'source': 'Lamp := Btn;\n%QX2.0 := %IX0.1;\n'}, io)
    r2 = {e.name: e for e in s7server.layout(c2)}
    ok('排法：I/O 表变量按地址进 I / Q 区，程序里直接用的地址也排（只进 I / Q / M）',
       (r2['Btn'].s7, r2['Lamp'].s7, r2['Cnt'].s7) == ('I0.3', 'Q1.2', 'IW64') and r2.get('%QX2.0') is not None and r2['%QX2.0'].s7 == 'Q2.0'
       and r2['%QX2.0'].db == '' and r2.get('%IX0.1') is not None and r2['%IX0.1'].s7 == 'I0.1', {k: (e.db, e.s7) for k, e in r2.items()})
    ok('配置：空 / port 0 / enabled false = 不开；slot 默认 1', s7server.config_of(_St({})) is None and s7server.config_of(_St({'s7_server': {'port': 0}})) is None
       and s7server.config_of(_St({'s7_server': {'port': 1102, 'enabled': False}})) is None
       and s7server.config_of(_St({'s7_server': {'port': 1102}})) == (1102, 0, 1, '0.0.0.0'))


class _St:
    def __init__(self, params):
        self.cfg = params


# ============================================================ 2. 工厂在跑
class RT:
    def __init__(self, pid, plant):
        self.pid, self.plant, self.mgr, self.devio, self.sandbox = pid, plant, None, None, False


class Live:
    def __init__(self, pid, plant):
        self.rt = RT(pid, plant)
        self.pio = devio.attach(self.rt)
        self.tasks = []

    async def start(self):
        async def pump():
            last = time.perf_counter()
            while True:
                await asyncio.sleep(0.02)
                now = time.perf_counter()
                el, last = min(0.25, now - last), now
                pump_rts([self.rt], el)
        self.tasks = [asyncio.create_task(server.PlantRuntime.sim_loop(self.rt)), asyncio.create_task(pump())]

    async def stop(self):
        for t in self.tasks:
            t.cancel()
        devio.detach(self.rt)


class Mgr:
    def __init__(self, rt):
        self.rts = {rt.pid: rt}
        self.desktop = None

    def get(self, pid):
        return self.rts[pid]

    async def launch(self, pid):
        return self.rts.get(pid)


def model(blocks, links):
    return {'version': 2, 'plant': {'name': 'S7 服务端', 'seed': 1, 'start': '2026-11-02T08:00:00', 'dt': 1.0, 'speed': 1, 'warmup_h': 0, 'floor': [40, 12]},
            'areas': [], 'groups': [], 'notes': [], 'blocks': blocks, 'links': links}


def B(i, t, x, **params):
    return {'id': i, 'type': t, 'name': i, 'pos': [x, 5], 'size': [2, 2], 'params': params}


SIG = [{'point': 'Running', 'ch': 'I0.0', 'dir': 'in'}, {'point': 'Count', 'ch': 'IW64', 'dir': 'in'}, {'point': 'Enable', 'ch': 'Q0.0', 'dir': 'out'}]
PROG = {'lang': 'ST', 'vars': VARS, 'source': SRC + 'M1_Enable := Start;\n'}


def snap7_job(port, fn):
    import snap7
    c = snap7.client.Client()
    c.connect('127.0.0.1', 0, 1, port)
    try:
        return fn(c)
    finally:
        c.disconnect()


async def case_live():
    port = free_port()
    m = model([B('SRC', 'source', 2, interval='10'), B('M1', 'processor', 10, time='20', mtbf_h=0), B('OUT', 'sink', 20),
               B('PLC1', 'plc', 10, scan_ms=20, program=PROG, s7_server={'port': port, 'rack': 0, 'slot': 1, 'host': '127.0.0.1'})],
              [{'id': 'L1', 'kind': 'material', 'from': 'SRC', 'from_port': 'out', 'to': 'M1', 'to_port': 'in'},
               {'id': 'L2', 'kind': 'material', 'from': 'M1', 'from_port': 'out', 'to': 'OUT', 'to_port': 'in'},
               {'id': 'S1', 'kind': 'signal', 'from': 'M1', 'to': 'PLC1', 'signals': SIG}])
    p = Plant(m)
    plc = p.find('PLC1')
    rtm = plc.plc
    ok('PLC 块运行', rtm is not None and rtm.state == 'RUN', getattr(rtm, 'state', None))
    lv = Live('s7p', p)
    await lv.start()
    pio = lv.pio
    cl = None
    try:
        up = await until(lambda: pio.s7.get('PLC1') is not None and pio.s7['PLC1'].started and port_open(port), 5)
        srv = pio.s7.get('PLC1')
        ok('工厂运行后 S7 服务端开在参数给的端口上', up, srv.view() if srv else None)
        ok('没有客户端时不上实时锁', not pio.locked, pio.lock_view())
        cl = S7Client('127.0.0.1', port, 0, 1)
        await cl.connect()
        ok('有客户端连入 → 登记实时锁', await until(lambda: ('s7srv', 'PLC1') in pio.locks, 2), pio.lock_view())
        # %Q 与在线值一致
        q = (await cl.read_multi([(0x82, 0, 0, 1)]))[0][0] & 1
        ok('读 Q0.0 = 在线值 M1_Enable（FALSE）', q == 0 and rtm.value('M1_Enable') is False, (q, rtm.value('M1_Enable')))
        # 写 %M 启动位 → 电机输出
        await cl.write_multi([(0x83, 0, 10, 0, b'\x01')])
        ok('写 M10.0 → PLC 变量 Start = TRUE', await until(lambda: rtm.value('Start') is True, 2), rtm.value('Start'))
        ok('→ 程序把 M1_Enable 置位（电机输出）', await until(lambda: rtm.outputs.get('M1_Enable') is True, 2), rtm.outputs)
        ok('→ 读回 Q0.0 = 1', await until(lambda: True, 0.15) and (await cl.read_multi([(0x82, 0, 0, 1)]))[0][0] & 1 == 1)
        out = await asyncio.to_thread(snap7_job, port, lambda c: bytes(c.read_area(__import__('snap7').type.Area.PA, 0, 0, 1)))
        ok('python-snap7 读 QB0 也看到 Q0.0 = 1', out[0] & 1 == 1, out)
        # 按墙钟扫描：两次相隔 0.3 s 的读，扫描计数在一个整厂步内也在涨
        lay = {e.name: e for e in srv.entries}
        a, db, byte, _bit, _sz = s7server.parse_addr(lay['Scans'].db)
        n1 = struct.unpack('>i', (await cl.read_multi([(a, db, byte, 4)]))[0])[0]
        await asyncio.sleep(0.3)
        n2 = struct.unpack('>i', (await cl.read_multi([(a, db, byte, 4)]))[0])[0]
        ok('有客户端时 PLC 按墙钟扫描（0.3 s 内扫描计数涨了 ≥ 8 次，不是整厂步一次的突发）', 8 <= n2 - n1 <= 40, (n1, n2))
        # DB1 与 layout 一致
        want = {'Speed': ('INT', 5), 'Level': ('REAL', 1.5), 'Delay': ('DINT', 2000), 'Lim': ('INT', 7), 'Out1': ('INT', 10)}
        got = {}
        for k, (dt, _v) in want.items():
            a, db, byte, _bit, sz = s7server.parse_addr(lay[k].db)
            b = (await cl.read_multi([(a, db, byte, 2 if sz == 'W' else 4)]))[0]
            got[k] = struct.unpack('>h', b)[0] if dt == 'INT' else struct.unpack('>f', b)[0] if dt == 'REAL' else struct.unpack('>i', b)[0]
        ok('读 DB1：各变量在 layout 给的地址上、值等于在线值', got == {k: v for k, (_t, v) in want.items()}, got)
        a, db, byte, bit, _sz = s7server.parse_addr(lay['Start'].db)
        sb = (await cl.read_multi([(a, db, byte, 1)]))[0][0]
        ok('读 DB1：Start 的位 = 1（M10.0 和 DB1 是同一个变量的两个地址）', (sb >> bit) & 1 == 1, (lay['Start'].db, sb))
        # 写 DB1（python-snap7 的 db_write），含负数
        sp = s7server.parse_addr(lay['Speed'].db)[2]
        await asyncio.to_thread(snap7_job, port, lambda c: c.db_write(1, sp, bytearray(struct.pack('>h', 42))))
        ok('python-snap7 写 DB1 的 Speed = 42 → PLC 里 Speed = 42、程序算出 Out1 = 84',
           await until(lambda: rtm.value('Speed') == 42 and rtm.value('Out1') == 84, 2), (rtm.value('Speed'), rtm.value('Out1')))
        await asyncio.to_thread(snap7_job, port, lambda c: c.db_write(1, sp, bytearray(struct.pack('>h', -3))))
        ok('写负数 -3 → Speed = -3、Out1 = -6', await until(lambda: rtm.value('Speed') == -3 and rtm.value('Out1') == -6, 2), rtm.value('Speed'))
        await asyncio.sleep(0.1)
        mw = await asyncio.to_thread(snap7_job, port, lambda c: bytes(c.read_area(__import__('snap7').type.Area.MK, 0, 20, 2)))
        ok('python-snap7 读 MW20（Out1 的 %MW20）= -6', struct.unpack('>h', mw)[0] == -6, mw)
        # 写 REAL
        lv_b = s7server.parse_addr(lay['Level'].db)[2]
        await cl.write_multi([(0x84, 1, lv_b, None, struct.pack('>f', 3.25))])
        ok('写 DB1 的 REAL Level = 3.25 → PLC 里 3.25', await until(lambda: abs((rtm.value('Level') or 0) - 3.25) < 1e-6, 2), rtm.value('Level'))
        # 常量写不进
        lim_b = s7server.parse_addr(lay['Lim'].db)[2]
        await cl.write_multi([(0x84, 1, lim_b, None, struct.pack('>h', 1))])
        await asyncio.sleep(0.3)
        back = struct.unpack('>h', (await cl.read_multi([(0x84, 1, lim_b, 2)]))[0])[0]
        ok('写常量 Lim → PLC 里不变（7），S7 映像下一次扫描后回到 7', rtm.value('Lim') == 7 and back == 7, (rtm.value('Lim'), back))
        # 写 I 区被下一次读输入覆盖
        await cl.write_multi([(0x81, 0, 0, 0, b'\x01')])
        await asyncio.sleep(0.3)
        ib = (await cl.read_multi([(0x81, 0, 0, 1)]))[0][0] & 1
        ok('写 I0.0 → 被下一次读输入覆盖（= 设备的 Running）', ib == int(bool(rtm.value('M1_Running'))), (ib, rtm.value('M1_Running')))
        # 程序重新下载（变量增加）→ 重新排
        prog2 = dict(PROG, vars=VARS + [{'name': 'Extra', 'type': 'INT', 'init': 9}])
        rtm.load(prog2, cold=False)
        rtm.run()
        ok('重新下载程序 → 服务端按新程序重新排（新变量 Extra 可读）',
           await until(lambda: any(e.name == 'Extra' for e in srv.entries), 2), [e.name for e in srv.entries][-3:])
        ex = next(e for e in srv.entries if e.name == 'Extra')
        xb = s7server.parse_addr(ex.db)[2]
        await asyncio.sleep(0.1)
        xv = struct.unpack('>h', (await cl.read_multi([(0x84, 1, xb, 2)]))[0])[0]
        ok('→ 读到 Extra = 9', xv == 9, (ex.db, xv))
        # 工厂副本
        try:
            pickle.dumps(p)
            copy.deepcopy(p)
            ok('S7 服务端在跑时工厂能 pickle / deepcopy（服务端不挂在设备上）', True)
        except Exception as e:                             # noqa: BLE001
            ok('S7 服务端在跑时工厂能 pickle / deepcopy（服务端不挂在设备上）', False, repr(e))
        # 接口
        from fastapi import FastAPI
        from vfactory.plc import api as plc_api
        app = FastAPI()
        plc_api.register(app, Mgr(lv.rt))
        ep = {r.path: r.endpoint for r in app.routes if hasattr(r, 'endpoint')}
        info = await ep['/api/p/{pid}/cells/{bid}/plc/s7server'](pid='s7p', bid='PLC1')
        ok('接口 /plc/s7server：配置、运行状态（有 1 个客户端）、排法', info['config'] == {'port': port, 'rack': 0, 'slot': 1, 'host': '127.0.0.1'}
           and info['status']['clients'] == 1 and info['status']['started'] and len(info['layout']) == len(srv.entries), info.get('status'))
        resp = await ep['/api/p/{pid}/cells/{bid}/plc/s7server/layout.csv'](pid='s7p', bid='PLC1')
        body = resp.body.decode('utf-8')
        ok('接口 layout.csv：附件、和服务端的排法一致', 'attachment' in resp.headers.get('content-disposition', '') and body.startswith('﻿')
           and all(f'{e.name},{e.type},{e.db},{e.s7}' in body for e in srv.entries), body[:200])
        # 断开 → 解锁
        await cl.close()
        cl = None
        ok('客户端断开 → 实时锁解除', await until(lambda: ('s7srv', 'PLC1') not in pio.locks, 2), pio.lock_view())
        # 改端口 → 重开；清空 → 关
        port2 = free_port()
        plc.cfg['s7_server'] = {'port': port2, 'host': '127.0.0.1'}
        ok('改端口 → 旧端口关、新端口开', await until(lambda: port_open(port2) and not port_open(port), 3), (port_open(port), port_open(port2)))
        plc.cfg['s7_server'] = None
        ok('清空参数 → 服务端关掉', await until(lambda: not pio.s7 and not port_open(port2), 3), list(pio.s7))
        plc.cfg['s7_server'] = {'port': port, 'host': '127.0.0.1'}
        ok('再开', await until(lambda: port_open(port), 3))
    finally:
        if cl is not None:
            await cl.close()
        await lv.stop()
    ok('工厂停止（PlantIO 关闭）→ 服务端关掉', await until(lambda: not port_open(port), 3))


def _quiet_proactor(loop, ctx):
    # 探测端口（port_open）恰好撞上服务端在关：Proactor 的 accept 回调断言失败，只是日志噪音
    if isinstance(ctx.get('exception'), AssertionError) and '_start_serving' in str(ctx.get('message', '')) + repr(ctx.get('handle', '')):
        return
    loop.default_exception_handler(ctx)


async def main():
    asyncio.get_running_loop().set_exception_handler(_quiet_proactor)
    if not ONLY or 'layout' in ONLY:
        case_layout()
    if not ONLY or 'live' in ONLY:
        await case_live()
    bad = [r for r in R if not r[1]]
    print(f'\n{len(R) - len(bad)}/{len(R)} passed')
    sys.exit(1 if bad else 0)


if __name__ == '__main__':
    if sys.platform == 'win32':
        asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())
    asyncio.run(main())
