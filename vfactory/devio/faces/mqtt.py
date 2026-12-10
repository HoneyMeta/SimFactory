"""MQTT 设备面孔：自带一个 Broker（amqtt），设备值按主题发布（保留消息，JSON 值），客户端往 <主题>/set 发值就是写入。

地址 = 主题（例 bench/station/temp）。ESP32、国产网关、Node-RED 都是这样往 Broker 发数的。
"""
from __future__ import annotations

import asyncio
import json

from .base import Face, FaultProxy, free_port


class MqttFace(Face):
    proto = 'mqtt'

    def __init__(self, port=1883, **kw):
        super().__init__(port=port, **kw)
        self.values: dict = {}
        self.broker = None
        self.client = None
        self.task = None
        self._dirty: set = set()

    def get(self, addr, dtype='REAL'):
        return self.values.get(addr)

    def set(self, addr, dtype, value):
        if self.values.get(addr) != value:
            self.values[addr] = value
            self._dirty.add(addr)

    async def start(self):
        from amqtt.broker import Broker
        from amqtt.client import MQTTClient
        if not self.port:
            self.port = free_port(self.host)
        self.backend_port = free_port()                  # Broker 听内部端口，对外是带故障钩子的透传代理；面孔自己的客户端直连内部端口
        cfg = {'listeners': {'default': {'type': 'tcp', 'bind': f'127.0.0.1:{self.backend_port}'}},
               'plugins': {'amqtt.plugins.authentication.AnonymousAuthPlugin': {'allow_anonymous': True}}}
        self.broker = Broker(cfg)
        await self.broker.start()
        self.client = MQTTClient(client_id=f'bench-face-{self.port}')
        await self.client.connect(f'mqtt://127.0.0.1:{self.backend_port}/')
        await self.client.subscribe([('#', 0)])
        self.task = asyncio.get_running_loop().create_task(self._loop())
        self.proxy = await FaultProxy(self, self.backend_port).start()
        return self

    def kick(self):
        if getattr(self, 'proxy', None) is not None:
            self.proxy.kick()

    @property
    def clients(self):
        p = getattr(self, 'proxy', None)
        return p.clients if p is not None else 0

    async def _loop(self):
        pub = asyncio.get_running_loop().create_task(self._pub())
        try:
            while True:
                msg = await self.client.deliver_message()
                if msg is None:
                    continue
                topic = msg.topic
                if not topic.endswith('/set'):
                    continue
                try:
                    v = json.loads(bytes(msg.data).decode() or 'null')
                except ValueError:
                    v = bytes(msg.data).decode(errors='replace')
                base = topic[:-4]
                self.values[base] = v
                self._dirty.add(base)
                self.wrote(base)
        finally:
            pub.cancel()

    async def _pub(self):
        while True:
            await asyncio.sleep(0.05)
            for k in list(self._dirty):
                self._dirty.discard(k)
                try:
                    await self.client.publish(k, json.dumps(self.values.get(k)).encode(), qos=0, retain=True)
                except Exception:                    # noqa: BLE001
                    pass

    async def stop(self):
        if getattr(self, 'proxy', None) is not None:
            await self.proxy.stop()
            self.proxy = None
        if self.task is not None:
            self.task.cancel()
        try:
            if self.client is not None:
                await self.client.disconnect()
        except Exception:                            # noqa: BLE001
            pass
        try:
            if self.broker is not None:
                await self.broker.shutdown()
        except Exception:                            # noqa: BLE001
            pass
