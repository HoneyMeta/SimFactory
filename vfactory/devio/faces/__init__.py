"""协议服务端面孔：用真实报文对外扮演一台设备（软 PLC 的 S7 服务端 vfactory/plc/s7server.py、测试的设备替身 tests/devrig.py、实训版的虚拟实训台用）。

每个面孔 = 一块按该协议寻址的内存 + 一个服务端：
  s7.py          S7Memory（I / Q / M / DBn 字节区）+ S7Face（ISO-on-TCP 102：COTP、通讯设置、读写变量）
  modbus.py      ModbusFace（pymodbus 从站：TCP，或 RTU 成帧走 TCP = 串口服务器的做法）
  opcua.py       OpcUaFace（asyncua 服务端，NodeId 就是点位地址）
  slmp.py        SlmpMemory（X / Y / M / B / L 位，D / W / R 字）+ SlmpFace（3E 二进制帧：批量读写位 / 字）
  fins.py        FinsMemory（CIO / W / H / D 字区）+ FinsFace（FINS/TCP 握手 + 内存区读写；也听 UDP）
  http.py        HttpFace（GET /values 取 JSON，POST /values 写）
  serialtext.py  SerialTextFace（一行一帧的文本设备：扫码枪、称重仪表；TCP，驱动用 pyserial 的 socket://）
  mqtt.py        MqttFace（自带 Broker，按主题发布传感器、订阅 …/set 写入）

统一接口：face.get(地址, 类型) / face.set(地址, 类型, 值) / await face.start() / await face.stop()；
故障钩子 face.fault = {'delay_ms': 0, 'drop': False, 'reject': False}，face.kick() 断开全部客户端；face.writes 记客户端写入次数。
"""
from .base import Face, TcpFace  # noqa: F401


def make(proto, **kw):
    """按协议名建面孔。"""
    if proto == 's7':
        from .s7 import S7Face
        return S7Face(**kw)
    if proto in ('modbus_tcp', 'modbus_rtu', 'modbus'):
        from .modbus import ModbusFace
        return ModbusFace(rtu=proto == 'modbus_rtu', **kw)
    if proto == 'opcua':
        from .opcua import OpcUaFace
        return OpcUaFace(**kw)
    if proto == 'slmp':
        from .slmp import SlmpFace
        return SlmpFace(**kw)
    if proto == 'fins':
        from .fins import FinsFace
        return FinsFace(**kw)
    if proto == 'http':
        from .http import HttpFace
        return HttpFace(**kw)
    if proto == 'serial_text':
        from .serialtext import SerialTextFace
        return SerialTextFace(**kw)
    if proto == 'mqtt':
        from .mqtt import MqttFace
        return MqttFace(**kw)
    raise ValueError(f'no face for protocol {proto}')
