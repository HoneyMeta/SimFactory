"""OPC UA 客户端驱动（asyncua）：S7-1500 / S7-1200（固件 4.4+）内置服务器、CODESYS、TwinCAT、倍福 / 汇川 / 禾川等带 OPC UA 的 PLC，KEPServerEX 等网关。

地址 = NodeId：ns=3;s="DB_Line"."Start"（西门子）、ns=4;s=|var|CODESYS Control Win V3 x64.Application.GVL.Start（CODESYS）、ns=2;i=1001。
两种取数方式：轮询（默认，周期读）和订阅（服务器有变化才推，点多时省带宽）。
本版只支持"无安全策略"（SecurityPolicy None）+ 匿名或用户名密码；要证书加密的现场请走适配器或边缘代理。
"""
from __future__ import annotations

import asyncio
import time

from ...i18n import _tr
from ..driver import Driver
from ..registry import register

VT_NAMES = {'BOOL': 'Boolean', 'SINT': 'SByte', 'INT': 'Int16', 'DINT': 'Int32', 'LINT': 'Int64', 'USINT': 'Byte', 'UINT': 'UInt16', 'UDINT': 'UInt32',
            'BYTE': 'Byte', 'WORD': 'UInt16', 'DWORD': 'UInt32', 'REAL': 'Float', 'LREAL': 'Double', 'STRING': 'String', 'TIME': 'Int32'}


STATE_EVERY_S = 1.0             # how often the state of the server (and of the PLC, if it offers one) is read
SERVER_STATE = 2259             # Server.ServerStatus.State
NOT_RUNNING = {1: 'Failed', 2: 'NoConfiguration', 3: 'Suspended', 4: 'Shutdown', 6: 'CommunicationFault'}
CPU_MODE = {1: 'STOP', 3: 'STOP', 4: 'STOP', 10: 'HOLD', 13: 'DEFECT', 17: 'STOP'}      # OperatingMode of the CPU (6 = start-up, 8 = run)
HINT = {'BadNodeIdUnknown': '服务器里没有这个节点', 'BadNodeIdInvalid': '服务器里没有这个节点', 'BadNotReadable': '这个节点不允许读', 'BadUserAccessDenied': '这个用户没有权限'}


def _code(dv):
    sc = getattr(dv, 'StatusCode_', None)
    if sc is None:
        sc = getattr(dv, 'StatusCode', None)
    return getattr(sc, 'value', 0) or 0


def _quality(dv):
    v = _code(dv)
    return 'good' if v >> 30 == 0 else ('uncertain' if v >> 30 == 1 else 'bad')


def _status(code) -> str:
    """状态码的名字，常见的加一句说明：BadNodeIdUnknown (服务器里没有这个节点)。"""
    from asyncua import ua
    try:
        name = ua.StatusCode(int(code)).name
    except Exception:                                # noqa: BLE001
        name = f'0x{int(code):08X}'
    return f'{name} ({_tr(HINT[name])})' if name in HINT else name


def _client_class():
    from asyncua import Client

    class _Client(Client):
        """Remembers the publishing interval the server really granted."""
        revised_ms = None

        def get_subscription_revised_params(self, params, results):
            self.revised_ms = float(results.RevisedPublishingInterval)
            return super().get_subscription_revised_params(params, results)
    return _Client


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
        q = _quality(dv) if dv is not None else 'good'
        if q == 'bad':
            self.drv.bad([name], _tr('读不到：{s}', s=_status(_code(dv))))
        else:
            self.drv.fine([name])
        self.drv.sink.push([(name, val, q, _ts(dv) if dv is not None else None)])
        self.drv.tr('rx', f'{name} = {val!r}')

    def status_change_notification(self, status):
        sc = getattr(status, 'Status', status)
        self.drv.broken = _tr('订阅中断：{s}', s=_status(getattr(sc, 'value', 0) or 0))       # 下一次 poll 抛出去：重连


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
        from asyncua import ua
        url = str(self.config.get('endpoint') or '').strip() or f'opc.tcp://{self.host_port(4840)[0]}:{self.host_port(4840)[1]}'
        c = _client_class()(url, timeout=max(1.0, self.timeout()))
        if self.config.get('username'):
            c.set_user(str(self.config['username']))
            c.set_password(str(self.config.get('password') or ''))
        self.tr('tx', f'CONNECT {url}')
        await c.connect()
        self.client = c
        self.sub = None
        self.broken = ''
        self.vt = {}
        self.state_t, self.state_ids = 0.0, [ua.NodeId(SERVER_STATE, 0)]
        try:                                         # PLC 自带的服务器还给 CPU 的运行模式（PLC 停机时服务器照常应答，值是冻结的）
            for i, uri in enumerate(await c.get_namespace_array()):
                if str(uri).rstrip('/').endswith('s7-opcua'):
                    self.state_ids.append(ua.NodeId('OperatingMode', i))
        except ua.UaStatusCodeError:
            pass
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
            want = int(self.config.get('publish_ms') or 100)
            self.sub = await self.client.create_subscription(want, _Handler(self))
            got = self.client.revised_ms or want
            if got > want:
                self.notes = [_tr('服务器把发布周期从 {a} ms 改成了 {b} ms：数据大约每 {b} ms 更新一次，要更快就改用轮询', a=want, b=round(got))]
            res = await self.sub.subscribe_data_change([self.nodes[n] for n in self.rnames])
            for n, r in zip(self.rnames, res if isinstance(res, list) else [res]):
                if not isinstance(r, int):
                    errs[n] = _tr('订阅失败：{e}', e=_status(r.value) if hasattr(r, 'value') else r)
        return errs

    def _state(self, dvs):
        """服务器状态、CPU 运行模式 → self.halted。"""
        def val(dv):
            v = dv.Value.Value if dv.Value is not None and _quality(dv) == 'good' else None
            return int(v) if isinstance(v, int) else None
        srv, mode = val(dvs[0]), val(dvs[1]) if len(dvs) > 1 else None
        if len(dvs) > 1 and mode is None:            # 这台服务器没有运行模式这个节点：以后不问了
            self.state_ids = self.state_ids[:1]
        s = NOT_RUNNING.get(srv) or CPU_MODE.get(mode)
        self.halted = _tr('PLC 停机了（{s}）：读到的值不会更新，也不会执行写下去的命令', s=s) if s else ''

    async def poll(self):
        from asyncua import ua
        if self.broken:
            raise ConnectionError(self.broken)
        now, out = time.monotonic(), []
        names = [] if self.PUSH else self.rnames
        if self.PUSH or now - self.state_t >= STATE_EVERY_S:       # 订阅模式：每次都读一下状态当保活
            self.state_t = now
            self._state(await self.client.uaclient.read_attributes(self.state_ids, ua.AttributeIds.Value))
        for i in range(0, len(names), 500):
            part = names[i:i + 500]
            dvs = await self.client.uaclient.read_attributes([self.nodes[n].nodeid for n in part], ua.AttributeIds.Value)
            for n, dv in zip(part, dvs):
                q = _quality(dv)
                if q == 'bad':
                    out += self.bad([n], _tr('读不到：{s}', s=_status(_code(dv))))
                    continue
                self.fine([n])
                out.append((n, dv.Value.Value if dv.Value is not None else None, q, _ts(dv)))
        if names:
            self.tr('rx', f'READ {len(names)}')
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
