"""串口文本设备面孔（扫码枪、称重仪表、简易 RFID 一类：一行一帧的 ASCII 报文）。走 TCP（= 串口服务器），驱动用 pyserial 的 socket://。

两种行为都支持：
  主动上报  face.push('CODE:SN000123')：发给所有连着的客户端（扫码枪扫到条码）
  问答      responders = {'W': fn}：收到一行 "W" 回 fn() 的结果（称重仪表收到读数命令回 "ST,GS,+0012.35kg"）
写入：收到 "SET <名>=<值>" 记进 values 并回 "OK"（通用的文本命令设备，给驱动的写入测试用）。
"""
from __future__ import annotations

from .base import TcpFace


class SerialTextFace(TcpFace):
    proto = 'serial_text'

    def __init__(self, port=4001, eol='\r\n', **kw):
        super().__init__(port=port, **kw)
        self.eol = eol
        self.values: dict = {}
        self.responders: dict = {}

    def get(self, addr, dtype='STRING'):
        return self.values.get(addr)

    def set(self, addr, dtype, value):
        self.values[addr] = value

    def push(self, line):
        data = (str(line) + self.eol).encode()
        for w in list(self._writers):
            try:
                self._tr('tx', data)
                w.write(data)
            except Exception:                        # noqa: BLE001
                pass

    async def handle(self, reader, writer):
        while True:
            line = await reader.readline()
            if not line:
                return
            self._tr('rx', line)
            s = line.decode('ascii', 'replace').strip()
            if not s:
                continue
            if s.upper().startswith('SET ') and '=' in s:
                k, _, v = s[4:].partition('=')
                self.values[k.strip()] = v.strip()
                self.wrote(k.strip())
                await self.reply(writer, ('OK' + self.eol).encode())
                continue
            fn = self.responders.get(s) or self.responders.get(s.upper())
            if fn is not None:
                self.reads += 1
                await self.reply(writer, (str(fn()) + self.eol).encode())
            else:
                await self.reply(writer, ('ERR' + self.eol).encode())
