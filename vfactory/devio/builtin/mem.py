"""内存回环驱动 mem：同一个 bus 名的连接共享一块内存。测试、演示、没有设备时练习点表用。

地址就是键名（任意字符串）。BUS[bus][地址] = 原始值；测试可以直接改 BUS 模拟设备变化。
配置 fail: true 让 open 失败（测重连）；delay_ms 给每次读写加延迟。
"""
import asyncio

from ..driver import Driver
from ..registry import register

BUS: dict = {}
FAIL: dict = {}               # bus → True：下一次 open / poll 失败


class MemDriver(Driver):
    type = 'mem'
    label = '内存回环（测试）'
    CONFIG_SCHEMA = {'type': 'object', 'properties': {'bus': {'type': 'string', 'title': '内存名', 'default': 'default'},
                                                      'delay_ms': {'type': 'integer', 'title': '模拟延迟 (ms)', 'default': 0}}}
    ADDRESS_HELP = '任意键名'

    def _bus(self):
        return BUS.setdefault(str(self.config.get('bus') or 'default'), {})

    async def _delay(self):
        d = float(self.config.get('delay_ms') or 0)
        if d:
            await asyncio.sleep(d / 1000)

    async def open(self):
        if self.config.get('fail') or FAIL.get(str(self.config.get('bus') or 'default')):
            raise ConnectionError('mem bus offline')
        self._bus()

    async def poll(self):
        await self._delay()
        if FAIL.get(str(self.config.get('bus') or 'default')):
            raise ConnectionError('mem bus offline')
        b = self._bus()
        out = []
        for t in self.tags.values():
            if t.readable:
                if t.address in b:
                    out.append((t.name, b[t.address], 'good', None))
                else:
                    out.append((t.name, None, 'bad', None))
        self.tr('rx', None, f'poll {len(out)}')
        return out

    async def write(self, items):
        await self._delay()
        b = self._bus()
        for name, v in items:
            t = self.tags.get(name)
            if t is not None:
                b[t.address] = v
        self.tr('tx', None, 'write ' + ', '.join(f'{n}={v}' for n, v in items))
        return {}


register(MemDriver, 'builtin')
