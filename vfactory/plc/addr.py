"""PLC addresses, shared by the compiler, the runtime, the S7 server and the S7 driver (7.0).

Two spellings:
  IEC      %IX0.0  %I0.0  %QW2  %MD4  %ML8  %DB1.DBX0.0  %DB1.DBW2  (the soft PLC's canonical form, the I/O tables use it)
  S7       I0.0  Q0.1  M10.2  IB0  IW64  QD4  MW10  DB1.DBX0.0  DB1.DBW2  (TIA tags, the S7 driver, the force table; E/A accepted)
A trailing ':P' (peripheral access, I0.0:P) is accepted by parse() and reported in Addr.periph.

Every area is byte addressed (also in the IEC dialect): MW10 = MB10 (high byte) + MB11 (low byte), big-endian; MX10.0 is bit 0 of MB10.
"""
import re
import struct
from collections import namedtuple

AREA = {'I': 0x81, 'E': 0x81, 'Q': 0x82, 'A': 0x82, 'M': 0x83, 'DB': 0x84}
AREA_OF_CODE = {0x81: 'I', 0x82: 'Q', 0x83: 'M', 0x84: 'DB'}
SIZE = {'X': 0, 'B': 1, 'W': 2, 'D': 4}             # S7 driver / face (no L)
NBYTES = {'X': 0, 'B': 1, 'W': 2, 'D': 4, 'L': 8}
AREA_BYTES = {'I': 1024, 'Q': 1024, 'M': 8192}      # S7-1200 process image and bit memory

# area, db, byte, bit (None for B/W/D/L), size X/B/W/D/L, periph
Addr = namedtuple('Addr', 'norm area db byte bit size periph')

_IEC = re.compile(r'(?i)%([IQM])([XBWDL]?)(\d+)(?:\.(\d+))?(:P)?')
_IEC_DB = re.compile(r'(?i)%?DB(\d+)\.DB([XBWDL])(\d+)(?:\.(\d+))?')
_S7_BIT = re.compile(r'(?i)([IEQAM])(\d+)\.(\d+)(:P)?')
_S7_WRD = re.compile(r'(?i)([IEQAM])([BWDL])(\d+)(:P)?')
_S7_AREA = {'I': 'I', 'E': 'I', 'Q': 'Q', 'A': 'Q', 'M': 'M'}


def _mk(area, db, size, n, bit, periph=False):
    if size == 'X':
        if bit is None or bit > 7:
            return None
        norm = f'%DB{db}.DBX{n}.{bit}' if area == 'DB' else f'%{area}X{n}.{bit}'
    else:
        if bit is not None:
            return None
        norm = f'%DB{db}.DB{size}{n}' if area == 'DB' else f'%{area}{size}{n}'
    return Addr(norm, area, db, n, bit, size, bool(periph))


def parse(text, bare=False):
    """'%IX0.0' / '%I0.0' / '%MW10' / '%DB1.DBW2' (and with bare=True 'I0.0', 'MW10', 'DB1.DBX0.0', 'E0.0') → Addr, else None."""
    s = str(text or '').strip().replace(' ', '')
    m = _IEC.fullmatch(s)
    if m:
        area, size, n, bit = m.group(1).upper(), (m.group(2) or '').upper(), int(m.group(3)), m.group(4)
        if not size:
            size = 'X' if bit is not None else 'W'
        return _mk(area, 0, size, n, int(bit) if bit is not None else None, m.group(5))
    m = _IEC_DB.fullmatch(s)
    if m and (s.startswith('%') or bare):
        size, bit = m.group(2).upper(), m.group(4)
        return _mk('DB', int(m.group(1)), size, int(m.group(3)), int(bit) if bit is not None else None)
    if bare:
        m = _S7_BIT.fullmatch(s)
        if m:
            return _mk(_S7_AREA[m.group(1).upper()], 0, 'X', int(m.group(2)), int(m.group(3)), m.group(4))
        m = _S7_WRD.fullmatch(s)
        if m:
            return _mk(_S7_AREA[m.group(1).upper()], 0, m.group(2).upper(), int(m.group(3)), None, m.group(4))
    return None


def norm_addr(text):
    """6.0 form: '%I0.0' → ('%IX0.0', 'I', 'X', 0, 0); DB addresses give area 'DB<n>'. Not an address → None."""
    a = parse(text)
    if a is None:
        return None
    return a.norm, (f'DB{a.db}' if a.area == 'DB' else a.area), a.size, a.byte, a.bit


def size_of(norm):
    """Width letter of a canonical address ('%IX0.0' → 'X', '%DB1.DBW2' → 'W'); None if not an address."""
    a = parse(norm)
    return a.size if a else None


def s7_name(text):
    """Canonical address → S7 spelling ('%IX0.0' → 'I0.0', '%MW10' → 'MW10', '%DB1.DBX0.0' → 'DB1.DBX0.0'); '' if not one."""
    a = parse(text, bare=True)
    if a is None:
        return ''
    if a.area == 'DB':
        return a.norm[1:]
    return f'{a.area}{a.byte}.{a.bit}' if a.size == 'X' else f'{a.area}{a.size}{a.byte}'


def parse_s7(a):
    """S7 driver form → (area code, DB number, byte, bit or None, size X/B/W/D). Raises ValueError."""
    p = parse(a, bare=True)
    if p is None or p.size == 'L':
        from ..i18n import _tr
        raise ValueError(_tr('S7 地址写法不对：{a}（例：I0.0、Q0.1、M10.2、MW10、DB1.DBX0.0、DB1.DBW2、DB1.DBD4）', a=a))
    return AREA[p.area], p.db, p.byte, p.bit, p.size


def encode(t, size, v):
    if size == 'B':
        return bytes([int(v or 0) & 0xFF])
    if size == 'W':
        return struct.pack('>H', int(v or 0) & 0xFFFF)
    if size == 'L':
        if t in ('REAL', 'LREAL'):
            return struct.pack('>d', float(v or 0))
        return struct.pack('>Q', int(v or 0) & 0xFFFFFFFFFFFFFFFF)
    if t in ('REAL', 'LREAL'):
        return struct.pack('>f', float(v or 0))
    return struct.pack('>I', int(v or 0) & 0xFFFFFFFF)


def decode(t, size, b):
    if size == 'B':
        return b[0]
    if size == 'W':
        x = struct.unpack('>H', b[:2])[0]
        return x - 65536 if t in ('INT',) and x > 32767 else x
    if size == 'L':
        if t in ('REAL', 'LREAL'):
            return struct.unpack('>d', b[:8])[0]
        x = struct.unpack('>Q', b[:8])[0]
        return x - (1 << 64) if t in ('LINT',) and x >= 1 << 63 else x
    if t in ('REAL', 'LREAL'):
        return struct.unpack('>f', b[:4])[0]
    x = struct.unpack('>I', b[:4])[0]
    return x - (1 << 32) if t == 'DINT' and x >= 1 << 31 else x
