"""驱动共用的小工具：读计划合并、配置 Schema 片段。"""
from ...i18n import _tr


def merge_spans(items, gap=8, maxlen=120):
    """items [(键, 起始, 长度, 载荷)] → [(键, 起始, 长度, [载荷…])]：同键地址相近的合并成一次读。"""
    by = {}
    for key, start, n, payload in items:
        by.setdefault(key, []).append((start, start + max(1, n), payload))
    out = []
    for key, rs in by.items():
        rs.sort(key=lambda r: r[0])
        s, e, pl = rs[0][0], rs[0][1], [rs[0][2]]
        for a, b, p in rs[1:]:
            if a <= e + gap and b - s <= maxlen:
                e = max(e, b)
                pl.append(p)
            else:
                out.append((key, s, e - s, pl))
                s, e, pl = a, b, [p]
        out.append((key, s, e - s, pl))
    return out


HOST = {'type': 'string', 'title': '设备地址（IP 或主机名）', 'x-order': 1}


def port(default):
    return {'type': 'integer', 'title': _tr('端口'), 'default': default, 'minimum': 1, 'maximum': 65535, 'x-order': 2}
