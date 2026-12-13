"""S7-1200 硬件组态（7.0，西门子写法）：CPU、信号板、信号模块的目录，自动分配的 I/Q 地址，下载前的范围检查。

自动地址（和博途默认一样）：
  CPU 本体   数字量 I0.0 / Q0.0 起；模拟量输入 IW64、IW66；1215C 的模拟量输出 QW64、QW66
  信号板     数字量 I4.0 / Q4.0；模拟量 IW80 / QW80
  信号模块   2 号槽数字量 I8.0 / Q8.0、模拟量 IW96 / QW96 起，每往后一个槽数字量 +4 字节、模拟量 +16 字节
设备组态 device = {"cpu": "c14", "board": "sb-di2dq2" | null, "modules": [{"slot": 2, "type": "di16"}], "sysmem": {...}, "clockmem": {...},
                  "retain_mb": 0, "on_error": "diag" | "stop", "ip": "192.168.0.1"}
"""
from ..i18n import _tr
from .addr import AREA_BYTES, parse as parse_addr

# id → (名称, 订货号示例, DI, DQ, AI, AQ, 最多信号模块数)
CPUS = {
    'c11': ('CPU 1211C DC/DC/DC', '6ES7 211-1AE40-0XB0', 6, 4, 2, 0, 0),
    'c12': ('CPU 1212C DC/DC/DC', '6ES7 212-1AE40-0XB0', 8, 6, 2, 0, 2),
    'c14': ('CPU 1214C DC/DC/DC', '6ES7 214-1AG40-0XB0', 14, 10, 2, 0, 8),
    'c15': ('CPU 1215C DC/DC/DC', '6ES7 215-1AG40-0XB0', 14, 10, 2, 2, 8),
}
# 信号板 id → (名称, DI, DQ, AI, AQ)
BOARDS = {
    'sb-di4': ('SB 1221 DI 4x24VDC', 4, 0, 0, 0),
    'sb-dq4': ('SB 1222 DQ 4x24VDC', 0, 4, 0, 0),
    'sb-di2dq2': ('SB 1223 DI 2x24VDC / DQ 2x24VDC', 2, 2, 0, 0),
    'sb-ai1': ('SB 1231 AI 1x12bit', 0, 0, 1, 0),
    'sb-aq1': ('SB 1232 AQ 1x12bit', 0, 0, 0, 1),
}
# 信号模块 id → (名称, 订货号示例, DI, DQ, AI, AQ)
MODULES = {
    'di8': ('SM 1221 DI 8x24VDC', '6ES7 221-1BF32-0XB0', 8, 0, 0, 0),
    'di16': ('SM 1221 DI 16x24VDC', '6ES7 221-1BH32-0XB0', 16, 0, 0, 0),
    'dq8': ('SM 1222 DQ 8x24VDC', '6ES7 222-1BF32-0XB0', 0, 8, 0, 0),
    'dq16': ('SM 1222 DQ 16x24VDC', '6ES7 222-1BH32-0XB0', 0, 16, 0, 0),
    'di16dq16': ('SM 1223 DI 16x24VDC / DQ 16x24VDC', '6ES7 223-1BL32-0XB0', 16, 16, 0, 0),
    'ai4': ('SM 1231 AI 4x13bit', '6ES7 231-4HD32-0XB0', 0, 0, 4, 0),
    'aq2': ('SM 1232 AQ 2x14bit', '6ES7 232-4HB32-0XB0', 0, 0, 0, 2),
    'ai4aq2': ('SM 1234 AI 4x13bit / AQ 2x14bit', '6ES7 234-4HE32-0XB0', 0, 0, 4, 2),
}
ALIASES = {'1211c': 'c11', '1212c': 'c12', '1214c': 'c14', '1215c': 'c15', 'di16/dq16': 'di16dq16', 'ai4/aq2': 'ai4aq2'}
ANALOG_FULL = 27648            # 西门子模拟量满量程


def norm_id(x, table):
    s = str(x or '').strip().lower()
    s = ALIASES.get(s, s)
    if s in table:
        return s
    base = s.split('-')[0] if table is CPUS else s     # c14-dc / c14-ac → c14
    return base if base in table else None


def catalog():
    """GET /api/plc/hw。"""
    cpus = []
    for k, (nm, mlfb, di, dq, ai, aq, slots) in CPUS.items():
        rows = _onboard(k)
        cpus.append({'id': k, 'name': nm, 'mlfb': mlfb, 'di': di, 'dq': dq, 'ai': ai, 'aq': aq, 'slots': slots,
                     'i': [r['start'] + '..' + r['end'] for r in rows if r['area'] == 'I'],
                     'q': [r['start'] + '..' + r['end'] for r in rows if r['area'] == 'Q']})
    boards = [{'id': k, 'name': v[0], 'di': v[1], 'dq': v[2], 'ai': v[3], 'aq': v[4]} for k, v in BOARDS.items()]
    mods = [{'id': k, 'name': v[0], 'mlfb': v[1], 'di': v[2], 'dq': v[3], 'ai': v[4], 'aq': v[5]} for k, v in MODULES.items()]
    return {'cpus': cpus, 'boards': boards, 'modules': mods, 'slots': {'first': 2, 'last': 9},
            'rules': {'onboard': 'I0.0 / Q0.0, IW64', 'board': 'I4.0 / Q4.0, IW80 / QW80', 'module': _tr('2 号槽 I8.0 / IW96 起，每槽数字量 +4 字节、模拟量 +16 字节')}}


def _dig_rows(area, byte0, n, slot, typ, name, kind):
    if n <= 0:
        return []
    last = n - 1
    return [{'slot': slot, 'type': typ, 'name': name, 'area': area, 'kind': kind, 'start': f'%{area}{byte0}.0',
             'end': f'%{area}{byte0 + last // 8}.{last % 8}', 'bytes': (byte0, byte0 + last // 8), 'count': n}]


def _ana_rows(area, byte0, n, slot, typ, name, kind):
    if n <= 0:
        return []
    return [{'slot': slot, 'type': typ, 'name': name, 'area': area, 'kind': kind, 'start': f'%{area}W{byte0}',
             'end': f'%{area}W{byte0 + 2 * (n - 1)}', 'bytes': (byte0, byte0 + 2 * n - 1), 'count': n}]


def _onboard(cpu):
    nm, _m, di, dq, ai, aq, _s = CPUS[cpu]
    return (_dig_rows('I', 0, di, 1, cpu, nm, 'DI') + _dig_rows('Q', 0, dq, 1, cpu, nm, 'DQ') +
            _ana_rows('I', 64, ai, 1, cpu, nm, 'AI') + _ana_rows('Q', 64, aq, 1, cpu, nm, 'AQ'))


def layout(device):
    """设备组态 → ({rows: [{slot, type, name, area, kind, start, end}], errors: [...]})。"""
    rows, errors = [], []
    dev = device or {}
    cpu = norm_id(dev.get('cpu'), CPUS)
    if cpu is None:
        return {'rows': [], 'errors': [_tr('不认识的 CPU：{cpu}（可选 1211C、1212C、1214C、1215C）', cpu=dev.get('cpu'))]}
    rows += _onboard(cpu)
    b = dev.get('board')
    if b:
        bid = norm_id(b, BOARDS)
        if bid is None:
            errors.append(_tr('不认识的信号板：{b}', b=b))
        else:
            nm, di, dq, ai, aq = BOARDS[bid]
            rows += (_dig_rows('I', 4, di, 1, bid, nm, 'DI') + _dig_rows('Q', 4, dq, 1, bid, nm, 'DQ') +
                     _ana_rows('I', 80, ai, 1, bid, nm, 'AI') + _ana_rows('Q', 80, aq, 1, bid, nm, 'AQ'))
    maxs = CPUS[cpu][6]
    seen = set()
    for m in dev.get('modules') or []:
        if not isinstance(m, dict):
            continue
        try:
            slot = int(m.get('slot'))
        except (TypeError, ValueError):
            errors.append(_tr('信号模块的槽号不对：{s}', s=m.get('slot')))
            continue
        mid = norm_id(m.get('type'), MODULES)
        if mid is None:
            errors.append(_tr('{slot} 号槽：不认识的信号模块 {t}', slot=slot, t=m.get('type')))
            continue
        if slot < 2 or slot > 1 + maxs:
            errors.append(_tr('{cpu} 只能扩展 {n} 个信号模块（槽 2~{last}），{slot} 号槽不行', cpu=CPUS[cpu][0], n=maxs, last=1 + maxs, slot=slot)
                          if maxs else _tr('{cpu} 不能扩展信号模块', cpu=CPUS[cpu][0]))
            continue
        if slot in seen:
            errors.append(_tr('{slot} 号槽放了两个模块', slot=slot))
            continue
        seen.add(slot)
        nm, _mlfb, di, dq, ai, aq = MODULES[mid]
        d0, a0 = 8 + (slot - 2) * 4, 96 + (slot - 2) * 16
        rows += (_dig_rows('I', d0, di, slot, mid, nm, 'DI') + _dig_rows('Q', d0, dq, slot, mid, nm, 'DQ') +
                 _ana_rows('I', a0, ai, slot, mid, nm, 'AI') + _ana_rows('Q', a0, aq, slot, mid, nm, 'AQ'))
    rows.sort(key=lambda r: (r['slot'], r['area'], r['bytes'][0]))
    return {'rows': rows, 'errors': errors}


def _covered(rows, area, b0, b1):
    return any(r['area'] == area and r['bytes'][0] <= b0 and b1 <= r['bytes'][1] for r in rows)


def disp(a):
    """地址的西门子写法：%IX20.0 → %I20.0（字节、字、双字不变）。"""
    return f'%{a.area}{a.byte}.{a.bit}' if a.size == 'X' and a.area in ('I', 'Q', 'M') else a.norm


def check(compiled, device, io=None):
    """下载前检查：组态本身、程序用到的 I/Q 地址有没有对应的硬件、系统 / 时钟存储器字节和程序冲突。
    → [{level: 'error'|'warning'|'info', code, msg, addr?}]。没有组态（device 为空）时不检查地址（6.0 的行为）。"""
    out = []
    if not device:
        return out
    lay = layout(device)
    for e in lay['errors']:
        out.append({'level': 'error', 'code': 'hw', 'msg': e})
    rows = lay['rows']
    used = set()
    if compiled is not None:
        used |= set(compiled.used_addrs or {})
        used |= {s.addr for s in compiled.syms if s.addr}
    for e in io or []:
        a = parse_addr(e.get('addr') or '')
        if a is not None:
            used.add(a.norm)
    missing = []
    for t in sorted(used):
        a = parse_addr(t)
        if a is None or a.area not in ('I', 'Q'):
            continue
        n = max(1, {'X': 0, 'B': 1, 'W': 2, 'D': 4, 'L': 8}[a.size])
        if not _covered(rows, a.area, a.byte, a.byte + n - 1):
            missing.append(disp(a))
    for t in missing[:20]:
        out.append({'level': 'warning', 'code': 'no_hw', 'addr': t,
                    'msg': _tr('{addr} 没有对应的硬件（组态里没有这个通道）：程序能读写过程映像，但不会连到任何端子', addr=t)})
    m_used = set()
    if compiled is not None:
        for t in used:
            a = parse_addr(t)
            if a is not None and a.area == 'M':
                n = max(1, {'X': 0, 'B': 1, 'W': 2, 'D': 4, 'L': 8}[a.size])
                m_used |= set(range(a.byte, a.byte + n))
    bytes_ = {}
    for key, what in (('sysmem', _tr('系统存储器字节')), ('clockmem', _tr('时钟存储器字节'))):
        c = device.get(key) or {}
        if not c.get('enable'):
            continue
        try:
            b = int(c.get('byte') or 0)
        except (TypeError, ValueError):
            b = -1
        if not 0 <= b < AREA_BYTES['M']:
            out.append({'level': 'error', 'code': key, 'msg': _tr('{what}的地址 MB{b} 超出范围', what=what, b=c.get('byte'))})
            continue
        if b in bytes_:
            out.append({'level': 'error', 'code': key, 'msg': _tr('系统存储器和时钟存储器不能用同一个字节 MB{b}', b=b)})
        bytes_[b] = what
        if b in m_used:
            out.append({'level': 'warning', 'code': key, 'msg': _tr('程序也在写 MB{b}，而它是{what}：每个扫描开始时会被 CPU 改掉', b=b, what=what)})
    try:
        rb = int(device.get('retain_mb') or 0)
    except (TypeError, ValueError):
        rb = -1
    if rb < 0 or rb > AREA_BYTES['M']:
        out.append({'level': 'error', 'code': 'retain', 'msg': _tr('保持型位存储器字节数 {n} 不对（0~{m}）', n=device.get('retain_mb'), m=AREA_BYTES['M'])})
    return out
