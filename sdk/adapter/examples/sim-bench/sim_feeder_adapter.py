# Copyright 2026 蜂元科技（郑州）有限责任公司
# SPDX-License-Identifier: Apache-2.0
"""sim-bench：纯软件的"模拟供料站"适配器。演示、CI 和对照着写自己的适配器用；不连任何真实设备。

供料站：料仓（magazine 件）、推料气缸（PUSH 伸出，0.8 s 到位；松开 0.6 s 缩回）、两个磁性开关（EXTENDED / RETRACTED）、
出料位光电（PART_AT_END：气缸推到底时料仓最下面一件被推到出料位）、料仓空（MAG_EMPTY）、计数（COUNT）、指示灯（LAMP）。
取走出料位的件：写 TAKE 上升沿。料仓空 refill_s 秒后自动补满。

    python sim_feeder_adapter.py                                    # stdio（SimFactory 拉起）
    python sim_feeder_adapter.py --server ws://127.0.0.1:8800/api/adapter/v1 --token vf_xxx
"""
import asyncio
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'python'))
from simfactory_adapter import Adapter, Driver  # noqa: E402

POINTS = {  # 地址 → (类型, 读写, 说明)
    'PUSH': ('BOOL', 'w', '推料气缸伸出'),
    'LAMP': ('BOOL', 'w', '指示灯'),
    'TAKE': ('BOOL', 'w', '取走出料位的件（上升沿）'),
    'EXTENDED': ('BOOL', 'r', '气缸伸出到位'),
    'RETRACTED': ('BOOL', 'r', '气缸缩回到位'),
    'PART_AT_END': ('BOOL', 'r', '出料位有件'),
    'MAG_EMPTY': ('BOOL', 'r', '料仓空'),
    'MAG_COUNT': ('INT', 'r', '料仓件数'),
    'COUNT': ('DINT', 'r', '累计推出件数'),
    'LAMP_FB': ('BOOL', 'r', '指示灯反馈'),
}


class Feeder:
    """供料站的物理模型（20 ms 一步）。"""

    def __init__(self, magazine=8, speed=1.0, refill_s=10.0):
        self.cap, self.speed, self.refill_s = magazine, speed, refill_s
        self.mag = magazine
        self.x = 0.0                      # 气缸行程 0 = 缩回，1 = 伸出
        self.cmd = {'PUSH': False, 'LAMP': False, 'TAKE': False}
        self.at_end = False
        self.count = 0
        self.pushed_this_stroke = False
        self.empty_since = None
        self.prev_take = False

    def step(self, dt):
        dt *= self.speed
        if self.cmd['PUSH']:
            self.x = min(1.0, self.x + dt / 0.8)
        else:
            self.x = max(0.0, self.x - dt / 0.6)
            if self.x <= 0.0:
                self.pushed_this_stroke = False
        if self.x >= 1.0 and not self.pushed_this_stroke and self.mag > 0 and not self.at_end:
            self.mag -= 1
            self.at_end = True
            self.count += 1
            self.pushed_this_stroke = True
        take = self.cmd['TAKE']
        if take and not self.prev_take:
            self.at_end = False
        self.prev_take = take
        if self.mag == 0:
            self.empty_since = self.empty_since if self.empty_since is not None else time.monotonic()
            if time.monotonic() - self.empty_since >= self.refill_s:
                self.mag, self.empty_since = self.cap, None
        else:
            self.empty_since = None

    def values(self):
        return {'EXTENDED': self.x >= 1.0, 'RETRACTED': self.x <= 0.0, 'PART_AT_END': self.at_end, 'MAG_EMPTY': self.mag == 0,
                'MAG_COUNT': self.mag, 'COUNT': self.count, 'LAMP_FB': self.cmd['LAMP'], 'PUSH': self.cmd['PUSH'], 'LAMP': self.cmd['LAMP'],
                'TAKE': self.cmd['TAKE']}


class SimFeeder(Driver):
    type = 'sim_feeder'
    label = '模拟供料站（sim-bench，纯软件）'
    caps = ['read', 'write', 'browse', 'trace']
    config_schema = {'type': 'object', 'properties': {
        'magazine': {'type': 'integer', 'title': '料仓容量', 'default': 8, 'minimum': 1},
        'speed': {'type': 'number', 'title': '动作快慢倍数', 'default': 1.0},
        'refill_s': {'type': 'number', 'title': '料仓空后自动补料 (s)', 'default': 10.0},
        'fail_open': {'type': 'boolean', 'title': '模拟连不上（测试用）', 'default': False}}}
    address_help = '点名即地址：' + '、'.join(POINTS)
    tag_templates = [{'address': a, 'dtype': t, 'access': acc, 'label': lbl} for a, (t, acc, lbl) in POINTS.items()]

    async def open(self, config):
        if config.get('fail_open'):
            raise ConnectionError('simulated: device not reachable')
        self.m = Feeder(int(config.get('magazine') or 8), float(config.get('speed') or 1.0), float(config.get('refill_s') or 10.0))
        self.task = asyncio.get_running_loop().create_task(self._run())

    async def _run(self):
        last = time.monotonic()
        while True:
            await asyncio.sleep(0.02)
            now = time.monotonic()
            self.m.step(now - last)
            last = now

    def check_address(self, tag):
        a = tag.address.strip().upper()
        if a not in POINTS:
            return f'unknown address {tag.address} (use one of {", ".join(POINTS)})'
        if 'w' in tag.access and 'w' not in POINTS[a][1]:
            return f'{a} is read-only'
        return ''

    async def read(self, tags):
        v = self.m.values()
        return {n: v.get(t.address.strip().upper()) for n, t in tags.items()}

    async def write(self, items):
        out = {}
        for n, val in items:
            a = self.tags[n].address.strip().upper()
            self.m.cmd[a] = bool(val)
            self.trace('tx', f'{a}={int(bool(val))}'.encode(), f'write {a} = {bool(val)}')
            out[n] = ''
        return out

    async def browse(self, path):
        return [{'address': a, 'dtype': t, 'access': acc, 'label': lbl} for a, (t, acc, lbl) in POINTS.items()]

    async def close(self):
        t = getattr(self, 'task', None)
        if t is not None:
            t.cancel()


if __name__ == '__main__':
    Adapter('sim-bench', 'SimFactory 模拟实训台适配器', '1.0.0', vendor='SimFactory').add(SimFeeder).run()
