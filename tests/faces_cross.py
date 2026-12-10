"""协议服务端面孔的交叉验证：用独立的客户端实现（python-snap7、pymodbus、asyncua、pymcprotocol）读写我们的面孔；
FINS 没有可放心依赖的独立实现，用按公开手册写的字节向量。自己起临时端口，不连任何线上服务。

    python tests/faces_cross.py
"""
import asyncio
import json
import os
import socket
import struct
import sys
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import i18n_pin  # noqa: E402,F401  (asserts Chinese texts: VF_LANG=zh-CN unless VF_TEST_LANG is set; see tests/i18n_pin.py)
from vfactory.devio.faces.fins import FinsFace          # noqa: E402
from vfactory.devio.faces.http import HttpFace          # noqa: E402
from vfactory.devio.faces.modbus import ModbusFace      # noqa: E402
from vfactory.devio.faces.opcua import OpcUaFace        # noqa: E402
from vfactory.devio.faces.s7 import S7Face, S7Memory    # noqa: E402
from vfactory.devio.faces.serialtext import SerialTextFace   # noqa: E402
from vfactory.devio.faces.slmp import SlmpFace          # noqa: E402

R = []


def ok(name, cond, info=''):
    R.append((name, bool(cond), info))
    print(('PASS ' if cond else 'FAIL ') + name + (f'  {info}' if info and not cond else ''))


def free_port():
    s = socket.socket()
    s.bind(('127.0.0.1', 0))
    p = s.getsockname()[1]
    s.close()
    return p


async def t_s7():
    import snap7
    from snap7.type import Area
    face = await S7Face(S7Memory(dbs=[100]), port=free_port(), host='127.0.0.1').start()
    c = snap7.client.Client()

    def work():
        c.connect('127.0.0.1', 0, 1, face.port)
        out = {}
        c.db_write(100, 0, bytearray([1, 2, 3, 4]))
        out['db'] = bytes(c.db_read(100, 0, 4))
        face.set('MW10', 'INT', -2)
        out['mw'] = bytes(c.read_area(Area.MK, 0, 10, 2))
        c.write_area(Area.PA, 0, 0, bytearray([0b101]))
        face.set('DB100.DBD8', 'REAL', 12.5)
        out['real'] = struct.unpack('>f', bytes(c.db_read(100, 8, 4)))[0]
        try:
            c.db_read(999, 0, 2)
            out['nodb'] = 'no error'
        except Exception as e:                       # noqa: BLE001
            out['nodb'] = str(e)
        c.disconnect()
        return out
    out = await asyncio.to_thread(work)
    ok('s7/snap7 db_write+db_read', out['db'] == b'\x01\x02\x03\x04', out['db'])
    ok('s7/face sees client write', face.get('DB100.DBB1', 'BYTE') == 2)
    ok('s7/snap7 read MW (INT -2)', out['mw'] == b'\xff\xfe', out['mw'])
    ok('s7/snap7 write QB0 → bits', face.get('Q0.0') is True and face.get('Q0.1') is False and face.get('Q0.2') is True)
    ok('s7/snap7 read REAL', abs(out['real'] - 12.5) < 1e-6, out['real'])
    ok('s7/missing DB is an error', out['nodb'] != 'no error', out['nodb'])
    # 我们自己的客户端（plc/drivers/s7.py）也对一遍：位写、多项读
    from vfactory.plc.drivers.s7 import S7Client
    cl = S7Client('127.0.0.1', face.port, 0, 1)
    await cl.connect()
    await cl.write_multi([(0x84, 100, 20, 3, b'\x01'), (0x83, 0, 30, None, b'\x12\x34')])
    r = await cl.read_multi([(0x84, 100, 20, 1), (0x83, 0, 30, 2)])
    await cl.close()
    ok('s7/own client bit write + multi read', r[0] == b'\x08' and r[1] == b'\x12\x34' and face.get('DB100.DBX20.3') is True, r)
    await face.stop()


async def t_modbus():
    from pymodbus.client import AsyncModbusTcpClient
    from pymodbus import FramerType
    for rtu in (False, True):
        face = await ModbusFace(port=free_port(), host='127.0.0.1', rtu=rtu).start()
        tag = 'rtu' if rtu else 'tcp'
        c = AsyncModbusTcpClient('127.0.0.1', port=face.port, framer=FramerType.RTU if rtu else FramerType.SOCKET, timeout=2, retries=0)
        await c.connect()
        r = await c.write_coils(3, [True, False, True], slave=1)
        ok(f'modbus-{tag}/write_coils', not r.isError() and face.get('CO3') and not face.get('CO4') and face.get('CO5'))
        r = await c.read_coils(3, count=3, slave=1)
        ok(f'modbus-{tag}/read_coils', list(r.bits[:3]) == [True, False, True], r)
        await c.write_registers(10, [7, 65535], slave=1)
        ok(f'modbus-{tag}/write_registers', face.get('HR10', 'INT') == 7 and face.get('HR11', 'INT') == -1)
        face.set('IR4', 'REAL', 3.5)
        face.set('DI2', 'BOOL', True)
        r = await c.read_input_registers(4, count=2, slave=1)
        ok(f'modbus-{tag}/read IR float ABCD', struct.unpack('>f', struct.pack('>HH', *r.registers))[0] == 3.5, r.registers)
        r = await c.read_discrete_inputs(0, count=4, slave=1)
        ok(f'modbus-{tag}/read DI', list(r.bits[:4]) == [False, False, True, False])
        r = await c.read_holding_registers(5000, count=2, slave=1)
        ok(f'modbus-{tag}/illegal address → exception 02', r.isError() and getattr(r, 'exception_code', 0) == 2, r)
        ok(f'modbus-{tag}/write counter', face.writes >= 2, face.writes)
        c.close()
        await face.stop()


async def t_opcua():
    from asyncua import Client, ua
    face = await OpcUaFace(port=free_port(), host='127.0.0.1', points={'Bench/S1': 'BOOL', 'Bench/T': 'REAL'}).start()
    face.set('Bench/S1', 'BOOL', True)
    await asyncio.sleep(0.2)
    c = Client(f'opc.tcp://127.0.0.1:{face.port}/')
    await c.connect()
    v = await c.get_node(f'ns={face.idx};s=Bench/S1').read_value()
    ok('opcua/client reads face value', v is True, v)
    await c.get_node(f'ns={face.idx};s=Bench/T').write_value(ua.DataValue(ua.Variant(4.25, ua.VariantType.Float)))
    await asyncio.sleep(0.25)
    ok('opcua/face sees client write', abs((face.get('Bench/T', 'REAL') or 0) - 4.25) < 1e-6 and face.writes >= 1, (face.get('Bench/T'), face.writes))
    await c.disconnect()
    await face.stop()


async def t_slmp():
    import pymcprotocol
    face = await SlmpFace(port=free_port(), host='127.0.0.1').start()

    def work():
        c = pymcprotocol.Type3E(plctype='Q')
        c.connect('127.0.0.1', face.port)
        out = {}
        c.batchwrite_wordunits(headdevice='D100', values=[1, 2, 3])
        out['d'] = c.batchread_wordunits(headdevice='D100', readsize=3)
        c.batchwrite_bitunits(headdevice='M10', values=[1, 0, 1])
        out['m'] = c.batchread_bitunits(headdevice='M10', readsize=3)
        face.set('X1F', 'BOOL', True)
        out['x'] = c.batchread_bitunits(headdevice='X1E', readsize=2)
        face.set('D200', 'DINT', 70000)
        out['dd'] = c.batchread_wordunits(headdevice='D200', readsize=2)
        c.close()
        return out
    out = await asyncio.to_thread(work)
    ok('slmp/pymcprotocol word write+read', out['d'] == [1, 2, 3], out['d'])
    ok('slmp/face sees word write', face.get('D101', 'INT') == 2)
    ok('slmp/pymcprotocol bit write+read', out['m'] == [1, 0, 1], out['m'])
    ok('slmp/face sees bit write', face.get('M12') is True and face.get('M11') is False)
    ok('slmp/X hex numbering', out['x'] == [0, 1], out['x'])
    ok('slmp/32-bit low word first', out['dd'] == [70000 & 0xFFFF, 70000 >> 16], out['dd'])
    await face.stop()


async def t_fins():
    face = await FinsFace(port=free_port(), host='127.0.0.1').start()
    face.set('D100', 'INT', 0x1234)
    face.set('D101', 'INT', 0x00FF)
    r, w = await asyncio.open_connection('127.0.0.1', face.port)
    # 手册：FINS/TCP 节点地址请求 = 'FINS' 长度 12 命令 0 错误 0 客户端节点 0
    w.write(bytes.fromhex('46494E53 0000000C 00000000 00000000 00000000'.replace(' ', '')))
    await w.drain()
    resp = await r.readexactly(24)
    ok('fins/handshake response', resp[:4] == b'FINS' and struct.unpack('>I', resp[8:12])[0] == 1 and resp[16:20] != b'\x00\x00\x00\x00', resp.hex())
    client, server = resp[19], resp[23]
    # 内存区读：ICF 80 RSV 00 GCT 02 DNA 00 DA1 server DA2 00 SNA 00 SA1 client SA2 00 SID 01 | 01 01 | 82 0064 00 0002
    fins = bytes([0x80, 0, 2, 0, server, 0, 0, client, 0, 1, 0x01, 0x01, 0x82, 0x00, 0x64, 0x00, 0x00, 0x02])
    w.write(b'FINS' + struct.pack('>III', 8 + len(fins), 2, 0) + fins)
    await w.drain()
    hdr = await r.readexactly(16)
    body = await r.readexactly(struct.unpack('>I', hdr[4:8])[0] - 8)
    ok('fins/read D100..D101', body[0] == 0xC0 and body[10:12] == b'\x01\x01' and body[12:14] == b'\x00\x00' and body[14:18] == bytes.fromhex('123400FF'), body.hex())
    # 位写 D100.00 = 0（02 区，位 00，1 个）
    fins = bytes([0x80, 0, 2, 0, server, 0, 0, client, 0, 2, 0x01, 0x02, 0x02, 0x00, 0x64, 0x00, 0x00, 0x01, 0x01])
    w.write(b'FINS' + struct.pack('>III', 8 + len(fins), 2, 0) + fins)
    await w.drain()
    hdr = await r.readexactly(16)
    body = await r.readexactly(struct.unpack('>I', hdr[4:8])[0] - 8)
    ok('fins/bit write D100.00', body[12:14] == b'\x00\x00' and face.get('D100', 'INT') == 0x1235, (body.hex(), hex(face.get('D100', 'INT'))))
    # 越界 → 1103
    fins = bytes([0x80, 0, 2, 0, server, 0, 0, client, 0, 3, 0x01, 0x01, 0x82, 0xFF, 0xFF, 0x00, 0x00, 0x10])
    w.write(b'FINS' + struct.pack('>III', 8 + len(fins), 2, 0) + fins)
    await w.drain()
    hdr = await r.readexactly(16)
    body = await r.readexactly(struct.unpack('>I', hdr[4:8])[0] - 8)
    ok('fins/out of range → end code 1103', body[12:14] == b'\x11\x03', body.hex())
    w.close()
    # UDP：同一帧不带 FINS/TCP 头
    loop = asyncio.get_running_loop()
    fut = loop.create_future()

    class P(asyncio.DatagramProtocol):
        def datagram_received(self, data, addr):
            if not fut.done():
                fut.set_result(data)
    tr, _ = await loop.create_datagram_endpoint(P, remote_addr=('127.0.0.1', face.port))
    tr.sendto(bytes([0x80, 0, 2, 0, 1, 0, 0, 9, 0, 4, 0x01, 0x01, 0x82, 0x00, 0x65, 0x00, 0x00, 0x01]))
    data = await asyncio.wait_for(fut, 2)
    tr.close()
    ok('fins/udp read D101', data[12:16] == bytes.fromhex('000000FF'), data.hex())
    await face.stop()


async def t_http_serial():
    face = await HttpFace(port=free_port(), host='127.0.0.1').start()
    face.set('result.ok', 'BOOL', True)
    face.set('result.code', 'INT', 7)

    def work():
        d = json.loads(urllib.request.urlopen(f'http://127.0.0.1:{face.port}/values', timeout=2).read())
        req = urllib.request.Request(f'http://127.0.0.1:{face.port}/values', data=b'{"cmd.start": true}', method='POST', headers={'Content-Type': 'application/json'})
        urllib.request.urlopen(req, timeout=2).read()
        return d
    d = await asyncio.to_thread(work)
    ok('http/GET values', d == {'result': {'ok': True, 'code': 7}}, d)
    ok('http/POST write', face.get('cmd.start') is True and face.writes == 1)
    await face.stop()
    st = await SerialTextFace(port=free_port(), host='127.0.0.1').start()
    st.responders['W'] = lambda: 'ST,GS,+0012.35kg'
    r, w = await asyncio.open_connection('127.0.0.1', st.port)
    w.write(b'W\r\n')
    await w.drain()
    l1 = await asyncio.wait_for(r.readline(), 2)
    w.write(b'SET LAMP=1\r\n')
    await w.drain()
    l2 = await asyncio.wait_for(r.readline(), 2)
    await asyncio.sleep(0.05)
    st.push('CODE:SN000123')
    l3 = await asyncio.wait_for(r.readline(), 2)
    ok('serial_text/request-reply', l1 == b'ST,GS,+0012.35kg\r\n', l1)
    ok('serial_text/SET writes', l2 == b'OK\r\n' and st.get('LAMP') == '1')
    ok('serial_text/push line', l3 == b'CODE:SN000123\r\n', l3)
    w.close()
    await st.stop()


async def main():
    for t in (t_s7, t_modbus, t_opcua, t_slmp, t_fins, t_http_serial):
        try:
            await asyncio.wait_for(t(), 30)
        except Exception as e:                       # noqa: BLE001
            import traceback
            traceback.print_exc()
            ok(t.__name__ + ' crashed', False, repr(e))
    bad = [r for r in R if not r[1]]
    print(f'\n{len(R) - len(bad)}/{len(R)} passed')
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(asyncio.run(main()))
