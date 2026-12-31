"""Catalog entries of the acquisition training (registered into control/catalog.py at import time; the sim classes are in parts.py).

  daq_gateway   the collection gateway of an acquisition task; its configuration (params.work) is what the student hands in
  field_device  a field instrument the gateway reads; what it measures and its register map come from the task (params.task of the gateway)
Neither has PLC inputs or outputs: they talk through the gateway only.
"""
from __future__ import annotations

P = lambda label, t, default, unit='', help='', **kw: {'label': label, 't': t, 'default': default, 'unit': unit, 'help': help, **kw}  # noqa: E731

KINDS = {'compressor': '空压机', 'pump_drive': '水泵变频器', 'meter': '电力仪表', 'cold_room': '冷库温控仪', 'flow': '流量计', 'climate': '温湿度变送器',
         'filler': '灌装机', 'vibration': '无线振动传感器', 'moulding': '注塑机', 'water': '智能水表', 'hot_water': '热水站', 'mixer': '搅拌罐', 'chiller': '冷水机'}       # process model (field.MODELS) -> label

TYPES = {
    'daq_gateway': {'label': '数据采集网关', 'cat': '电气', 'size': [0.8, 0.4],
                    'params': {'task': P('采集任务', 'text', '', help='采集任务的编号，现场有哪些设备由它决定'),
                               'work': P('采集配置', 'json', {}, help='连接和点表，在数据采集网关窗口里配置，自动维护')},
                    'help': '数据采集练习用的虚拟网关：在"数据采集网关"窗口里建连接、配点表，读现场设备的数据。没有 PLC 点位'},
    'field_device': {'label': '现场仪表', 'cat': '电气', 'size': [0.9, 0.7],
                     'params': {'kind': P('设备种类', 'enum', 'meter', options=KINDS),
                                'link': P('通信方式', 'enum', 'net', options={'net': '以太网', 'rs485': 'RS485 串口', 'air': '无线'})},
                     'help': '数据采集练习里的一台现场设备，由数据采集网关读取。测量值和寄存器表在采集任务里'},
}
PREFIX = {'daq_gateway': 'GW', 'field_device': 'FD'}


def register(K):
    """K: the globals of control/catalog.py."""
    K['COMP_TYPES'].update(TYPES)
    K['ID_PREFIX'].update(PREFIX)
    for t in TYPES:
        K['EXT_SIGNALS'][t] = lambda c: {'in': [], 'out': []}
        K['EXT_FAULTS'][t] = []
