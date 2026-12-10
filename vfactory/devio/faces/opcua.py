"""OPC UA 服务端面孔（asyncua）。点位地址就是 NodeId（ns=2;s=Bench/S1），也可以只写 s 部分（Bench/S1）。

值放在 self.vals；后台任务每 50 ms 把变了的值写进地址空间，并把客户端写进来的值读回（客户端写 → face.wrote）。
"""
from __future__ import annotations

import asyncio

from asyncua import Server, ua

from .base import Face, FaultProxy, free_port

VT = {'BOOL': ua.VariantType.Boolean, 'SINT': ua.VariantType.SByte, 'INT': ua.VariantType.Int16, 'DINT': ua.VariantType.Int32,
      'USINT': ua.VariantType.Byte, 'UINT': ua.VariantType.UInt16, 'UDINT': ua.VariantType.UInt32, 'BYTE': ua.VariantType.Byte,
      'WORD': ua.VariantType.UInt16, 'DWORD': ua.VariantType.UInt32, 'REAL': ua.VariantType.Float, 'LREAL': ua.VariantType.Double,
      'STRING': ua.VariantType.String}


def cast(t, v):
    t = t.upper()
    if t == 'BOOL':
        return bool(v)
    if t in ('REAL', 'LREAL'):
        return float(v or 0)
    if t == 'STRING':
        return '' if v is None else str(v)
    return int(v or 0)


def sid(addr):
    a = str(addr or '').strip()
    if a.startswith('ns='):
        return a.split(';s=', 1)[1] if ';s=' in a else a
    return a


class OpcUaFace(Face):
    proto = 'opcua'
    URI = 'urn:simfactory:devio:face'

    def __init__(self, port=4840, points=None, name='SimFactory bench', **kw):
        super().__init__(port=port, **kw)
        self.points = dict(points or {})          # 地址 → 类型（start 之前登记；之后 set 新地址会补建节点）
        self.vals: dict = {}
        self.name = name
        self.server = None
        self.nodes: dict = {}
        self.idx = 2
        self._dirty: set = set()
        self._seen: dict = {}
        self.task = None

    def declare(self, addr, dtype):
        self.points[sid(addr)] = dtype.upper()

    def get(self, addr, dtype='BOOL'):
        return self.vals.get(sid(addr), cast(dtype, 0))

    def set(self, addr, dtype, value):
        k = sid(addr)
        self.points.setdefault(k, dtype.upper())
        v = cast(self.points[k], value)
        if self.vals.get(k) != v:
            self.vals[k] = v
            self._dirty.add(k)

    async def start(self):
        if not self.port:
            self.port = free_port(self.host)
        self.backend_port = free_port()                  # asyncua 听内部端口，对外是带故障钩子的透传代理
        s = self.server = Server()
        await s.init()
        s.set_endpoint(f'opc.tcp://127.0.0.1:{self.backend_port}/')
        s.set_server_name(self.name)
        s.set_security_policy([ua.SecurityPolicyType.NoSecurity])
        self.idx = await s.register_namespace(self.URI)
        self.folder = await s.nodes.objects.add_folder(ua.NodeId('Bench', self.idx), 'Bench')
        for k, t in list(self.points.items()):
            await self._node(k, t)
        await s.start()
        self.task = asyncio.get_running_loop().create_task(self._sync())
        self.proxy = await FaultProxy(self, self.backend_port).start()
        return self

    def kick(self):
        if getattr(self, 'proxy', None) is not None:
            self.proxy.kick()

    async def _node(self, k, t):
        if k in self.nodes:
            return self.nodes[k]
        v = self.vals.setdefault(k, cast(t, 0))
        n = await self.folder.add_variable(ua.NodeId(k, self.idx), k.split('/')[-1], ua.Variant(v, VT.get(t, ua.VariantType.String)))
        await n.set_writable()
        self.nodes[k] = n
        self._seen[k] = v
        return n

    async def _sync(self):
        s = self.server
        aspace = s.iserver.aspace
        while True:
            await asyncio.sleep(0.05)
            try:
                for k, t in list(self.points.items()):
                    if k not in self.nodes:
                        await self._node(k, t)
                for k in list(self._dirty):
                    self._dirty.discard(k)
                    t = self.points.get(k, 'REAL')
                    await s.write_attribute_value(self.nodes[k].nodeid, ua.DataValue(ua.Variant(self.vals[k], VT.get(t, ua.VariantType.String))))
                    self._seen[k] = self.vals[k]
                for k, n in self.nodes.items():
                    dv = aspace.read_attribute_value(n.nodeid, ua.AttributeIds.Value)
                    v = dv.Value.Value if dv is not None and dv.Value is not None else None
                    if v is not None and v != self._seen.get(k) and k not in self._dirty:
                        self._seen[k] = v
                        self.vals[k] = v
                        self.wrote(k)
            except asyncio.CancelledError:
                raise
            except Exception:                        # noqa: BLE001
                pass

    async def stop(self):
        if getattr(self, 'proxy', None) is not None:
            await self.proxy.stop()
            self.proxy = None
        if self.task is not None:
            self.task.cancel()
        if self.server is not None:
            try:
                await self.server.stop()
            except Exception:                        # noqa: BLE001
                pass
            self.server = None

    @property
    def clients(self):
        p = getattr(self, 'proxy', None)
        return p.clients if p is not None else 0
