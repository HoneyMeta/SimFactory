"""Modbus 从站面孔（pymodbus）：TCP；rtu=True 时用 RTU 成帧走 TCP（串口服务器 / 串口转以太网的常见做法）。

地址：CO / DI / IR / HR + 协议地址（从 0 起），可带站号后缀 @n（HR10@2）；不带时站号 1。
32 位类型两个寄存器，默认高字在前（ABCD），word_swap=True 低字在前（CDAB）。非法地址回异常码 02。
"""
from __future__ import annotations

import asyncio
import struct

from pymodbus.datastore import ModbusSequentialDataBlock, ModbusServerContext, ModbusSlaveContext

from ...plc.drivers.modbus import FC, WIDE, decode, encode, parse_addr
from .base import Face, FaultProxy, free_port

SIZE = 4096


def split_unit(addr):
    a = str(addr or '').strip()
    if '@' in a:
        a, _, u = a.partition('@')
        return a.strip(), int(u)
    return a, None


def swap(regs, on):
    return [regs[1], regs[0]] if on and len(regs) == 2 else regs


class _Block(ModbusSequentialDataBlock):
    face = None

    def setValues(self, address, values):            # noqa: N802 pymodbus 的方法名
        super().setValues(address, values)
        f = self.face
        if f is not None and not f._internal:
            f.wrote(address)


class ModbusFace(Face):
    proto = 'modbus_tcp'

    def __init__(self, port=502, units=(1,), rtu=False, word_swap=False, **kw):
        super().__init__(port=port, **kw)
        self.rtu = rtu
        self.proto = 'modbus_rtu' if rtu else 'modbus_tcp'
        self.word_swap = bool(word_swap)
        self._internal = False
        self.units = {}
        for u in units or (1,):
            self.units[int(u)] = self._slave()
        single = len(self.units) == 1
        self.context = ModbusServerContext(slaves=next(iter(self.units.values())) if single else self.units, single=single)
        self.server = None
        self.task = None

    def _slave(self):
        def z():
            b = _Block(0, [0] * SIZE)
            b.face = self
            return b
        return ModbusSlaveContext(di=z(), co=z(), hr=z(), ir=z())

    def _ctx(self, unit):
        if unit is None:
            return next(iter(self.units.values()))
        s = self.units.get(unit)
        if s is None:
            s = self.units[unit] = self._slave()
            self.context = ModbusServerContext(slaves=self.units, single=False)
            if self.server is not None:
                self.server.context = self.context
        return s

    def get(self, addr, dtype='BOOL'):
        a, unit = split_unit(addr)
        area, n = parse_addr(a)
        t = dtype.upper()
        s = self._ctx(unit)
        if area in ('CO', 'DI'):
            return bool(s.getValues(FC[area], n, 1)[0])
        w = 2 if t in WIDE else 1
        return decode(t, swap(list(s.getValues(FC[area], n, w)), self.word_swap))

    def set(self, addr, dtype, value):
        a, unit = split_unit(addr)
        area, n = parse_addr(a)
        t = dtype.upper()
        s = self._ctx(unit)
        self._internal = True
        try:
            if area in ('CO', 'DI'):
                s.setValues(FC[area], n, [bool(value)])
            else:
                s.setValues(FC[area], n, swap(encode(t, value), self.word_swap))
        finally:
            self._internal = False

    async def start(self):
        from pymodbus import FramerType
        from pymodbus.server import ModbusTcpServer
        if not self.port:
            self.port = free_port(self.host)
        self.backend_port = free_port()                  # pymodbus 听内部端口，对外是带故障钩子的透传代理
        self.server = ModbusTcpServer(context=self.context, address=('127.0.0.1', self.backend_port),
                                      framer=FramerType.RTU if self.rtu else FramerType.SOCKET)
        self.task = asyncio.get_running_loop().create_task(self.server.serve_forever())
        for _ in range(50):
            await asyncio.sleep(0.02)
            if getattr(self.server, 'transport', None) is not None:
                break
        self.proxy = await FaultProxy(self, self.backend_port).start()
        return self

    async def stop(self):
        if getattr(self, 'proxy', None) is not None:
            await self.proxy.stop()
            self.proxy = None
        if self.server is not None:
            try:
                await self.server.shutdown()
            except Exception:                        # noqa: BLE001
                pass
        if self.task is not None:
            self.task.cancel()
        self.server = None

    def kick(self):
        if getattr(self, 'proxy', None) is not None:
            self.proxy.kick()

    @property
    def clients(self):
        p = getattr(self, 'proxy', None)
        return p.clients if p is not None else 0


__all__ = ['ModbusFace', 'split_unit', 'struct']
