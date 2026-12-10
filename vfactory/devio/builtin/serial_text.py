"""串口文本驱动：扫码枪、称重仪表、简易 RFID、温控表的 ASCII 命令口——一行一帧的设备。

连接：真串口（COM3、/dev/ttyUSB0），或串口服务器（填地址和端口，走 socket://），也可以直接填 pyserial 的 URL（rfc2217://…）。
点位地址三种写法：
  正则                  设备主动发的行，匹配到就取第一个括号：CODE:(\\w+)   ST,GS,([+-]?[\\d.]+)kg
  命令 => 正则          每个周期发一次命令、读一行应答再匹配：W => ST,GS,([+-]?[\\d.]+)
  带 {v} 的命令模板     写入点：发送时把 {v} 换成值，设备回 ERR / NG 视为失败：SET speed={v}
"""
from __future__ import annotations

import asyncio
import re
import threading

from ...i18n import _tr
from ..driver import Driver
from ..registry import register


def parse(addr):
    """→ ('push', None, 正则) / ('query', 命令, 正则) / ('write', 模板, None)"""
    a = str(addr or '')
    if '{v}' in a:
        return 'write', a, None
    if '=>' in a:
        cmd, _, rx = a.partition('=>')
        return 'query', cmd.strip(), re.compile(rx.strip())
    return 'push', None, re.compile(a.strip())


def conv(dtype, s):
    if dtype == 'STRING':
        return s
    if dtype == 'BOOL':
        return s.strip().lower() in ('1', 'true', 'on', 'ok', 'yes', 'y', 't')
    x = float(s)
    return x if dtype in ('REAL', 'LREAL') else int(round(x))


class SerialTextDriver(Driver):
    type = 'serial_text'
    label = '串口文本（扫码枪、称重仪表、ASCII 命令设备）'
    CAPS = {'read', 'write', 'trace'}
    CONFIG_SCHEMA = {'type': 'object', 'properties': {
        'device': {'type': 'string', 'title': '串口或 URL', 'description': 'COM3、/dev/ttyUSB0、rfc2217://host:port；用串口服务器时留空，填下面的地址和端口', 'x-order': 0},
        'host': {'type': 'string', 'title': '串口服务器地址', 'x-order': 1},
        'port': {'type': 'integer', 'title': '端口', 'default': 4001, 'minimum': 1, 'maximum': 65535, 'x-order': 2},
        'baudrate': {'type': 'integer', 'title': '波特率', 'default': 9600, 'enum': [1200, 2400, 4800, 9600, 19200, 38400, 57600, 115200]},
        'parity': {'type': 'string', 'title': '校验', 'default': 'N', 'enum': ['N', 'E', 'O']},
        'bytesize': {'type': 'integer', 'title': '数据位', 'default': 8, 'enum': [7, 8]},
        'stopbits': {'type': 'integer', 'title': '停止位', 'default': 1, 'enum': [1, 2]},
        'eol': {'type': 'string', 'title': '行结束符', 'enum': ['\\r\\n', '\\r', '\\n'], 'default': '\\r\\n'},
        'encoding': {'type': 'string', 'title': '编码', 'default': 'ascii', 'enum': ['ascii', 'utf-8', 'gbk']}}}
    ADDRESS_HELP = '主动上报：CODE:(\\w+)；问答：W => ST,GS,([+-]?[\\d.]+)；写入：SET speed={v}'

    @classmethod
    def check_address(cls, address, dtype):
        try:
            kind, cmd, rx = parse(address)
        except re.error as e:
            return _tr('正则写法不对：{e}', e=e)
        if kind == 'query' and not cmd:
            return _tr('"命令 => 正则"的命令不能为空')
        if rx is not None and rx.groups < 1 and dtype != 'BOOL':
            return _tr('正则里要有一个括号，括住要取的值')
        return ''

    def _url(self):
        dev = str(self.config.get('device') or '').strip()
        if dev:
            return dev
        host, p = self.host_port(4001)
        return f'socket://{host}:{p}'

    async def open(self):
        import serial
        c = self.config
        self.eol = str(c.get('eol') or '\\r\\n').encode().decode('unicode_escape')
        self.enc = str(c.get('encoding') or 'ascii')
        url = self._url()
        self.tr('tx', f'OPEN {url}')
        self.ser = await asyncio.to_thread(serial.serial_for_url, url, baudrate=int(c.get('baudrate') or 9600), bytesize=int(c.get('bytesize') or 8),
                                           parity=str(c.get('parity') or 'N'), stopbits=int(c.get('stopbits') or 1), timeout=0.2)
        self.loop = asyncio.get_running_loop()
        self.lines: asyncio.Queue = asyncio.Queue()
        self.stop_ev = threading.Event()
        self.err = None
        self.th = threading.Thread(target=self._reader, daemon=True, name=f'serial-{self.conn_id}')
        self.th.start()
        self.last = {}
        self.wlock = asyncio.Lock()

    def _reader(self):
        buf = b''
        eol = self.eol.encode()
        try:
            while not self.stop_ev.is_set():
                b = self.ser.read(256)
                if not b:
                    continue
                buf += b
                while True:
                    i = buf.find(eol[-1:])
                    if i < 0:
                        break
                    line, buf = buf[:i + 1], buf[i + 1:]
                    self.loop.call_soon_threadsafe(self._got, line)
                if len(buf) > 65536:
                    buf = b''
        except Exception as e:                       # noqa: BLE001
            self.err = e

    def _got(self, raw):
        self.tr('rx', raw)
        self.lines.put_nowait(raw.decode(self.enc, 'replace').strip('\r\n'))

    async def close(self):
        ev = getattr(self, 'stop_ev', None)
        if ev is not None:
            ev.set()
        s = getattr(self, 'ser', None)
        if s is not None:
            try:
                await asyncio.to_thread(s.close)
            except Exception:                        # noqa: BLE001
                pass
        self.ser = None

    async def define(self, tags):
        errs = await super().define(tags)
        self.push_tags, self.query_tags = [], []
        for t in tags:
            if t.name in errs:
                continue
            kind, cmd, rx = parse(t.address)
            if kind == 'push' and t.readable:
                self.push_tags.append((t.name, rx))
            elif kind == 'query' and t.readable:
                self.query_tags.append((t.name, cmd, rx))
            elif kind == 'write' and t.readable:
                errs[t.name] = _tr('带 {{v}} 的命令模板只能用于只写点')
        self.PUSH = not self.query_tags
        return errs

    def _match(self, line, out):
        for name, rx in self.push_tags:
            m = rx.search(line)
            if m:
                s = m.group(1) if rx.groups else '1'
                try:
                    v = conv(self.tags[name].dtype, s)
                    self.last[name] = v
                    out.append((name, v, 'good', None))
                except ValueError:
                    out.append((name, None, 'bad', None))

    async def _send(self, text):
        data = (text + self.eol).encode(self.enc, 'replace')
        self.tr('tx', data)
        await asyncio.to_thread(self.ser.write, data)

    async def poll(self):
        if self.err is not None:
            raise ConnectionError(str(self.err) or type(self.err).__name__)
        out = []
        while not self.lines.empty():
            self._match(self.lines.get_nowait(), out)
        if self.query_tags:
            per = max(0.1, self.timeout() / max(1, len(self.query_tags)))
            async with self.wlock:
                for name, cmd, rx in self.query_tags:
                    await self._send(cmd)
                    got = None
                    try:
                        while got is None:
                            line = await asyncio.wait_for(self.lines.get(), per)
                            m = rx.search(line)
                            if m:
                                got = m.group(1) if rx.groups else '1'
                            else:
                                self._match(line, out)
                    except asyncio.TimeoutError:
                        out.append((name, None, 'bad', None))
                        continue
                    try:
                        out.append((name, conv(self.tags[name].dtype, got), 'good', None))
                    except ValueError:
                        out.append((name, None, 'bad', None))
        seen = {o[0] for o in out}
        out.extend((n, v, 'good', None) for n, v in self.last.items() if n not in seen)   # 主动上报的值在连接期间一直算当前值
        return out

    async def write(self, items):
        errs = {}
        async with self.wlock:
            for name, v in items:
                kind, tpl, _ = parse(self.tags[name].address)
                if kind != 'write':
                    errs[name] = _tr('写入点的地址要写成带 {{v}} 的命令模板，例：SET speed={{v}}')
                    continue
                if isinstance(v, bool):
                    v = 1 if v else 0
                await self._send(tpl.replace('{v}', str(v)))
                try:
                    line = await asyncio.wait_for(self.lines.get(), self.timeout())
                    if line.strip().upper().startswith(('ERR', 'NG', 'NAK')):
                        errs[name] = _tr('设备回复：{l}', l=line.strip())
                except asyncio.TimeoutError:
                    pass                                     # 有的设备写入不回话
        return errs


register(SerialTextDriver, 'builtin')
