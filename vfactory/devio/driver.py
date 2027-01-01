"""进程内驱动接口。内置驱动（vfactory/devio/builtin/）、插件驱动都继承 Driver。

一个驱动对象 = 一条连接。hub 负责：建连失败后的退避重连、轮询节奏、缩放 / 死区 / 质量位、写队列、回读核对、统计。
驱动只管原始值和报文：

    class MyDriver(Driver):
        type = 'my_proto'
        label = '某某协议'
        CONFIG_SCHEMA = {'type': 'object', 'required': ['host'], 'properties': {'host': {...}, 'port': {...}}}
        ADDRESS_HELP = '地址写法和例子'
        CAPS = {'read', 'write'}
        @classmethod
        def check_address(cls, address, dtype): return ''          # '' = 合法，否则是错误说明
        async def open(self): ...                                  # 建连；失败抛异常
        async def close(self): ...
        async def define(self, tags): return {}                    # 预编译读计划，返回 {点名: 错误}
        async def poll(self): return [(点名, 原始值, 'good', None)]  # 订阅型返回 [] 并用 self.sink.push(...)
        async def write(self, items): return {}                    # items [(点名, 原始值)] → {点名: 错误}

运行中的问题记在两个属性里，不要每个周期写日志（hub 和边缘代理只在变化时记一条，并把连接标成 degraded）：
    self.point_errors   {点名: 说明}：这个点现在读不到；恢复后删掉
    self.halted         说明或 ''：通讯正常，但设备没在运行（PLC 停机），读到的值不会再更新
    self.notes          [提醒]：不影响使用、但要让人知道的事（如服务器改慢了发布周期）

    from vfactory.devio.registry import register
    register(MyDriver)

插件放在 <VF_HOME>/drivers/*.py，或者用 entry point `simfactory.drivers` 发布。进程内插件属于结合作品（见 ADDITIONAL-PERMISSION.md）；
不想受 AGPL 约束、要用厂商 DLL / .NET / 32 位库时写进程外适配器（docs/adapter-protocol.md）。
"""
from __future__ import annotations

import abc

from ..i18n import _tr


class Sink:
    """驱动往回报的出口（Connection 实现）。"""
    def push(self, samples):            # [(点名, 原始值, 质量, 设备时间戳或 None)]
        pass

    def trace(self, direction, data, text=''):       # direction: tx / rx；data: bytes 或 str
        pass

    def log(self, level, msg):
        pass

    def status(self, state, **info):    # 订阅型驱动报告连接状态（online / degraded / offline）
        pass


COMMON_SCHEMA = {
    'poll_ms': {'type': 'integer', 'title': '轮询周期 (ms)', 'default': 100, 'minimum': 10, 'maximum': 60000},
    'timeout_ms': {'type': 'integer', 'title': '超时 (ms)', 'default': 2000, 'minimum': 50, 'maximum': 60000},
}


def _tr_schema(node):
    """配置表单里的 title / description 按界面语言翻译（en.json 里有对照），其余原样。"""
    if isinstance(node, dict):
        return {k: (_tr(v) if k in ('title', 'description') and isinstance(v, str) else _tr_schema(v)) for k, v in node.items()}
    if isinstance(node, list):
        return [_tr_schema(x) for x in node]
    return node


class Driver(abc.ABC):
    type = ''
    label = ''
    CONFIG_SCHEMA: dict = {'type': 'object', 'properties': {}}
    ADDRESS_HELP = ''
    CAPS = {'read', 'write'}
    DEFAULT_PORT = 0
    PUSH = False                        # True：数据靠订阅推送（poll 只做心跳 / 保活）

    def __init__(self, conn_id: str, config: dict, sink: Sink | None = None):
        self.conn_id = conn_id
        self.config = dict(config or {})
        self.sink = sink or Sink()
        self.tags = {}
        self.point_errors = {}
        self.halted = ''
        self.notes = []

    @classmethod
    def schema(cls):
        s = dict(cls.CONFIG_SCHEMA or {'type': 'object', 'properties': {}})
        props = dict(s.get('properties') or {})
        for k, v in COMMON_SCHEMA.items():
            props.setdefault(k, v)
        s['properties'] = props
        return _tr_schema(s)

    @classmethod
    def check_address(cls, address: str, dtype: str) -> str:
        return '' if str(address or '').strip() else _tr('地址不能为空')

    @abc.abstractmethod
    async def open(self):
        ...

    async def close(self):
        pass

    async def define(self, tags) -> dict:
        self.tags = {t.name: t for t in tags}
        errs = {}
        for t in tags:
            e = self.check_address(t.address, t.dtype)
            if e:
                errs[t.name] = e
        return errs

    @abc.abstractmethod
    async def poll(self) -> list:
        ...

    async def write(self, items) -> dict:
        return {name: _tr('这个驱动不支持写入') for name, _ in items}

    async def browse(self, path: str = '') -> list:
        return []

    # ---- 小工具
    def bad(self, names, why):
        """这些点读不到：记下原因，返回质量为 bad 的采样。"""
        for n in names:
            self.point_errors[n] = why
        return [(n, None, 'bad', None) for n in names]

    def fine(self, names):
        if self.point_errors:
            for n in names:
                self.point_errors.pop(n, None)

    def host_port(self, default_port=None):
        c = self.config
        port = default_port if default_port is not None else self.DEFAULT_PORT
        ep = str(c.get('endpoint') or '').strip()
        host = str(c.get('host') or '').strip()
        if ep and not host:
            if ep.count(':') == 1:
                host, _, p = ep.partition(':')
                port = int(p or port)
            else:
                host = ep
        if c.get('port'):
            port = int(c['port'])
        return host or '127.0.0.1', int(port)

    def timeout(self):
        try:
            return max(0.05, float(self.config.get('timeout_ms') or 2000) / 1000)
        except (TypeError, ValueError):
            return 2.0

    def tr(self, direction, data, text=''):
        try:
            self.sink.trace(direction, data, text)
        except Exception:                   # noqa: BLE001 报文记录出错不影响通讯
            pass
