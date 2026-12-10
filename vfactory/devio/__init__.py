"""设备接入层（6.0）：连实体设备和外部协议，和工厂模型里的设备块绑定。

  model.py     点位定义 TagDef、点值 TagValue、设备模板（templates/devices/*.yaml，<VF_HOME>/devices/*.yaml）
  driver.py    进程内驱动接口 Driver
  registry.py  驱动注册表：内置驱动、插件（entry points `simfactory.drivers` / <VF_HOME>/drivers/*.py）、在线适配器带来的驱动
  hub.py       Connection（一条连接：驱动任务、缓存、写队列、统计、诊断日志）、Site（一台服务器上的全部连接 = 现场配置）
  plantio.py   PlantIO：一台运行中工厂和连接之间的桥（设备块取值、写入经安全闸、实时锁）
  safety.py    安全闸：默认只读、写许可、影子写、限幅限速、联锁、急停、看门狗、安全态、审计
  trace.py     报文记录（环形缓冲，10 分钟自动关，导出 CSV / pcap）
  adapter.py   进程外适配器协议 SDAP v1（WebSocket 拨入 / stdio 子进程）
  api.py       REST 接口
  faces/       协议服务端面孔（S7 / Modbus / OPC UA / SLMP / FINS / HTTP / 串口文本 / MQTT）：虚拟实训台、软 PLC 的 S7 服务端用
  builtin/     内置驱动

取法：devio.of(plant) → 这台工厂（运行中的 PlantRuntime 上那一份）的 PlantIO。分叉推演、实验、预热缓存里的工厂副本拿到 None，
结构上不可能写到实体设备（副本里的设备块一律跑虚拟替身）。

SimFactory 不是安全系统：急停、安全门、限位必须是硬线或实体 PLC 里的逻辑；这里的闸只是多几道保护。
"""
import weakref

_PLANTS: 'weakref.WeakKeyDictionary' = weakref.WeakKeyDictionary()
_SITE = None


def of(plant):
    """运行中工厂的 PlantIO；副本、离线工厂、没有接入层时为 None。"""
    if plant is None:
        return None
    try:
        return _PLANTS.get(plant)
    except TypeError:
        return None


def bind(plant, pio):
    _PLANTS[plant] = pio


def unbind(plant):
    try:
        _PLANTS.pop(plant, None)
    except TypeError:
        pass


def site():
    """本进程的现场配置（全部连接）。第一次取时建，按需从数据库读配置。"""
    global _SITE
    if _SITE is None:
        from .hub import Site
        _SITE = Site()
    return _SITE


def set_site(s):
    """测试用：换一个现场（例如不落盘的 Site(persist=False)）。"""
    global _SITE
    _SITE = s
    return s


def attach(rt):
    """工厂启动时调用：给运行时挂 PlantIO（PlantRuntime.devio）。"""
    from .plantio import PlantIO
    old = getattr(rt, 'devio', None)
    if old is not None:
        old.close()
    pio = PlantIO(rt)
    rt.devio = pio
    bind(rt.plant, pio)
    return pio


def detach(rt):
    pio = getattr(rt, 'devio', None)
    if pio is not None:
        pio.close()
        unbind(pio.plant)
    rt.devio = None
