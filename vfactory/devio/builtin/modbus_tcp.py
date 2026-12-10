"""Modbus 驱动：TCP（modbus_tcp）与 RTU（modbus_rtu：真串口 COM3 / /dev/ttyUSB0，或 RTU 成帧走 TCP 的串口服务器）。

地址：CO 线圈 / DI 离散输入 / IR 输入寄存器 / HR 保持寄存器 + 协议地址（从 0 起）；可带站号 @n（HR10@2），不带用连接的 unit。
32 位类型（DINT / UDINT / DWORD / REAL）占两个寄存器，默认高字在前（ABCD），word_swap 打开为低字在前（CDAB）——各厂家习惯不同，以设备手册为准。
DI / IR 是只读区，写的点要放在 CO / HR。
"""
from __future__ import annotations

from ...i18n import _tr
from ...plc.drivers.modbus import WIDE, decode, encode, parse_addr
from ..driver import Driver
from ..registry import register
from ._util import HOST, merge_spans, port


def split_unit(addr):
    a = str(addr or '').strip()
    if '@' in a:
        a, _, u = a.partition('@')
        return a.strip(), int(u)
    return a, None


class ModbusTcpDriver(Driver):
    type = 'modbus_tcp'
    label = 'Modbus TCP'
    DEFAULT_PORT = 502
    CAPS = {'read', 'write', 'trace'}
    RTU = False
    CONFIG_SCHEMA = {'type': 'object', 'required': ['host'], 'properties': {
        'host': HOST, 'port': port(502),
        'unit': {'type': 'integer', 'title': '站号（Unit ID）', 'default': 1, 'minimum': 0, 'maximum': 255},
        'word_swap': {'type': 'boolean', 'title': '32 位值低字在前（CDAB）', 'default': False}}}
    ADDRESS_HELP = 'CO0 线圈、DI0 离散输入、IR0 输入寄存器、HR0 保持寄存器；协议地址从 0 起；站号后缀 HR10@2'

    @classmethod
    def check_address(cls, address, dtype):
        try:
            a, u = split_unit(address)
            area, n = parse_addr(a)
        except ValueError as e:
            return str(e)
        if area in ('CO', 'DI') and dtype != 'BOOL':
            return _tr('{a} 是位区，类型要用 BOOL', a=address)
        if area in ('HR', 'IR') and dtype in ('STRING',):
            return _tr('寄存器不支持 STRING')
        return ''

    def _client(self):
        from pymodbus import FramerType
        from pymodbus.client import AsyncModbusTcpClient
        host, p = self.host_port(502)
        return AsyncModbusTcpClient(host, port=p, timeout=self.timeout(), retries=0, framer=FramerType.RTU if self.RTU else FramerType.SOCKET,
                                    **self._trace_kw())

    def _trace_kw(self):
        def tp(sending, data):
            self.tr('tx' if sending else 'rx', bytes(data))
            return data
        return {'trace_packet': tp}

    async def open(self):
        try:
            self.client = self._client()
        except TypeError:                            # 旧版 pymodbus 没有 trace_packet
            self._trace_kw = lambda: {}
            self.client = self._client()
        if not await self.client.connect():
            raise ConnectionError(_tr('连不上设备（检查地址、端口、网线）'))

    async def close(self):
        c = getattr(self, 'client', None)
        if c is not None:
            c.close()
        self.client = None

    async def define(self, tags):
        errs = await super().define(tags)
        unit0 = int(self.config.get('unit') if self.config.get('unit') not in (None, '') else 1)
        self.addr = {}
        items = []
        for t in tags:
            if t.name in errs:
                continue
            a, u = split_unit(t.address)
            area, n = parse_addr(a)
            u = unit0 if u is None else u
            w = 1 if area in ('CO', 'DI') else (2 if t.dtype in WIDE else 1)
            self.addr[t.name] = (u, area, n, w)
            if t.readable:
                items.append(((u, area), n, w, t.name))
        self.spans = merge_spans(items, gap=8, maxlen=120)
        self.swap = bool(self.config.get('word_swap'))
        return errs

    async def poll(self):
        c, out = self.client, []
        for (u, area), s, n, names in self.spans:
            if area == 'CO':
                r = await c.read_coils(s, count=n, slave=u)
            elif area == 'DI':
                r = await c.read_discrete_inputs(s, count=n, slave=u)
            elif area == 'HR':
                r = await c.read_holding_registers(s, count=n, slave=u)
            else:
                r = await c.read_input_registers(s, count=n, slave=u)
            if isinstance(r, Exception):             # pymodbus 把"没应答"当成返回值（ModbusIOException）：按掉线处理
                raise ConnectionError(_tr('设备没有应答：{e}', e=r))
            if r.isError():
                code = getattr(r, 'exception_code', 0)
                for name in names:
                    out.append((name, None, 'bad', None))
                self.sink.log('error', _tr('读 {area}{s}@{u} 失败：异常码 {c}（02 = 地址不存在）', area=area, s=s, u=u, c=code))
                continue
            data = r.bits if area in ('CO', 'DI') else r.registers
            for name in names:
                _, _, a, w = self.addr[name]
                if area in ('CO', 'DI'):
                    out.append((name, bool(data[a - s]), 'good', None))
                else:
                    regs = list(data[a - s:a - s + w])
                    if self.swap and w == 2:
                        regs = [regs[1], regs[0]]
                    out.append((name, decode(self.tags[name].dtype, regs), 'good', None))
        return out

    async def write(self, items):
        c, errs = self.client, {}
        for name, v in items:
            u, area, a, w = self.addr[name]
            t = self.tags[name]
            if area in ('DI', 'IR'):
                errs[name] = _tr('{area} 是只读区，不能写', area=area)
                continue
            if area == 'CO':
                r = await c.write_coil(a, bool(v), slave=u)
            else:
                regs = encode(t.dtype, v)
                if self.swap and len(regs) == 2:
                    regs = [regs[1], regs[0]]
                r = await (c.write_register(a, regs[0], slave=u) if len(regs) == 1 else c.write_registers(a, regs, slave=u))
            if isinstance(r, Exception):
                raise ConnectionError(_tr('设备没有应答：{e}', e=r))
            if r.isError():
                errs[name] = _tr('写入被拒：异常码 {c}', c=getattr(r, 'exception_code', '?'))
        return errs


class ModbusRtuDriver(ModbusTcpDriver):
    type = 'modbus_rtu'
    label = 'Modbus RTU（串口 / 串口服务器）'
    RTU = True
    CONFIG_SCHEMA = {'type': 'object', 'properties': {
        'device': {'type': 'string', 'title': '串口', 'description': 'COM3、/dev/ttyUSB0；用串口服务器时留空，填下面的地址和端口', 'x-order': 0},
        'host': {'type': 'string', 'title': '串口服务器地址（RTU over TCP）', 'x-order': 1}, 'port': port(4001),
        'unit': {'type': 'integer', 'title': '站号', 'default': 1, 'minimum': 1, 'maximum': 247},
        'baudrate': {'type': 'integer', 'title': '波特率', 'default': 9600, 'enum': [1200, 2400, 4800, 9600, 19200, 38400, 57600, 115200]},
        'parity': {'type': 'string', 'title': '校验', 'default': 'N', 'enum': ['N', 'E', 'O']},
        'stopbits': {'type': 'integer', 'title': '停止位', 'default': 1, 'enum': [1, 2]},
        'bytesize': {'type': 'integer', 'title': '数据位', 'default': 8, 'enum': [7, 8]},
        'word_swap': {'type': 'boolean', 'title': '32 位值低字在前（CDAB）', 'default': False}}}

    def _client(self):
        dev = str(self.config.get('device') or '').strip()
        if not dev:
            return super()._client()
        from pymodbus import FramerType
        from pymodbus.client import AsyncModbusSerialClient
        c = self.config
        return AsyncModbusSerialClient(dev, framer=FramerType.RTU, baudrate=int(c.get('baudrate') or 9600), parity=str(c.get('parity') or 'N'),
                                       stopbits=int(c.get('stopbits') or 1), bytesize=int(c.get('bytesize') or 8), timeout=self.timeout(), retries=0,
                                       **self._trace_kw())


register(ModbusTcpDriver, 'builtin')
register(ModbusRtuDriver, 'builtin')
