"""内置驱动对各自的协议面孔（零硬件）：读、写、批量、坏地址（define 报错 → degraded）、断线 → offline → 重连、超时。
面孔已经用独立的客户端交叉验证过（tests/faces_cross.py），这里验证驱动 + 连接层。临时端口，不连任何线上服务。

    python tests/devio_drivers.py
"""
import asyncio
import os
import sys
import tempfile
import time

os.environ['VF_HOME'] = tempfile.mkdtemp(prefix='vf_devio_drv_')
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import i18n_pin  # noqa: E402,F401  (asserts Chinese texts: VF_LANG=zh-CN unless VF_TEST_LANG is set; see tests/i18n_pin.py)
from vfactory import devio                                  # noqa: E402
from vfactory.devio import hub, registry                    # noqa: E402
from vfactory.devio.faces.fins import FinsFace              # noqa: E402
from vfactory.devio.faces.http import HttpFace              # noqa: E402
from vfactory.devio.faces.modbus import ModbusFace          # noqa: E402
from vfactory.devio.faces.mqtt import MqttFace              # noqa: E402
from vfactory.devio.faces.opcua import OpcUaFace            # noqa: E402
from vfactory.devio.faces.s7 import S7Face, S7Memory        # noqa: E402
from vfactory.devio.faces.serialtext import SerialTextFace  # noqa: E402
from vfactory.devio.faces.slmp import SlmpFace              # noqa: E402

R = []


def ok(name, cond, info=''):
    R.append((name, bool(cond), info))
    print(('PASS ' if cond else 'FAIL ') + name + (f'  {info}' if info and not cond else ''), flush=True)


async def until(cond, timeout=4.0, step=0.03):
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            if cond():
                return True
        except Exception:                                    # noqa: BLE001
            pass
        await asyncio.sleep(step)
    try:
        return bool(cond())
    except Exception:                                        # noqa: BLE001
        return False


SITE = devio.set_site(hub.Site('drv', persist=False))


async def connect(cid, driver, config, tags, access='rw'):
    c = await SITE.put({'id': cid, 'driver': driver, 'access': access, 'config': {'poll_ms': 50, 'timeout_ms': 800, **config}, 'tags': tags})
    await until(lambda: c.state in ('online', 'degraded'), 6)
    return c


def vals(c):
    return {n: c.read(n).v for n in c.tags if c.tags[n].readable}


async def check_rw(tag, c, face, expect_read, writes, read_back):
    """expect_read {点: 值}；writes [(点, 值)]；read_back {点: (地址, 类型, 期望)}。"""
    good = await until(lambda: all(_eq(c.read(n).v, v) and c.read(n).q == 'good' for n, v in expect_read.items()))
    ok(f'{tag}: 读', good, f'{vals(c)} state={c.state} err={c.last_error} tagerr={c.errors}')
    if writes:
        r = await c.write_now(writes)
        ok(f'{tag}: 写', all(v == '' for v in r.values()), r)
        got = {n: face.get(a, t) for n, (a, t, _) in read_back.items()}
        ok(f'{tag}: 写到设备', await until(lambda: all(_eq(face.get(a, t), want) for n, (a, t, want) in read_back.items()), 2),
           {n: face.get(a, t) for n, (a, t, _) in read_back.items()} or got)


def _eq(a, b):
    if isinstance(b, float) and isinstance(a, (int, float)):
        return abs(a - b) < 1e-4
    return a == b


async def reconnect(tag, c, face):
    e0 = c.epoch
    face.fault['reject'] = True
    face.kick()
    ok(f'{tag}: 断线 → offline', await until(lambda: c.state in ('offline', 'connecting'), 4), c.state)
    ok(f'{tag}: 断线 → 质量 bad', all(c.read(n).q == 'bad' for n in c.tags if c.tags[n].readable))
    face.fault['reject'] = False
    ok(f'{tag}: 重连', await until(lambda: c.state in ('online', 'degraded') and c.epoch > e0, 8), f'{c.state} {c.last_error}')


# ---------------------------------------------------------------- S7
async def t_s7():
    face = await S7Face(S7Memory(dbs=[100, 101]), port=0, host='127.0.0.1').start()
    face.set('DB100.DBX0.0', 'BOOL', True)
    face.set('DB100.DBW2', 'INT', -123)
    face.set('DB100.DBD4', 'REAL', 21.5)
    face.set('MW10', 'INT', 77)
    face.set('DB100.DBB8', 'BYTE', 200)
    tags = [{'name': 'S1', 'address': 'DB100.DBX0.0', 'dtype': 'BOOL'}, {'name': 'CNT', 'address': 'DB100.DBW2', 'dtype': 'INT'},
            {'name': 'TEMP', 'address': 'DB100.DBD4', 'dtype': 'REAL'}, {'name': 'MW', 'address': 'MW10', 'dtype': 'INT'},
            {'name': 'B', 'address': 'DB100.DBB8', 'dtype': 'BYTE'},
            {'name': 'Q', 'address': 'Q0.1', 'dtype': 'BOOL', 'access': 'rw'}, {'name': 'SP', 'address': 'DB101.DBD0', 'dtype': 'REAL', 'access': 'rw'},
            {'name': 'DW', 'address': 'DB101.DBW4', 'dtype': 'INT', 'access': 'rw'}, {'name': 'Y', 'address': 'M0.3', 'dtype': 'BOOL', 'access': 'w'},
            {'name': 'BAD', 'address': 'DB100.DBW2', 'dtype': 'BOOL'}]
    c = await connect('s7', 's7', {'host': '127.0.0.1', 'port': face.port}, tags)
    ok('s7: 坏地址 → degraded + 逐点错误', c.state == 'degraded' and 'BAD' in c.errors, f'{c.state} {c.errors}')
    await check_rw('s7', c, face, {'S1': True, 'CNT': -123, 'TEMP': 21.5, 'MW': 77, 'B': 200},
                   [('Q', True), ('SP', 3.25), ('DW', -5), ('Y', True)],
                   {'Q': ('Q0.1', 'BOOL', True), 'SP': ('DB101.DBD0', 'REAL', 3.25), 'DW': ('DB101.DBW4', 'INT', -5), 'Y': ('M0.3', 'BOOL', True)})
    ok('s7: 只写点显示最近写的值', c.read('Y').v is True)
    ok('s7: 报文计数', c.stats['bytes_tx'] > 0 and c.stats['bytes_rx'] > 0)
    # DB 不存在：只坏这一块，不掉线
    c2 = await connect('s7b', 's7', {'host': '127.0.0.1', 'port': face.port},
                       [{'name': 'OK', 'address': 'DB100.DBW2', 'dtype': 'INT'}, {'name': 'NODB', 'address': 'DB999.DBW0', 'dtype': 'INT'}], access='ro')
    ok('s7: 不存在的 DB 只坏这一点', await until(lambda: c2.read('OK').v == -123 and c2.read('NODB').q == 'bad' and c2.state in ('online', 'degraded')),
       f'{vals(c2)} {c2.state} {c2.last_error}')
    await SITE.delete('s7b')
    await reconnect('s7', c, face)
    await SITE.delete('s7')
    await face.stop()


# ---------------------------------------------------------------- Modbus
async def t_modbus(rtu=False, swap=False):
    tag = 'modbus_rtu' if rtu else ('modbus_tcp(CDAB)' if swap else 'modbus_tcp')
    face = await ModbusFace(port=0, host='127.0.0.1', units=(1,), rtu=rtu, word_swap=swap).start()
    face.set('DI3', 'BOOL', True)
    face.set('IR5', 'INT', -7)
    face.set('HR10', 'REAL', 12.75)
    face.set('HR20', 'DINT', -100000)
    tags = [{'name': 'DI', 'address': 'DI3', 'dtype': 'BOOL'}, {'name': 'IR', 'address': 'IR5', 'dtype': 'INT'},
            {'name': 'R', 'address': 'HR10', 'dtype': 'REAL'}, {'name': 'D', 'address': 'HR20', 'dtype': 'DINT'},
            {'name': 'CO', 'address': 'CO1', 'dtype': 'BOOL', 'access': 'rw'}, {'name': 'SP', 'address': 'HR30', 'dtype': 'REAL', 'access': 'rw'},
            {'name': 'W', 'address': 'HR40', 'dtype': 'UINT', 'access': 'rw'},
            {'name': 'BAD', 'address': 'XX1', 'dtype': 'INT'}]
    drv = 'modbus_rtu' if rtu else 'modbus_tcp'
    c = await connect(tag.replace('(', '_').replace(')', ''), drv, {'host': '127.0.0.1', 'port': face.port, 'unit': 1, 'word_swap': swap}, tags)
    ok(f'{tag}: 坏地址', 'BAD' in c.errors, c.errors)
    await check_rw(tag, c, face, {'DI': True, 'IR': -7, 'R': 12.75, 'D': -100000},
                   [('CO', True), ('SP', -2.5), ('W', 65000)],
                   {'CO': ('CO1', 'BOOL', True), 'SP': ('HR30', 'REAL', -2.5), 'W': ('HR40', 'UINT', 65000)})
    r = c.enqueue([('IR', 1)])
    ok(f'{tag}: 只读区不能写', 'IR' in r)
    if not rtu and not swap:
        # 超时：设备不回话 → 掉线；恢复后重连
        face.fault['drop'] = True
        ok(f'{tag}: 不回话 → offline', await until(lambda: c.state in ('offline', 'connecting'), 5), c.state)
        face.fault['drop'] = False
        ok(f'{tag}: 恢复', await until(lambda: c.state in ('online', 'degraded'), 8), f'{c.state} {c.last_error}')
        await reconnect(tag, c, face)
    await SITE.delete(c.id)
    await face.stop()


# ---------------------------------------------------------------- OPC UA
async def t_opcua(mode):
    face = OpcUaFace(port=0, host='127.0.0.1', points={'Bench/S1': 'BOOL', 'Bench/T': 'REAL', 'Bench/N': 'INT', 'Bench/Y': 'BOOL', 'Bench/SP': 'INT',
                                                       'Bench/Name': 'STRING'})
    await face.start()
    face.set('Bench/S1', 'BOOL', True)
    face.set('Bench/T', 'REAL', 36.5)
    face.set('Bench/N', 'INT', -3)
    face.set('Bench/Name', 'STRING', 'ok-1')
    ns = face.idx
    tags = [{'name': 'S1', 'address': f'ns={ns};s=Bench/S1', 'dtype': 'BOOL'}, {'name': 'T', 'address': f'ns={ns};s=Bench/T', 'dtype': 'REAL'},
            {'name': 'N', 'address': f'ns={ns};s=Bench/N', 'dtype': 'INT'}, {'name': 'NAME', 'address': f'ns={ns};s=Bench/Name', 'dtype': 'STRING'},
            {'name': 'Y', 'address': f'ns={ns};s=Bench/Y', 'dtype': 'BOOL', 'access': 'rw'},
            {'name': 'SP', 'address': f'ns={ns};s=Bench/SP', 'dtype': 'INT', 'access': 'rw'},
            {'name': 'GONE', 'address': f'ns={ns};s=Bench/Missing', 'dtype': 'INT'},
            {'name': 'BAD', 'address': 'ns=x;q=1', 'dtype': 'INT'}]
    tag = f'opcua({mode})'
    c = await connect(f'ua_{mode}', 'opcua', {'endpoint': f'opc.tcp://127.0.0.1:{face.port}/', 'mode': mode, 'publish_ms': 50}, tags)
    ok(f'{tag}: 坏 NodeId', 'BAD' in c.errors, c.errors)
    await check_rw(tag, c, face, {'S1': True, 'T': 36.5, 'N': -3, 'NAME': 'ok-1'}, [('Y', True), ('SP', 1234)],
                   {'Y': ('Bench/Y', 'BOOL', True), 'SP': ('Bench/SP', 'INT', 1234)})
    if mode == 'poll':
        ok(f'{tag}: 不存在的节点 → bad', await until(lambda: c.read('GONE').q == 'bad'))
    face.set('Bench/T', 'REAL', 40.25)
    ok(f'{tag}: 变化跟上', await until(lambda: _eq(c.read('T').v, 40.25)))
    if mode == 'poll':
        items = await c.drv.browse(f'ns={ns};s=Bench')
        names = {i['name'] for i in items}
        ok('opcua: 浏览', {'S1', 'T', 'Y'} <= names, names)
        top = await c.drv.browse('')
        ok('opcua: 浏览根（Objects）', any(i['name'] == 'Bench' for i in top), [i['name'] for i in top])
    await reconnect(tag, c, face)
    await SITE.delete(c.id)
    await face.stop()


# ---------------------------------------------------------------- SLMP
async def t_slmp():
    face = await SlmpFace(port=0, host='127.0.0.1').start()
    face.set('X1F', 'BOOL', True)
    face.set('D200', 'INT', -42)
    face.set('D202', 'REAL', 7.5)
    face.set('D210.3', 'BOOL', True)
    tags = [{'name': 'X', 'address': 'X1F', 'dtype': 'BOOL'}, {'name': 'D', 'address': 'D200', 'dtype': 'INT'},
            {'name': 'R', 'address': 'D202', 'dtype': 'REAL'}, {'name': 'DB', 'address': 'D210.3', 'dtype': 'BOOL'},
            {'name': 'M', 'address': 'M100', 'dtype': 'BOOL', 'access': 'rw'}, {'name': 'WB', 'address': 'D220.5', 'dtype': 'BOOL', 'access': 'rw'},
            {'name': 'DI', 'address': 'D300', 'dtype': 'DINT', 'access': 'rw'}, {'name': 'BAD', 'address': 'M5', 'dtype': 'INT'}]
    c = await connect('slmp', 'slmp', {'host': '127.0.0.1', 'port': face.port}, tags)
    ok('slmp: 坏地址（位软元件配 INT）', 'BAD' in c.errors, c.errors)
    face.set('D220', 'INT', 0b1)
    await check_rw('slmp', c, face, {'X': True, 'D': -42, 'R': 7.5, 'DB': True}, [('M', True), ('WB', True), ('DI', -70000)],
                   {'M': ('M100', 'BOOL', True), 'WB': ('D220.5', 'BOOL', True), 'DI': ('D300', 'DINT', -70000)})
    ok('slmp: 字的位读-改-写不动别的位', face.get('D220.0', 'BOOL') is True)
    await reconnect('slmp', c, face)
    await SITE.delete('slmp')
    await face.stop()


# ---------------------------------------------------------------- FINS
async def t_fins(transport):
    face = await FinsFace(port=0, host='127.0.0.1', udp=True).start()
    face.set('D100', 'INT', -9)
    face.set('D102', 'REAL', 2.5)
    face.set('CIO20.07', 'BOOL', True)
    face.set('H5', 'DINT', 123456)
    tags = [{'name': 'D', 'address': 'D100', 'dtype': 'INT'}, {'name': 'R', 'address': 'D102', 'dtype': 'REAL'},
            {'name': 'C', 'address': 'CIO20.07', 'dtype': 'BOOL'}, {'name': 'H', 'address': 'H5', 'dtype': 'DINT'},
            {'name': 'B', 'address': 'D110.05', 'dtype': 'BOOL', 'access': 'rw'}, {'name': 'W', 'address': 'W10', 'dtype': 'INT', 'access': 'rw'},
            {'name': 'BAD', 'address': 'D1.16', 'dtype': 'BOOL'}]
    tag = f'fins({transport})'
    c = await connect(f'fins_{transport}', 'fins', {'host': '127.0.0.1', 'port': face.port, 'transport': transport}, tags)
    ok(f'{tag}: 坏地址', 'BAD' in c.errors, c.errors)
    await check_rw(tag, c, face, {'D': -9, 'R': 2.5, 'C': True, 'H': 123456}, [('B', True), ('W', -300)],
                   {'B': ('D110.05', 'BOOL', True), 'W': ('W10', 'INT', -300)})
    if transport == 'udp':
        face.fault['drop'] = True
        ok(f'{tag}: 不回话 → offline', await until(lambda: c.state in ('offline', 'connecting'), 5), c.state)
        face.fault['drop'] = False
        ok(f'{tag}: 恢复', await until(lambda: c.state in ('online', 'degraded'), 8), f'{c.state} {c.last_error}')
    else:
        await reconnect(tag, c, face)
    await SITE.delete(c.id)
    await face.stop()


# ---------------------------------------------------------------- HTTP
async def t_http():
    face = await HttpFace(port=0, host='127.0.0.1').start()
    face.doc = {'temp': 21.5, 'result': {'ok': True}, 'items': [{'code': 'A1'}]}
    tags = [{'name': 'T', 'address': 'temp', 'dtype': 'REAL'}, {'name': 'OK', 'address': 'result.ok', 'dtype': 'BOOL'},
            {'name': 'CODE', 'address': 'items[0].code', 'dtype': 'STRING'}, {'name': 'MISS', 'address': 'nope.x', 'dtype': 'INT'},
            {'name': 'SP', 'address': 'set.sp', 'dtype': 'REAL', 'access': 'w'}]
    c = await connect('http', 'http', {'url': f'http://127.0.0.1:{face.port}/values', 'poll_ms': 100}, tags)
    await check_rw('http', c, face, {'T': 21.5, 'OK': True, 'CODE': 'A1'}, [('SP', 9.5)], {'SP': ('set.sp', 'REAL', 9.5)})
    ok('http: 缺的路径 → bad', c.read('MISS').q == 'bad')
    c2 = await connect('http2', 'http', {'url': f'http://127.0.0.1:{face.port}/wrong'}, tags[:1], access='ro')
    ok('http: 404 → 连不上', c2.state not in ('online', 'degraded') and '404' in c2.last_error, f'{c2.state} {c2.last_error}')
    await SITE.delete('http2')
    await SITE.delete('http')
    await face.stop()


# ---------------------------------------------------------------- 串口文本
async def t_serial():
    face = await SerialTextFace(port=0, host='127.0.0.1').start()
    face.responders['W'] = lambda: 'ST,GS,+0012.35kg'
    tags = [{'name': 'CODE', 'address': r'CODE:(\w+)', 'dtype': 'STRING'}, {'name': 'KG', 'address': r'W => ST,GS,([+-]?[\d.]+)', 'dtype': 'REAL'},
            {'name': 'SPEED', 'address': 'SET speed={v}', 'dtype': 'INT', 'access': 'w'}, {'name': 'BAD', 'address': r'X => (', 'dtype': 'INT'}]
    c = await connect('ser', 'serial_text', {'host': '127.0.0.1', 'port': face.port, 'poll_ms': 100, 'timeout_ms': 1000}, tags)
    ok('serial_text: 坏正则', 'BAD' in c.errors, c.errors)
    ok('serial_text: 问答取值', await until(lambda: _eq(c.read('KG').v, 12.35)), vals(c))
    await asyncio.sleep(0.2)
    face.push('CODE:SN000123')
    ok('serial_text: 主动上报', await until(lambda: c.read('CODE').v == 'SN000123'), vals(c))
    r = await c.write_now([('SPEED', 15)])
    ok('serial_text: 写命令', r == {'SPEED': ''} and face.values.get('speed') == '15', (r, face.values))
    await SITE.delete('ser')
    await face.stop()


# ---------------------------------------------------------------- MQTT
async def t_mqtt():
    face = await MqttFace(port=0, host='127.0.0.1').start()
    face.set('line1/temp', 'REAL', 21.5)
    face.set('gw/data', 'JSON', {'values': [1, 2, 3], 'motor': {'run': True}})
    await asyncio.sleep(0.3)
    tags = [{'name': 'T', 'address': 'line1/temp', 'dtype': 'REAL'}, {'name': 'RUN', 'address': 'gw/data#motor.run', 'dtype': 'BOOL'},
            {'name': 'V2', 'address': 'gw/data#values[2]', 'dtype': 'INT'}, {'name': 'CMD', 'address': 'line1/cmd', 'dtype': 'INT', 'access': 'rw'},
            {'name': 'BAD', 'address': 'line1/+', 'dtype': 'INT'}]
    c = await connect('mqtt', 'mqtt', {'host': '127.0.0.1', 'port': face.port}, tags)
    ok('mqtt: 通配符地址拒绝', 'BAD' in c.errors, c.errors)
    ok('mqtt: 保留消息读到初值', await until(lambda: _eq(c.read('T').v, 21.5) and c.read('RUN').v is True and c.read('V2').v == 3, 5),
       f'{vals(c)} {c.state} {c.last_error}')
    face.set('line1/temp', 'REAL', 22.0)
    ok('mqtt: 推送', await until(lambda: _eq(c.read('T').v, 22.0)))
    r = await c.write_now([('CMD', 5)])
    ok('mqtt: 写 = 发布到 /set', r == {'CMD': ''} and await until(lambda: face.values.get('line1/cmd') == 5), (r, face.values))
    ok('mqtt: 设备回显', await until(lambda: c.read('CMD').v == 5))
    await asyncio.sleep(0.5)
    ok('mqtt: 连接期间不判陈旧', c.read('T').q == 'good')
    await reconnect('mqtt', c, face)
    ok('mqtt: 重连后重新订阅', await until(lambda: _eq(c.read('T').v, 22.0) and c.read('T').q == 'good'))
    await face.stop()
    ok('mqtt: Broker 停了 → offline', await until(lambda: c.state in ('offline', 'connecting'), 8), c.state)
    await SITE.delete('mqtt')


async def main():
    registry.ensure()
    ok('注册表: 内置驱动都加载了', set(registry.BUILTIN) <= set(registry.REGISTRY), (sorted(registry.REGISTRY), registry.PROBLEMS))
    cat = {d['type']: d for d in registry.catalog()}
    ok('注册表: mem 默认隐藏', cat['mem']['hidden'] and not cat['s7']['hidden'])
    ok('注册表: Schema 带通用项', 'poll_ms' in cat['s7']['schema']['properties'] and cat['opcua']['schema']['properties']['password'].get('x-secret'))
    for fn in (t_s7, lambda: t_modbus(), lambda: t_modbus(rtu=True), lambda: t_modbus(swap=True), lambda: t_opcua('poll'), lambda: t_opcua('subscribe'),
               t_slmp, lambda: t_fins('udp'), lambda: t_fins('tcp'), t_http, t_serial, t_mqtt):
        try:
            await asyncio.wait_for(fn(), 90)
        except Exception as e:                               # noqa: BLE001
            import traceback
            traceback.print_exc()
            ok(f'异常 {getattr(fn, "__name__", "")}', False, f'{type(e).__name__}: {e}')
    await SITE.stop()


asyncio.run(main())
bad = [r for r in R if not r[1]]
print(f'\n{len(R) - len(bad)}/{len(R)} passed')
sys.exit(1 if bad else 0)
