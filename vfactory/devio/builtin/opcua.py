"""OPC UA 客户端驱动（asyncua）：S7-1500 / S7-1200（固件 4.4+）内置服务器、CODESYS、TwinCAT、倍福 / 汇川 / 禾川等带 OPC UA 的 PLC，KEPServerEX 等网关。

地址 = NodeId：ns=3;s="DB_Line"."Start"（西门子）、ns=4;s=|var|CODESYS Control Win V3 x64.Application.GVL.Start（CODESYS）、ns=2;i=1001。
两种取数方式：轮询（默认，周期读）和订阅（服务器有变化才推，点多时省带宽）。
本版只支持"无安全策略"（SecurityPolicy None）+ 匿名或用户名密码；要证书加密的现场请走适配器或边缘代理。
"""
from __future__ import annotations

import asyncio

from ...i18n import _tr
from ..driver import Driver
from ..registry import register

VT_NAMES = {'BOOL': 'Boolean', 'SINT': 'SByte', 'INT': 'Int16', 'DINT': 'Int32', 'LINT': 'Int64', 'USINT': 'Byte', 'UINT': 'UInt16', 'UDINT': 'UInt32',
            'BYTE': 'Byte', 'WORD': 'UInt16', 'DWORD': 'UInt32', 'REAL': 'Float', 'LREAL': 'Double', 'STRING': 'String', 'TIME': 'Int32'}


def _quality(dv):
    sc = getattr(dv, 'StatusCode_', None)
    if sc is None:
        sc = getattr(dv, 'StatusCode', None)
    v = getattr(sc, 'value', 0) or 0
    return 'good' if v >> 30 == 0 else ('uncertain' if v >> 30 == 1 else 'bad')


def _ts(dv):
    t = getattr(dv, 'SourceTimestamp', None)
    try:
        return t.timestamp() if t is not None else None
    except (AttributeError, OverflowError, OSError, ValueError):
        return None


def _cast(vt_name, v):
    if vt_name == 'Boolean':
        return bool(v)
    if vt_name in ('Float', 'Double'):
        return float(v or 0)
    if vt_name == 'String':
        return '' if v is None else str(v)
    return int(v or 0)


class _Handler:
    def __init__(self, drv):
        self.drv = drv

    def datachange_notification(self, node, val, data):
        name = self.drv.by_node.get(node.nodeid.to_string())
        if name is None:
            return
        dv = getattr(getattr(data, 'monitored_item', None), 'Value', None)
        self.drv.sink.push([(name, val, _quality(dv) if dv is not None else 'good', _ts(dv) if dv is not None else None)])
        self.drv.tr('rx', f'{name} = {val!r}')

    def status_change_notification(self, status):
        self.drv.sink.status('offline', error=_tr('订阅中断：{s}', s=status))


class OpcUaDriver(Driver):
    type = 'opcua'
    label = 'OPC UA'
    DEFAULT_PORT = 4840
    CAPS = {'read', 'write', 'browse', 'subscribe', 'trace'}
    CONFIG_SCHEMA = {'type': 'object', 'required': ['endpoint'], 'properties': {
        'endpoint': {'type': 'string', 'title': '服务器地址', 'default': 'opc.tcp://192.168.0.1:4840', 'x-order': 1,
                     'description': 'S7-1500 是 opc.tcp://<IP>:4840；CODESYS 是 opc.tcp://<IP>:4840；KEPServerEX 是 opc.tcp://<IP>:49320'},
        'username': {'type': 'string', 'title': '用户名（匿名留空）'},
        'password': {'type': 'string', 'title': '密码', 'x-secret': True},
        'mode': {'type': 'string', 'title': '取数方式', 'enum': ['poll', 'subscribe'], 'default': 'poll'},
        'publish_ms': {'type': 'integer', 'title': '订阅发布周期 (ms)', 'default': 100, 'minimum': 20, 'maximum': 10000}}}
    ADDRESS_HELP = 'NodeId：ns=3;s="DB_Line"."Start"  ns=4;s=|var|CODESYS Control Win V3 x64.Application.GVL.Start  ns=2;i=1001'

    @classmethod
    def check_address(cls, address, dtype):
        from asyncua import ua
        try:
            ua.NodeId.from_string(str(address or '').strip())
        except Exception:                            # noqa: BLE001
            return _tr('NodeId 写法不对：{a}（例：ns=2;s=Line.Start、ns=2;i=1001）', a=address)
        return ''

    async def open(self):
        from asyncua import Client
        url = str(self.config.get('endpoint') or '').strip() or f'opc.tcp://{self.host_port(4840)[0]}:{self.host_port(4840)[1]}'
        c = Client(url, timeout=max(1.0, self.timeout()))
        if self.config.get('username'):
            c.set_user(str(self.config['username']))
            c.set_password(str(self.config.get('password') or ''))
        self.tr('tx', f'CONNECT {url}')
        await c.connect()
        self.client = c
        self.sub = None
        self.vt = {}
        self.PUSH = str(self.config.get('mode') or 'poll') == 'subscribe'

    async def close(self):
        c = getattr(self, 'client', None)
        if c is None:
            return
        try:
            if self.sub is not None:
                await self.sub.delete()
        except Exception:                            # noqa: BLE001
            pass
        try:
            await c.disconnect()
        except Exception:                            # noqa: BLE001
            pass
        self.client = None

    async def define(self, tags):
        from asyncua import ua
        errs = await super().define(tags)
        self.nodes, self.by_node = {}, {}
        for t in tags:
            if t.name in errs:
                continue
            nid = ua.NodeId.from_string(t.address.strip())
            self.nodes[t.name] = self.client.get_node(nid)
            self.by_node[nid.to_string()] = t.name
        self.rnames = [n for n in self.nodes if self.tags[n].readable]
        if self.PUSH and self.rnames:
            self.sub = await self.client.create_subscription(int(self.config.get('publish_ms') or 100), _Handler(self))
            res = await self.sub.subscribe_data_change([self.nodes[n] for n in self.rnames])
            for n, r in zip(self.rnames, res if isinstance(res, list) else [res]):
                if not isinstance(r, int):
                    errs[n] = _tr('订阅失败：{e}', e=r)
        return errs

    async def poll(self):
        from asyncua import ua
        if self.PUSH:                                # 订阅模式：只读一次服务器状态当保活
            await self.client.get_node(ua.NodeId(2259, 0)).read_value()
            return []
        if not self.rnames:
            return []
        ids = [self.nodes[n].nodeid for n in self.rnames]
        out = []
        for i in range(0, len(ids), 500):
            dvs = await self.client.uaclient.read_attributes(ids[i:i + 500], ua.AttributeIds.Value)
            for n, dv in zip(self.rnames[i:i + 500], dvs):
                q = _quality(dv)
                v = dv.Value.Value if dv.Value is not None else None
                out.append((n, v if q != 'bad' else None, q, _ts(dv)))
        self.tr('rx', f'READ {len(ids)}')
        return out

    async def _vt(self, name):
        from asyncua import ua
        vt = self.vt.get(name)
        if vt is None:
            try:
                vt = await self.nodes[name].read_data_type_as_variant_type()
            except Exception:                        # noqa: BLE001
                vt = getattr(ua.VariantType, VT_NAMES.get(self.tags[name].dtype, 'Double'))
            self.vt[name] = vt
        return vt

    async def write(self, items):
        from asyncua import ua
        errs = {}
        for name, v in items:
            try:
                vt = await self._vt(name)
                await self.nodes[name].write_value(ua.DataValue(ua.Variant(_cast(vt.name, v), vt)))
                self.tr('tx', f'WRITE {name} = {v!r}')
            except ua.UaStatusCodeError as e:
                errs[name] = _tr('服务器拒绝写入：{e}（检查节点的访问权限、类型）', e=e)
            except (TypeError, ValueError) as e:
                errs[name] = str(e)
        return errs

    async def browse(self, path=''):
        from asyncua import ua
        node = self.client.get_node(path.strip() if path and path.strip() else ua.NodeId(85, 0))
        out = []
        for ch in (await node.get_children())[:500]:
            try:
                cls = await ch.read_node_class()
                bn = await ch.read_browse_name()
                item = {'node_id': ch.nodeid.to_string(), 'name': bn.Name, 'kind': 'variable' if cls == ua.NodeClass.Variable else 'folder'}
                if cls == ua.NodeClass.Variable:
                    try:
                        item['type'] = (await ch.read_data_type_as_variant_type()).name
                    except Exception:                # noqa: BLE001
                        pass
                out.append(item)
            except Exception:                        # noqa: BLE001
                continue
        return out


register(OpcUaDriver, 'builtin')
