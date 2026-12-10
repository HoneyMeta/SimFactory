"""面孔基类：TCP 服务端、客户端计数、故障钩子、写入回调。"""
from __future__ import annotations

import asyncio
import logging

log = logging.getLogger('vfactory.devio.face')


class Face:
    proto = ''

    def __init__(self, host='0.0.0.0', port=0, on_write=None, trace=None, **kw):
        self.host, self.port = host, int(port or 0)
        self.on_write = on_write                 # 回调 f(地址或区域描述)：客户端写了东西
        self.trace = trace                       # 回调 f(dir, bytes, text)：报文记录（S7 服务端面孔给软 PLC 的报文查看用）
        self.fault = {'delay_ms': 0, 'drop': False, 'reject': False}
        self.writes = 0
        self.reads = 0
        self.opts = kw

    async def start(self):
        raise NotImplementedError

    async def stop(self):
        pass

    def kick(self):
        pass

    @property
    def clients(self):
        return 0

    def get(self, addr, dtype='BOOL'):
        raise NotImplementedError

    def set(self, addr, dtype, value):
        raise NotImplementedError

    def wrote(self, what=''):
        self.writes += 1
        if self.on_write is not None:
            try:
                self.on_write(what)
            except Exception:                    # noqa: BLE001
                log.exception('face on_write')

    def _tr(self, d, b, text=''):
        if self.trace is not None:
            try:
                self.trace(d, b, text)
            except Exception:                    # noqa: BLE001
                pass


class TcpFace(Face):
    """一问一答的 TCP 服务端：子类实现 async handle(reader, writer)（一个客户端连接的整个生命周期）。"""

    def __init__(self, **kw):
        super().__init__(**kw)
        self.server = None
        self._writers: set = set()

    async def start(self):
        self.server = await asyncio.start_server(self._client, self.host, self.port)
        if not self.port:
            self.port = self.server.sockets[0].getsockname()[1]
        return self

    async def stop(self):
        self.kick()
        if self.server is not None:
            self.server.close()
            try:
                await asyncio.wait_for(self.server.wait_closed(), 2)
            except (asyncio.TimeoutError, Exception):
                pass
            self.server = None

    def kick(self):
        for w in list(self._writers):
            try:
                w.close()
            except Exception:                    # noqa: BLE001
                pass
        self._writers.clear()

    @property
    def clients(self):
        return len(self._writers)

    async def _client(self, reader, writer):
        if self.fault.get('reject'):
            writer.close()
            return
        self._writers.add(writer)
        try:
            await self.handle(reader, writer)
        except (asyncio.IncompleteReadError, ConnectionError, asyncio.CancelledError, OSError):
            pass
        except Exception:                        # noqa: BLE001
            log.exception('%s face client error', self.proto)
        finally:
            self._writers.discard(writer)
            try:
                writer.close()
            except Exception:                    # noqa: BLE001
                pass

    async def reply(self, writer, data: bytes, text=''):
        """按故障钩子发应答：drop 不回、delay_ms 晚回。"""
        if self.fault.get('drop'):
            return
        d = float(self.fault.get('delay_ms') or 0)
        if d:
            await asyncio.sleep(d / 1000)
        self._tr('tx', data, text)
        writer.write(data)
        await writer.drain()

    async def handle(self, reader, writer):
        raise NotImplementedError


def free_port(host='127.0.0.1'):
    import socket
    s = socket.socket()
    s.bind((host if host not in ('0.0.0.0', '') else '127.0.0.1', 0))
    p = s.getsockname()[1]
    s.close()
    return p


class FaultProxy(TcpFace):
    """给用第三方库实现的面孔（pymodbus、asyncua、amqtt）加故障钩子：对外端口是这个透传代理，库的服务端听内部端口。
    drop：设备侧的应答全部吞掉（客户端等到超时）；delay_ms：应答晚发；reject：新连接直接关；kick()：断开全部客户端。"""

    def __init__(self, owner: Face, backend_port: int, **kw):
        super().__init__(host=owner.host, port=owner.port, **kw)
        self.owner = owner
        self.fault = owner.fault                     # 和面孔共用一份故障设置
        self.backend = ('127.0.0.1', backend_port)
        self._pumps: set = set()

    async def handle(self, reader, writer):
        try:
            br, bw = await asyncio.open_connection(*self.backend)
        except OSError:
            return

        async def up():                              # 客户端 → 设备
            try:
                while True:
                    b = await reader.read(65536)
                    if not b:
                        break
                    bw.write(b)
                    await bw.drain()
            except (ConnectionError, OSError, asyncio.CancelledError):
                pass
            finally:
                try:
                    bw.close()
                except Exception:                    # noqa: BLE001
                    pass

        async def down():                            # 设备 → 客户端（故障在这一侧生效）
            try:
                while True:
                    b = await br.read(65536)
                    if not b:
                        break
                    await self.reply(writer, b)
            except (ConnectionError, OSError, asyncio.CancelledError):
                pass

        t1 = asyncio.ensure_future(up())
        t2 = asyncio.ensure_future(down())
        self._pumps.update((t1, t2))
        try:
            await asyncio.wait({t1, t2}, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for t in (t1, t2):
                t.cancel()
                self._pumps.discard(t)
            try:
                bw.close()
            except Exception:                        # noqa: BLE001
                pass
