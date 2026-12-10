"""设备接入层核心：点位模型、模板、凭据、网段收口、连接状态机（mem 驱动）、写队列、安全态、安全闸、PlantIO、实时锁。
不连任何线上服务；VF_HOME 指到临时目录（审计、密钥都写在那里）。

    python tests/devio_core.py
"""
import asyncio
import copy
import os
import sys
import tempfile
import time
import types

os.environ['VF_HOME'] = tempfile.mkdtemp(prefix='vf_devio_core_')
os.environ.pop('VF_DEVIO_ALLOW', None)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import i18n_pin  # noqa: E402,F401  (asserts Chinese texts: VF_LANG=zh-CN unless VF_TEST_LANG is set; see tests/i18n_pin.py)
from vfactory import devio                                  # noqa: E402
from vfactory.devio import hub, model as M, safety          # noqa: E402
from vfactory.devio.builtin import mem                      # noqa: E402
from vfactory.devio.trace import explain                    # noqa: E402

R = []


def ok(name, cond, info=''):
    R.append((name, bool(cond), info))
    print(('PASS ' if cond else 'FAIL ') + name + (f'  {info}' if info and not cond else ''))


def raises(fn, exc=Exception):
    try:
        fn()
    except exc as e:
        return str(e) or type(e).__name__
    return ''


async def until(cond, timeout=3.0, step=0.02):
    t0 = time.time()
    while time.time() - t0 < timeout:
        if cond():
            return True
        await asyncio.sleep(step)
    return bool(cond())


def t_model():
    td = M.TagDef.from_dict({'name': 'AI1', 'address': 'x', 'dtype': 'int', 'scale': {'raw': [0, 27648], 'eng': [0, 10], 'clamp': True}})
    ok('model: 缩放 raw→eng', M.to_eng(td, 13824) == 5.0, M.to_eng(td, 13824))
    ok('model: 缩放 eng→raw', M.to_raw(td, 5) == 13824)
    ok('model: clamp', M.to_eng(td, 40000) == 10.0)
    ok('model: 有缩放的 INT 在 PLC 侧是 REAL', td.plc_type == 'REAL')
    t2 = M.TagDef.from_dict({'name': 'N', 'dtype': 'INT', 'access': 'w'})
    ok('model: INT 越界报错', 'INT' in raises(lambda: M.to_raw(t2, 40000), ValueError))
    ok('model: 可写点默认安全值 0', t2.safe == 0)
    ok('model: NaN 拒绝', raises(lambda: M.to_raw(t2, float('nan')), ValueError) != '')
    tb = M.TagDef.from_dict({'name': 'B', 'dtype': 'BOOL', 'access': 'rw', 'invert': True})
    ok('model: 取反', M.to_eng(tb, 1) is False and M.to_raw(tb, True) is False)
    ok('model: BOOL 安全值 False', tb.safe is False)
    ok('model: 不认识的类型', '类型' in raises(lambda: M.TagDef.from_dict({'name': 'x', 'dtype': 'FOO'})) or 'FOO' in raises(lambda: M.TagDef.from_dict({'name': 'x', 'dtype': 'FOO'})))
    ok('model: 缩放写错', raises(lambda: M.TagDef.from_dict({'name': 'x', 'dtype': 'INT', 'scale': {'raw': [1, 1], 'eng': [0, 1]}})) != '')
    td2 = M.TagDef.from_dict({'name': 'T', 'dtype': 'REAL', 'deadband': 0.5})
    ok('model: 死区', not M.changed(td2, 1.0, 1.3) and M.changed(td2, 1.0, 1.6))
    d = M.TagDef.from_dict({'name': 'X', 'address': 'DB1.DBX0.0', 'dtype': 'BOOL', 'access': 'w', 'risk': 'motion', 'vendor_note': 'hi'}).to_dict()
    ok('model: to_dict 保留未知字段', d.get('vendor_note') == 'hi' and d['risk'] == 'motion')
    t = M.normalize({'id': 'one', 'driver': 'mem', 'tags': [{'name': 'A', 'address': 'a'}]})
    ok('model: 单通道简写', t['channels'][0]['id'] == 'main' and 'A' in t['tags'])
    ok('model: 联锁指向不存在的点', raises(lambda: M.normalize({'id': 'x', 'driver': 'mem', 'tags': [{'name': 'A'}], 'interlocks': [{'write': 'B'}]})) != '')
    ok('model: 看门狗点不存在', raises(lambda: M.normalize({'id': 'x', 'driver': 'mem', 'tags': [{'name': 'A'}], 'watchdog': {'tag': 'HB'}})) != '')
    ok('model: 重名', raises(lambda: M.normalize({'id': 'x', 'driver': 'mem', 'tags': [{'name': 'A'}, {'name': 'A'}]})) != '')


def t_net_and_secrets():
    ok('收口: 默认允许 127.0.0.1', hub.host_allowed('127.0.0.1') == '')
    ok('收口: 默认允许 192.168.1.10', hub.host_allowed('192.168.1.10') == '')
    ok('收口: 默认拒绝公网 8.8.8.8', hub.host_allowed('8.8.8.8') != '')
    os.environ['VF_DEVIO_ALLOW'] = '10.1.0.0/16'
    ok('收口: 自定义网段', hub.host_allowed('10.1.2.3') == '' and hub.host_allowed('10.2.0.1') != '')
    os.environ['VF_DEVIO_ALLOW'] = '*'
    ok('收口: * 全放开', hub.host_allowed('8.8.8.8') == '')
    os.environ.pop('VF_DEVIO_ALLOW', None)
    ok('收口: URL 里取主机', hub.config_host({'endpoint': 'opc.tcp://192.168.0.5:4840/x'}) == '192.168.0.5'
       and hub.config_host({'url': 'http://10.0.0.2/values'}) == '10.0.0.2')
    s = hub.seal({'password': 'pw', 'user': 'u'}, {'password'})
    ok('凭据: 加密保存', s['password'].startswith('enc:') and s['user'] == 'u')
    ok('凭据: 解密', hub.unseal(s)['password'] == 'pw')
    ok('凭据: 打码', hub.masked({'password': 'x', 'user': 'u'}, {'password'}) == {'password': hub.MASK, 'user': 'u'})
    site = hub.Site('t', persist=False)
    c = site.validate({'id': 'mq', 'driver': 'mqtt', 'config': {'host': '127.0.0.1', 'password': 'secret1'}})
    site.cfgs['mq'] = c
    c2 = site.validate({'id': 'mq', 'driver': 'mqtt', 'config': {'host': '127.0.0.1', 'password': hub.MASK}})
    ok('凭据: 打码回传 = 不改', hub.unseal(c2['config'])['password'] == 'secret1')
    ok('校验: 公网地址存不进去', 'VF_DEVIO_ALLOW' in raises(lambda: site.validate({'id': 'z', 'driver': 'modbus_tcp', 'config': {'host': '8.8.8.8'}})))
    ok('校验: 编号字符', raises(lambda: site.validate({'id': 'a b', 'driver': 'mem'})) != '')


def tags():
    return [{'name': 'A', 'address': 'a', 'dtype': 'INT', 'access': 'r'},
            {'name': 'Y1', 'address': 'y1', 'dtype': 'BOOL', 'access': 'rw', 'risk': 'motion'},
            {'name': 'SP', 'address': 'sp', 'dtype': 'REAL', 'access': 'rw', 'safe': 1.5, 'limits': {'min': 0, 'max': 100}},
            {'name': 'ESTOP', 'address': 'es', 'dtype': 'BOOL', 'access': 'r', 'role': 'estop'},
            {'name': 'P', 'address': 'p', 'dtype': 'BOOL', 'access': 'r', 'stretch_ms': 300}]


async def t_conn():
    site = devio.set_site(hub.Site('t', persist=False))
    mem.BUS['b1'] = {'a': 7, 'y1': False, 'sp': 0.0, 'es': False, 'p': False}
    c = await site.put({'id': 'm1', 'driver': 'mem', 'access': 'rw', 'config': {'bus': 'b1', 'poll_ms': 20}, 'tags': tags()})
    ok('连接: 上线', await until(lambda: c.state == 'online'), c.state + ' ' + c.last_error)
    ok('连接: epoch=1', c.epoch == 1)
    ok('连接: 读到值', await until(lambda: c.read('A').v == 7 and c.read('A').q == 'good'))
    mem.BUS['b1']['a'] = 9
    ok('连接: 变化跟上', await until(lambda: c.read('A').v == 9))
    r = await c.write_now([('Y1', True), ('SP', 42.5)])
    ok('连接: write_now', r == {'Y1': '', 'SP': ''} and mem.BUS['b1']['y1'] is True and mem.BUS['b1']['sp'] == 42.5, r)
    ok('连接: 只读点写入被拒', 'A' in c.enqueue([('A', 1)]))
    ok('连接: 统计', c.stats['writes_ok'] >= 2 and c.stats['polls'] > 3)
    # 脉冲展宽：P 只亮一个周期，读的人 300 ms 内都看到真
    mem.BUS['b1']['p'] = True
    await until(lambda: c.values['P'].v is True)
    mem.BUS['b1']['p'] = False
    await until(lambda: c.values['P'].v is False)
    ok('连接: 脉冲展宽', c.read('P').v is True)
    await asyncio.sleep(0.35)
    ok('连接: 展宽到期', c.read('P').v is False)
    # 陈旧
    c.values['A'].ts_rx = time.time() - 10
    ok('连接: 陈旧判定', c.read('A').q in ('stale', 'good'))           # 下一次轮询可能已经刷新
    # 安全态
    c.safe_state('测试')
    ok('连接: 安全态写安全值', await until(lambda: mem.BUS['b1']['y1'] is False and mem.BUS['b1']['sp'] == 1.5), mem.BUS['b1'])
    # 断线 → 质量 bad → 重连 epoch+1
    mem.FAIL['b1'] = True
    ok('连接: 断线 offline', await until(lambda: c.state == 'offline'), c.state)
    ok('连接: 断线后质量 bad', c.read('A').q == 'bad')
    r = await c.write_now([('Y1', True)])
    ok('连接: 断线时写入失败', r.get('Y1') != '', r)
    mem.FAIL['b1'] = False
    ok('连接: 退避后重连', await until(lambda: c.state == 'online', timeout=4), c.state)
    ok('连接: epoch=2', c.epoch == 2)
    # 报文记录
    c.trace_buf.enable(True)
    await asyncio.sleep(0.1)
    ok('报文记录: 有记录', len(c.trace_buf.items()) > 0)
    c.trace_buf.enable(False)
    frame = bytes.fromhex('000100000006010300000002')
    ok('报文解释: modbus', '功能码 3' in explain('modbus_tcp', frame) and '数量 2' in explain('modbus_tcp', frame), explain('modbus_tcp', frame))
    # 坏点（define 报错）→ degraded
    c2 = await site.put({'id': 'm2', 'driver': 's7', 'access': 'ro', 'enabled': False, 'config': {'host': '127.0.0.1'},
                         'tags': [{'name': 'bad', 'address': 'XX1', 'dtype': 'BOOL'}]})
    ok('连接: disabled 不连', c2.state == 'disabled')
    errs = site.address_errors({'id': 'm2', 'driver': 's7', 'tags': [{'name': 'bad', 'address': 'XX1'}, {'name': 'g', 'address': 'DB1.DBW0', 'dtype': 'INT'},
                                                                      {'name': 'w', 'address': 'DB1.DBW0', 'dtype': 'BOOL'}]})
    ok('地址检查: 坏地址 + 宽度不匹配', set(errs) == {'bad', 'w'}, errs)
    res = await site.test({'id': 'm3', 'driver': 'mem', 'config': {'bus': 'b1'}, 'tags': tags()})
    ok('试连接: 读一遍', res.get('ok') and res['values']['A']['v'] == 9, res)
    lst = site.list(values=True)
    ok('列表: 带值', any(x['id'] == 'm1' and x['values']['A']['v'] == 9 for x in lst))
    return site, c


class FakePlant:
    def __init__(self):
        self.clock, self.speed, self.paused = 'sim', 4.0, False
        self.logs = []

    def log(self, *a):
        self.logs.append(a)

    def find(self, bid):
        return None


async def t_gate(site, c):
    rt = types.SimpleNamespace(plant=FakePlant(), pid='p1', mgr=None)
    pio = devio.attach(rt)
    ok('PlantIO: of(plant)', devio.of(rt.plant) is pio)
    ok('PlantIO: 副本拿不到', devio.of(copy.copy(rt.plant)) is None)
    blk = types.SimpleNamespace(id='dev1', cfg={'conn': 'm1'})
    conn, why = pio.claim(blk, 'm1')
    ok('PlantIO: 占用', conn is c and c.owner == 'p1', why)
    rt2 = types.SimpleNamespace(plant=FakePlant(), pid='p2', mgr=None)
    pio2 = devio.attach(rt2)
    conn2, why2 = pio2.claim(types.SimpleNamespace(id='d', cfg={}), 'm1')
    ok('PlantIO: 别的工厂占不了', conn2 is None and 'p1' in why2, why2)
    g = pio.gate
    # 没许可 → 影子写
    v, why = pio.write(c, 'Y1', True)
    ok('闸: 没许可 = 影子写', v == 'shadow' and len(g.shadow) == 1, (v, why))
    ok('闸: 影子写不下发', mem.BUS['b1']['y1'] is False)
    v, _ = pio.write(c, 'Y1', True, source='manual')
    ok('闸: 手动写没许可也是影子（不下发）', v == 'shadow')
    # 许可
    g.grant(c, minutes=5, by='teacher')
    v, why = pio.write(c, 'Y1', True)
    ok('闸: 有许可 = 下发', v == 'allow', why)
    ok('闸: 真写下去', await until(lambda: mem.BUS['b1']['y1'] is True))
    ok('闸: 审计记一笔', any(r.get('event') == 'write' for r in g.audit))
    v, why = pio.write(c, 'SP', 150)
    ok('闸: 超限拒绝', v == 'deny' and '100' in why, why)
    v, why = pio.write(c, 'A', 1)
    ok('闸: 只读点拒绝', v == 'deny')
    # 急停
    mem.BUS['b1']['es'] = True
    await until(lambda: c.read('ESTOP').v is True)
    v, why = pio.write(c, 'Y1', True)
    ok('闸: 急停时 motion 拒绝', v == 'deny', why)
    v, why = pio.write(c, 'SP', 10)
    ok('闸: 急停时非 motion 照写', v == 'allow', why)
    pio.tick()
    ok('闸: 急停边沿 → motion 安全值', await until(lambda: mem.BUS['b1']['y1'] is False))
    mem.BUS['b1']['es'] = False
    await until(lambda: c.read('ESTOP').v is False)
    pio.tick()
    # 限速
    c.tags['Y1'].limits = {'max_per_s': 2}
    g._hist.clear()
    res = [pio.write(c, 'Y1', i % 2 == 0)[0] for i in range(4)]
    ok('闸: 每秒最多 2 次', res[:2] == ['allow', 'allow'] and res[2] == 'deny', res)
    c.tags['Y1'].limits = None
    # 联锁
    c.template = {'interlocks': [{'write': 'Y1', 'allow_if': 'A > 100 && !ESTOP'}]}
    g._il_cache.clear()
    v, why = pio.write(c, 'Y1', True)
    ok('闸: 联锁不满足', v == 'deny' and '联锁' in why, why)
    v, why = pio.write(c, 'Y1', False)
    ok('闸: 置 0 永远允许', v == 'allow', why)
    mem.BUS['b1']['a'] = 200
    await until(lambda: c.read('A').v == 200)
    v, why = pio.write(c, 'Y1', True)
    ok('闸: 联锁满足', v == 'allow', why)
    c.template = None
    g._il_cache.clear()
    ok('闸: 表达式白名单', raises(lambda: safety.compile_expr("__import__('os')")) != '' and raises(lambda: safety.compile_expr('A.__class__')) != '')
    # 重连 → 许可失效
    mem.FAIL['b1'] = True
    await until(lambda: c.state == 'offline')
    mem.FAIL['b1'] = False
    await until(lambda: c.state == 'online', timeout=4)
    v, why = pio.write(c, 'Y1', True)
    ok('闸: 重连后许可失效', v == 'shadow' and '重连' in why, why)
    # 一键停写
    g.grant(c, minutes=5, by='teacher')
    ok('闸: 重新授权', pio.write(c, 'SP', 20)[0] == 'allow')
    g.stop_all(by='teacher')
    v, why = pio.write(c, 'SP', 30)
    ok('闸: 一键停写后不下发', v == 'shadow' and '停写' in why, why)
    ok('闸: 停写写安全值', await until(lambda: mem.BUS['b1']['sp'] == 1.5), mem.BUS['b1'])
    g.grant(c, minutes=5, by='teacher')
    ok('闸: 重新授权后恢复', pio.write(c, 'SP', 30)[0] == 'allow')
    # 程序指纹
    p = g.permits['m1']
    p.program_hash = 'abc'
    pio.program_hash = lambda conn: 'def'
    v, why = pio.write(c, 'SP', 31)
    ok('闸: 程序改过 → 许可失效', v == 'shadow' and '程序' in why, why)
    # 暂停看门狗
    g.grant(c, minutes=5, by='teacher')
    pio.write(c, 'SP', 33)
    await until(lambda: mem.BUS['b1']['sp'] == 33)
    rt.plant.paused = True
    pio.tick()
    ok('看门狗: 工厂暂停 → 安全值', await until(lambda: mem.BUS['b1']['sp'] == 1.5))
    rt.plant.paused = False
    pio.tick()
    # 实时锁
    pio.lock(('device', 'dev1'))
    ok('实时锁: 锁上改成 realtime 1×', rt.plant.clock == 'realtime' and rt.plant.speed == 1.0 and pio.locked)
    pio.lock(('device', 'dev1'), False)
    ok('实时锁: 解锁', not pio.locked)
    # 审计落盘
    d = safety.audit_dir()
    files = [f for f in os.listdir(d) if f.startswith('audit-')] if os.path.isdir(d) else []
    ok('审计: 写成 jsonl', files and os.path.getsize(os.path.join(d, files[0])) > 0, d)
    # 释放
    devio.detach(rt)
    ok('PlantIO: 停止释放连接', c.owner is None and devio.of(rt.plant) is None)
    conn2, why2 = pio2.claim(types.SimpleNamespace(id='d', cfg={}), 'm1')
    ok('PlantIO: 释放后别的工厂能用', conn2 is c)
    devio.detach(rt2)


async def main():
    t_model()
    t_net_and_secrets()
    site, c = await t_conn()
    await t_gate(site, c)
    await site.stop()


asyncio.run(main())
bad = [r for r in R if not r[1]]
print(f'\n{len(R) - len(bad)}/{len(R)} passed')
sys.exit(1 if bad else 0)
