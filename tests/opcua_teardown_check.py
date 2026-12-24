"""OPC UA 地址空间：拿掉一个工厂（重置、停用、删除时）要快、要干净，不碰别的工厂。

    python tests/opcua_teardown_check.py
两个工厂挂到同一个 OPC UA 服务 → 拿掉一个：它的节点一个不剩、没有指向它的引用、另一个工厂原样、客户端对另一个工厂的订阅照常、
用时不超过几秒（asyncua 自带的逐个删除要几十秒，期间整个服务停着）；再挂回来节点数和原来一样。不占固定端口。
"""
import asyncio
import os
import socket
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.stdout.reconfigure(encoding='utf-8')
import logging  # noqa: E402

logging.disable(logging.WARNING)
from asyncua import Client, ua  # noqa: E402
from vfactory import store  # noqa: E402,F401
from vfactory.core import Plant  # noqa: E402
from vfactory.flow.model import to_v2  # noqa: E402
from vfactory.protocols.opcua import OpcUaHub  # noqa: E402
from vfactory.server import TEMPLATES, read_plant  # noqa: E402

res = []


def ok(name, cond, detail=''):
    res.append(bool(cond))
    print(('PASS ' if cond else 'FAIL ') + name, str(detail)[:200])


def free_port():
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


def plant():
    cfg = read_plant(os.path.join(TEMPLATES, 'foundry.yaml'))
    return Plant(cfg if 'blocks' in cfg else to_v2(cfg))


class Sub:
    def __init__(self):
        self.got = []

    def datachange_notification(self, node, val, data):
        self.got.append((node.nodeid.Identifier, val))


async def main():
    hub = OpcUaHub(free_port())
    await hub.start()
    sp = hub.server.iserver.aspace
    base = len(list(sp.keys()))
    await hub.attach('aa', plant())
    na = len(list(sp.keys())) - base
    types = len(hub.types)
    await hub.attach('bb', plant())

    def of(pid):
        return {k for k in sp.keys() if isinstance(k.Identifier, str) and k.Identifier.split('/')[0] == pid}
    a0, b0 = of('aa'), of('bb')
    ok('两个工厂都挂上了', len(a0) > 300 and len(a0) == len(b0), f'{len(a0)} + {len(b0)} 个节点，设备类型 {types}')
    c = Client(f'opc.tcp://127.0.0.1:{hub.port}/vfactory/')
    await c.connect()
    h = Sub()
    sub = await c.create_subscription(100, h)
    await sub.subscribe_data_change([c.get_node(ua.NodeId('aa/Plant/SimTimeText', hub.idx)), c.get_node(ua.NodeId('bb/Plant/SimTimeText', hub.idx))])
    await asyncio.sleep(0.5)
    t = time.perf_counter()
    await hub.detach('aa')
    dt = time.perf_counter() - t
    ok('拿掉一个工厂不超过 5 秒', dt < 5, f'{dt:.2f} 秒')
    left = of('aa')
    ok('它的节点一个不剩', not left, sorted(str(x.Identifier) for x in left)[:5])
    dangling = [(k, r.NodeId) for k in sp.keys() for r in sp[k].references if r.NodeId.NamespaceIndex == hub.idx and r.NodeId not in sp]
    ok('没有指向已删节点的引用', not dangling, dangling[:3])
    ok('另一个工厂的节点都在', of('bb') == b0)
    ok('另一个工厂还能浏览和读值', len(await c.get_node(ua.NodeId('bb/_plant', hub.idx)).get_children()) > 3
       and bool(await c.get_node(ua.NodeId('bb/Plant/SimTimeText', hub.idx)).read_value()))
    await hub.server.get_node(ua.NodeId('bb/Plant/SimTimeText', hub.idx)).write_value('changed')
    await asyncio.sleep(0.6)
    ok('客户端对另一个工厂的订阅照常收到新值', ('bb/Plant/SimTimeText', 'changed') in h.got, h.got[-3:])
    await hub.attach('aa', plant())
    ok('再挂回来，节点和原来一样', of('aa') == a0, len(of('aa')))
    ok('地址空间没有越积越多', len(list(sp.keys())) - base <= 2 * na + types, len(list(sp.keys())))
    await c.disconnect()
    for pid in ('aa', 'bb'):
        await hub.detach(pid)
    await hub.server.stop()

asyncio.run(main())
print(f'\n{sum(res)}/{len(res)} passed')
sys.exit(0 if all(res) else 1)
