# Copyright 2026 蜂元科技（郑州）有限责任公司
# SPDX-License-Identifier: Apache-2.0
"""模板，未验证（没有真机 / 厂商授权）：罗克韦尔 ControlLogix / CompactLogix 标签读写（EtherNet/IP），Python SDK + pycomm3。

pycomm3 是开源库（pip install pycomm3），不进本仓库。地址就是 PLC 里的标签名，如 Line1_Run、Counts[3]、Program:Main.Speed。

    python ethernetip_adapter.py                     # stdio（SimFactory 拉起）
"""
import asyncio
import os
import sys
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'python'))
from simfactory_adapter import Adapter, Driver  # noqa: E402

try:
    from pycomm3 import LogixDriver                  # pip install pycomm3
except ImportError:                                  # 没装也能起来：open 时再报错
    LogixDriver = None


class LogixTags(Driver):
    type = 'ethernetip_logix'
    label = '罗克韦尔 Logix（EtherNet/IP 标签）'
    caps = ['read', 'write', 'browse']
    config_schema = {'type': 'object', 'required': ['path'], 'properties': {
        'path': {'type': 'string', 'title': 'PLC 路径', 'description': 'IP 或 IP/槽号，如 192.168.1.10/0'},
        'poll_ms': {'type': 'integer', 'title': '轮询周期 (ms)', 'default': 200}}}
    address_help = 'PLC 标签名，如 Line1_Run、Counts[3]、Program:Main.Speed'
    tag_templates = [{'address': 'Line1_Run', 'dtype': 'BOOL', 'access': 'rw', 'label': '示例：1 号线运行'},
                     {'address': 'Line1_Count', 'dtype': 'DINT', 'access': 'r', 'label': '示例：1 号线计数'}]

    async def _call(self, fn, *args):
        """pycomm3 是阻塞的、不能并发：所有调用都放到这条连接独占的一个线程里。"""
        return await asyncio.get_running_loop().run_in_executor(self.pool, fn, *args)

    async def open(self, config):
        if LogixDriver is None:
            raise RuntimeError('pycomm3 is not installed (pip install pycomm3)')
        if getattr(self, 'pool', None) is None:      # 重连时沿用同一个线程
            self.pool = ThreadPoolExecutor(max_workers=1)
        self.plc = LogixDriver(str(config['path']), init_tags=True)
        if not await self._call(self.plc.open):
            raise ConnectionError(f'cannot connect to {config["path"]}')

    def check_address(self, tag):
        name = tag.address.strip()
        if not name:
            return 'empty tag name'
        base = name.split('.')[0].split('[')[0]
        known = getattr(getattr(self, 'plc', None), 'tags', None) or {}
        if known and not name.startswith('Program:') and base not in known:
            return f'no tag {base} in the controller'
        return ''

    async def read(self, tags):
        names = [t.address.strip() for t in tags.values()]
        res = await self._call(self.plc.read, *names)
        res = res if isinstance(res, list) else [res]
        if res and all(r.error for r in res) and not self.plc.connected:
            raise ConnectionError(res[0].error)      # 断线：SDK 报 offline 并重连
        out = {}
        for (n, _t), r in zip(tags.items(), res):
            out[n] = (None, 'bad') if r.error else r.value
        return out

    async def write(self, items):
        pairs = [(self.tags[n].address.strip(), v) for n, v in items]
        res = await self._call(self.plc.write, *pairs)
        res = res if isinstance(res, list) else [res]
        return {n: (str(r.error) if r.error else '') for (n, _v), r in zip(items, res)}

    async def browse(self, path):
        tags = getattr(self.plc, 'tags', None) or {}
        return [{'address': name, 'dtype': str(d.get('data_type_name') or d.get('data_type') or ''), 'access': 'rw', 'label': name}
                for name, d in sorted(tags.items()) if isinstance(d, dict)][:2000]

    async def close(self):
        plc, self.plc = getattr(self, 'plc', None), None
        if plc is not None:
            await self._call(plc.close)


if __name__ == '__main__':
    Adapter('ethernetip-logix', 'EtherNet/IP Logix 适配器', '0.1.0').add(LogixTags).run()
