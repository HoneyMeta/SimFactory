"""南向故障注入和报文记录（6.0 WP11）。临时端口、临时 VF_HOME，不连线上服务。

fault   模式 C（软 PLC 经 device 块控制虚拟实训台 sort-s7）：comm 规则协议 devio 的 stuck / bad / freeze / drift / drop / disconnect，
        PLC 输入映像按规则变化；连接本身读到的仍是实训台的真值；整个过程没有写许可，实训台除了心跳一个点也没被写；
        模拟断线 → 设备块离开实体模式、实时锁放开、连接本身仍在线；有写许可时模拟断线 → 实训台写成安全值；规则到时自动恢复
trace   报文记录默认关、打开 10 分钟后自动关、关了不再记；S7 / Modbus TCP / Modbus RTU / SLMP / FINS(TCP、UDP) 各连一个面孔，
        记到的报文有十六进制和协议讲解；导出 pcap 自己逐帧校验（IP 校验和、TCP / UDP、端口、负载 = 报文）；
        装了 tshark（PATH 或环境变量 VF_TSHARK）时再让 tshark 解析，要求没有 malformed、按协议认出 s7comm / mbtcp / omron
    python tests/devio_fault_trace.py [--only fault,trace]
"""
import asyncio
import logging
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import time

os.environ['VF_HOME'] = tempfile.mkdtemp(prefix='vf_devio_fault_')
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.stdout.reconfigure(encoding='utf-8')
logging.getLogger('asyncua').setLevel(logging.CRITICAL)
logging.getLogger('pymodbus').setLevel(logging.CRITICAL)

import i18n_pin  # noqa: E402,F401  (asserts Chinese texts: VF_LANG=zh-CN unless VF_TEST_LANG is set; see tests/i18n_pin.py)
from devrig import DevRig, until                           # noqa: E402
from vfactory import comm, devio, server                   # noqa: E402
from vfactory.control import scenes                        # noqa: E402
from vfactory.control.api import pump_rts                  # noqa: E402
from vfactory.core import Plant                            # noqa: E402
from vfactory.devio import hub, trace                      # noqa: E402

R = []
ONLY = next((a.split('=', 1)[1] if '=' in a else sys.argv[sys.argv.index(a) + 1] for a in sys.argv if a.startswith('--only')), '')
ONLY = set(x for x in ONLY.split(',') if x)
PCAP_DIR = os.path.join(os.environ['VF_HOME'], 'pcap')


def ok(name, cond, info=''):
    R.append((name, bool(cond), info))
    print(('PASS ' if cond else 'FAIL ') + name + (f'  {info}' if info and not cond else ''), flush=True)


class RT:
    def __init__(self, plant):
        self.pid, self.plant, self.mgr, self.devio, self.sandbox = 'ft', plant, None, None, False


def device_plant():
    s = scenes.get_scene('s04_sort_color')
    m = scenes.scene_plant(s, with_reference=True)
    for b in m['blocks']:
        if b['id'] == 'CELL1':
            b['type'] = 'device'
            b['name'] = 'Sort bench'
            b['params'] = {'template': 'sort-s7', 'conn': 'bench1'}
    m['blocks'] = [b for b in m['blocks'] if b['id'] in ('CELL1', 'PLC1')]
    m['links'] = [l for l in m['links'] if l['kind'] == 'signal']
    return Plant(m)


# ============================================================ 1. 故障注入
async def case_fault():
    site = devio.set_site(hub.Site('ft', persist=False))
    await site.start()
    bench = DevRig('sort-s7')
    tasks = []
    try:
        await site.put({'id': 'bench1', 'template': 'sort-s7', 'channel': 'main', 'access': 'rw',
                        'config': {'host': '127.0.0.1', 'port': bench.ports['main'], 'poll_ms': 20}})
        conn = site.get('bench1')
        p = device_plant()
        rt = RT(p)
        pio = devio.attach(rt)
        d, plc = p.find('CELL1'), p.find('PLC1')

        async def pump():
            last = time.perf_counter()
            while True:
                await asyncio.sleep(0.02)
                now = time.perf_counter()
                el, last = min(0.25, now - last), now
                pump_rts([rt], el)
        tasks = [asyncio.create_task(server.PlantRuntime.sim_loop(rt)), asyncio.create_task(pump())]
        ok('连接上线、设备块切到实体', await until(lambda: conn.state == 'online' and d.mode == 'real', 8), (conn.state, d.mode))
        V = plc.plc.value

        async def sensor(name, v):
            r = await bench.apost('/sensor', {'name': name, 'value': v})
            assert r.get('ok'), r

        async def bench_v(name):
            return (await bench.astate())['tags'][name]['v']

        ok('上线时先给命令点写一次安全值', await until(lambda: all(n in conn.written for n in ('C1_FWD', 'P1_EXTEND', 'LAMP_RUN')), 3),
           sorted(conn.written))
        await asyncio.sleep(0.1)
        t0 = time.time()
        writes0 = {n: w[1] for n, w in conn.written.items()}

        # ---- stuck
        await sensor('S1', True)
        ok('起点：实训台 S1 = 1 → PLC 输入 S1 = TRUE', await until(lambda: V('S1') is True, 2), V('S1'))
        comm.set_fault(rt, 'devio', 'stuck', station='CELL1', tag='S1', value=0)
        ok('stuck S1 = 0 → PLC 输入 S1 = FALSE', await until(lambda: V('S1') is False, 2), V('S1'))
        ok('stuck：实训台和连接读到的仍是 1、点质量好', await bench_v('S1') is True and conn.read('S1').v is True and d.tags['IO/S1'].quality == 'good',
           (await bench_v('S1'), conn.read('S1').v, d.tags['IO/S1'].quality))
        comm.clear(rt, proto='devio', station='CELL1', tag='S1')
        ok('清除 stuck → PLC 输入回到 TRUE', await until(lambda: V('S1') is True, 2), V('S1'))

        # ---- bad
        await sensor('V1_CODE', 3)
        ok('起点：V1_CODE = 3', await until(lambda: V('V1_CODE') == 3, 2), V('V1_CODE'))
        comm.set_fault(rt, 'devio', 'bad', station='CELL1', tag='V1_CODE')
        await sensor('V1_CODE', 5)
        await asyncio.sleep(0.5)
        ok('bad → PLC 保持最后的好值 3（实训台已经是 5）、设备块点质量 bad', V('V1_CODE') == 3 and d.tags['IO/V1_CODE'].quality == 'bad'
           and conn.read('V1_CODE').v == 5, (V('V1_CODE'), d.tags['IO/V1_CODE'].quality, conn.read('V1_CODE').v))
        comm.clear(rt, proto='devio', station='CELL1', tag='V1_CODE')
        ok('清除 bad → PLC 读到 5、质量 good', await until(lambda: V('V1_CODE') == 5 and d.tags['IO/V1_CODE'].quality == 'good', 2),
           (V('V1_CODE'), d.tags['IO/V1_CODE'].quality))

        # ---- freeze
        comm.set_fault(rt, 'devio', 'freeze', station='CELL1', tag='S1')
        await asyncio.sleep(0.2)
        await sensor('S1', False)
        await asyncio.sleep(0.5)
        ok('freeze → 实训台 S1 变 0，PLC 仍是 TRUE', V('S1') is True and conn.read('S1').v is False, (V('S1'), conn.read('S1').v))
        comm.clear(rt, proto='devio', station='CELL1', tag='S1')
        ok('清除 freeze → PLC 跟上（FALSE）', await until(lambda: V('S1') is False, 2), V('S1'))

        # ---- drift（仿真时间每分钟 +120，实时锁下 1 s 仿真 = 1 s 墙钟）
        comm.set_fault(rt, 'devio', 'drift', station='CELL1', tag='V1_CODE', rate=120)
        ok('drift +120/分钟 → PLC 的 V1_CODE 往上漂（实训台一直是 5）', await until(lambda: (V('V1_CODE') or 0) >= 8, 4) and conn.read('V1_CODE').v == 5,
           (V('V1_CODE'), conn.read('V1_CODE').v))
        comm.clear(rt, proto='devio', station='CELL1', tag='V1_CODE')
        ok('清除 drift → 回到 5', await until(lambda: V('V1_CODE') == 5, 2), V('V1_CODE'))

        # ---- drop 100%
        comm.set_fault(rt, 'devio', 'drop', station='CELL1', tag='V1_CODE', drop_pct=100)
        await asyncio.sleep(0.2)
        await sensor('V1_CODE', 8)
        await asyncio.sleep(0.5)
        ok('drop 100% → 新值全丢，PLC 保持 5（实训台 8）', V('V1_CODE') == 5 and conn.read('V1_CODE').v == 8, (V('V1_CODE'), conn.read('V1_CODE').v))
        comm.clear(rt, proto='devio', station='CELL1', tag='V1_CODE')
        ok('清除 drop → 8', await until(lambda: V('V1_CODE') == 8, 2), V('V1_CODE'))

        # ---- 整条断开（设备级）
        ok('断开前：实时锁里有这条连接', ('devio', 'bench1') in pio.locks, pio.lock_view())
        comm.set_fault(rt, 'devio', 'disconnect', station='CELL1', minutes=0.05)          # 3 s 仿真时间后自动恢复
        ok('模拟断线 → 设备块离开实体模式（替身 / 保持）', await until(lambda: d.mode in ('twin', 'hold'), 3), d.mode)
        ok('模拟断线 → 实时锁放开、连接本身仍在线、设备块看到的是 offline', ('devio', 'bench1') not in pio.locks and conn.state == 'online'
           and d.conn_view.get('main', {}).get('state') == 'offline', (pio.lock_view(), conn.state, d.conn_view))
        ok('模拟断线列在 PlantIO 状态里', any(f['mode'] == 'disconnect' for f in pio.status()['faults']), pio.status()['faults'])

        async def tick_comm():                             # 服务里由工厂循环调 comm.tick（到时恢复）
            while True:
                comm.tick(rt)
                await asyncio.sleep(0.2)
        ticker = asyncio.create_task(tick_comm())
        ok('规则到时自动恢复 → 回到实体、重新上锁', await until(lambda: d.mode == 'real' and ('devio', 'bench1') in pio.locks and not comm.rules(p), 8),
           (d.mode, pio.lock_view(), comm.rules(p)))
        ticker.cancel()

        # ---- 整个过程实训台没有被写（除了心跳）
        wrote = sorted(n for n, w in conn.written.items() if w[1] > t0 and writes0.get(n) != w[1])
        st = await bench.astate()
        outs = {n: st['tags'][n]['v'] for n in ('C1_FWD', 'P1_EXTEND', 'LAMP_RUN')}
        ok('没有写许可：故障注入全过程实训台只收到心跳，输出全是 0', set(wrote) <= {'HB'} and not any(outs.values()), (wrote, outs))

        # ---- 有写许可时模拟断线 → 安全值
        pio.gate.grant(conn, minutes=30, by='test')
        await bench.apost('/panel', {'name': 'START', 'action': 'press'})
        ok('有写许可：按启动 → 实训台输送线转', await until(lambda: bench.state()['tags']['C1_FWD']['v'] is True, 3),
           bench.state()['tags']['C1_FWD'])
        comm.set_fault(rt, 'devio', 'disconnect', station='CELL1')
        ok('有写许可时模拟断线 → 实训台写成安全值（输送线停）', await until(lambda: bench.state()['tags']['C1_FWD']['v'] is False, 3),
           bench.state()['tags']['C1_FWD'])
        comm.clear(rt, proto='devio', station='CELL1')
        ok('清除 → 回到实体', await until(lambda: d.mode == 'real', 4), d.mode)
        pio.gate.revoke('bench1', by='test')

        # ---- 协议级（不指定设备）：全厂 devio 点都坏
        comm.set_fault(rt, 'devio', 'bad')
        await asyncio.sleep(0.4)
        ok('协议级 bad → 设备块所有读点质量 bad', all(d.tags['IO/' + n].quality == 'bad' for n in ('S1', 'V1_CODE', 'START')),
           {n: d.tags['IO/' + n].quality for n in ('S1', 'V1_CODE', 'START')})
        comm.clear(rt, proto='devio')
        ok('清除协议级 → 质量恢复', await until(lambda: d.tags['IO/S1'].quality == 'good', 2), d.tags['IO/S1'].quality)
        try:
            comm.set_fault(rt, 'devio', 'latency')
            ok('devio 不支持 latency（报错）', False)
        except ValueError as e:
            ok('devio 不支持 latency（报错）', '设备接入' in str(e), str(e))

        # ---- 报文记录（同一条 S7 连接）
        tb = conn.trace_buf
        ok('报文记录默认关', not tb.on and not tb.buf)
        tb.enable(True)
        ok('打开后 10 分钟自动关', abs(tb.on_until - time.time() - trace.AUTO_OFF_S) < 2 and trace.AUTO_OFF_S == 600)
        await asyncio.sleep(0.4)
        its = tb.items()
        ok('S7 报文：有收有发、十六进制、协议讲解', any(i['dir'] == 'tx' for i in its) and any(i['dir'] == 'rx' for i in its)
           and all(i['hex'] for i in its) and any('S7' in (i['explain'] or '') for i in its), its[-2:])
        tb.enable(True, seconds=0.3)
        await asyncio.sleep(0.5)
        n = len(tb.buf)
        await asyncio.sleep(0.4)
        ok('到时自动关、关了不再记', not tb.on and len(tb.buf) == n, (tb.on, n, len(tb.buf)))
        ok('连接的协议是 s7', conn.driver == 's7', conn.driver)
        save_pcap('s7_bench', conn.driver, tb)
    finally:
        for t in tasks:
            t.cancel()
        try:
            devio.detach(rt)
        except Exception:                                  # noqa: BLE001
            pass
        await site.stop()
        bench.stop()


# ============================================================ 2. 报文：各协议
def save_pcap(name, proto, tb):
    os.makedirs(PCAP_DIR, exist_ok=True)
    f = os.path.join(PCAP_DIR, f'{name}.pcap')
    with open(f, 'wb') as fh:
        fh.write(tb.pcap(proto))
    return f


def parse_pcap(data):
    """→ [(ip 协议, 源端口, 目的端口, 负载, IP 校验和对不对)]；格式不对抛异常。"""
    magic, vmaj, vmin, _tz, _sig, snap, link = struct.unpack('<IHHiIII', data[:24])
    assert magic == 0xA1B2C3D4 and (vmaj, vmin) == (2, 4) and link == 1, 'pcap header'
    pos, out = 24, []
    while pos < len(data):
        _ts, _us, incl, orig = struct.unpack('<IIII', data[pos:pos + 16])
        pos += 16
        fr = data[pos:pos + incl]
        pos += incl
        assert incl == orig == len(fr), 'record length'
        assert fr[12:14] == b'\x08\x00', 'ethertype'
        ip = fr[14:34]
        tot = struct.unpack('>H', ip[2:4])[0]
        assert ip[0] == 0x45 and tot == len(fr) - 14, 'ip length'
        csum_ok = trace._csum(ip) == 0
        proto = ip[9]
        seg = fr[34:]
        if proto == 6:
            sp, dp = struct.unpack('>HH', seg[:4])
            off = (seg[12] >> 4) * 4
            payload = seg[off:]
        else:
            sp, dp, ulen = struct.unpack('>HHH', seg[:6])
            assert ulen == len(seg), 'udp length'
            payload = seg[8:]
        out.append((proto, sp, dp, payload, csum_ok))
    return out


def tshark_bin():
    t = os.environ.get('VF_TSHARK') or shutil.which('tshark')
    if not t and os.path.exists(r'C:\Program Files\Wireshark\tshark.exe'):
        t = r'C:\Program Files\Wireshark\tshark.exe'
    return t


async def one_face(tag, proto, face, cfg, tags, want_ip, want_port, explain_has, ws_proto):
    site = devio.site()
    c = await site.put({'id': f'tr_{tag}', 'driver': proto, 'access': 'rw', 'config': {'poll_ms': 40, 'timeout_ms': 800, **cfg}, 'tags': tags})
    c.trace_buf.enable(True)
    try:
        await until(lambda: c.state in ('online', 'degraded') and len(c.trace_buf.buf) >= 8, 6)
        w = [t['name'] for t in tags if t.get('access') == 'rw']
        if w:
            await c.write_now([(w[0], 1)])
        await asyncio.sleep(0.2)
        c.trace_buf.enable(False)                          # 关掉再导出：缓冲不再变，pcap 和条目一一对应
        its = c.trace_buf.items(limit=10 ** 6)
        bins = [i for i in its if i['hex']]
        ok(f'{tag}：记到收发报文', any(i['dir'] == 'tx' for i in bins) and any(i['dir'] == 'rx' for i in bins), (c.state, c.last_error, its[:2]))
        ok(f'{tag}：协议讲解', bins and all(explain_has in (i['explain'] or '') for i in bins), [i['explain'] for i in bins[:3]])
        f = save_pcap(tag, proto, c.trace_buf)
        with open(f, 'rb') as fh:
            data = fh.read()
        try:
            recs = parse_pcap(data)
            frames = [bytes.fromhex(i['hex'].replace(' ', '')) for i in bins]
            good = (len(recs) == len(frames) and all(r[0] == want_ip and r[4] for r in recs) and all(want_port in (r[1], r[2]) for r in recs)
                    and [r[3] for r in recs] == frames)
            ok(f'{tag}：pcap 逐帧校验（{"TCP" if want_ip == 6 else "UDP"} {want_port}、IP 校验和、负载 = 报文）', good,
               [(r[0], r[1], r[2], len(r[3]), r[4]) for r in recs[:3]])
        except AssertionError as e:
            ok(f'{tag}：pcap 逐帧校验', False, str(e))
        ts = tshark_bin()
        if ts:
            r = subprocess.run([ts, '-r', f, '-Y', '_ws.malformed || _ws.expert.severity == error'], capture_output=True, text=True, encoding='utf-8',
                               errors='replace', timeout=60)
            ok(f'{tag}：tshark 解析无 malformed', r.returncode == 0 and not r.stdout.strip(), (r.stdout[-400:], r.stderr[-300:]))
            if ws_proto:
                r = subprocess.run([ts, '-r', f, '-T', 'fields', '-e', 'frame.protocols'], capture_output=True, text=True, encoding='utf-8',
                                   errors='replace', timeout=60)
                lines = [x for x in r.stdout.splitlines() if x.strip()]
                ok(f'{tag}：tshark 按协议认出 {ws_proto}', lines and all(ws_proto in x for x in lines), lines[:3])
    finally:
        await site.delete(c.id)


async def case_trace():
    from vfactory.devio.faces.fins import FinsFace
    from vfactory.devio.faces.modbus import ModbusFace
    from vfactory.devio.faces.slmp import SlmpFace
    devio.set_site(hub.Site('tr', persist=False))
    await devio.site().start()
    if not tshark_bin():
        print('SKIP tshark 交叉解析：没找到 tshark（装 Wireshark，或设环境变量 VF_TSHARK）；pcap 只做自校验', flush=True)
    face = await ModbusFace(port=0, host='127.0.0.1', units=(1,)).start()
    face.set('HR10', 'INT', 7)
    await one_face('modbus_tcp', 'modbus_tcp', face, {'host': '127.0.0.1', 'port': face.port, 'unit': 1},
                   [{'name': 'R', 'address': 'HR10', 'dtype': 'INT'}, {'name': 'CO', 'address': 'CO1', 'dtype': 'BOOL', 'access': 'rw'}],
                   6, 502, 'MBAP', 'mbtcp')
    await face.stop()
    face = await ModbusFace(port=0, host='127.0.0.1', units=(1,), rtu=True).start()
    face.set('HR10', 'INT', 7)
    await one_face('modbus_rtu', 'modbus_rtu', face, {'host': '127.0.0.1', 'port': face.port, 'unit': 1},
                   [{'name': 'R', 'address': 'HR10', 'dtype': 'INT'}], 6, trace.RAW_PORTS['modbus_rtu'], 'RTU', '')
    await face.stop()
    face = await SlmpFace(port=0, host='127.0.0.1').start()
    face.set('D200', 'INT', -42)
    await one_face('slmp', 'slmp', face, {'host': '127.0.0.1', 'port': face.port},
                   [{'name': 'D', 'address': 'D200', 'dtype': 'INT'}, {'name': 'M', 'address': 'M100', 'dtype': 'BOOL', 'access': 'rw'}],
                   6, 5007, 'SLMP', '')
    await face.stop()
    for transport, ipp, ws in (('tcp', 6, 'omron'), ('udp', 17, 'omron')):
        face = await FinsFace(port=0, host='127.0.0.1', udp=True).start()
        face.set('D100', 'INT', -9)
        await one_face(f'fins_{transport}', 'fins', face, {'host': '127.0.0.1', 'port': face.port, 'transport': transport},
                       [{'name': 'D', 'address': 'D100', 'dtype': 'INT'}, {'name': 'B', 'address': 'D110.05', 'dtype': 'BOOL', 'access': 'rw'}],
                       ipp, 9600, 'FINS', ws)
        await face.stop()
    await devio.site().stop()
    f = os.path.join(PCAP_DIR, 's7_bench.pcap')
    if os.path.exists(f):
        recs = parse_pcap(open(f, 'rb').read())
        ok('S7（实训台）pcap 逐帧校验（TCP 102）', recs and all(r[0] == 6 and 102 in (r[1], r[2]) and r[4] for r in recs), len(recs))
        ts = tshark_bin()
        if ts:
            r = subprocess.run([ts, '-r', f, '-Y', '_ws.malformed || _ws.expert.severity == error'], capture_output=True, text=True, encoding='utf-8',
                               errors='replace', timeout=60)
            ok('S7：tshark 解析无 malformed', r.returncode == 0 and not r.stdout.strip(), r.stdout[-400:])
            r = subprocess.run([ts, '-r', f, '-T', 'fields', '-e', 'frame.protocols'], capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=60)
            lines = [x for x in r.stdout.splitlines() if x.strip()]
            ok('S7：tshark 认出 s7comm', lines and all('s7comm' in x or 'cotp' in x for x in lines), lines[:3])
    print('pcap 文件：' + PCAP_DIR, flush=True)


async def main():
    if not ONLY or 'fault' in ONLY:
        await case_fault()
    if not ONLY or 'trace' in ONLY:
        await case_trace()
    bad = [r for r in R if not r[1]]
    print(f'\n{len(R) - len(bad)}/{len(R)} passed')
    sys.exit(1 if bad else 0)


if __name__ == '__main__':
    if sys.platform == 'win32':
        asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())
    asyncio.run(main())
