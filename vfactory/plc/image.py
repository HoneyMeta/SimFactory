"""Byte image of the soft PLC (7.0): I, Q, M and non-optimized DBs, shared with the S7 server face.

S7Memory stores bytes per (area code, DB number); devio/faces/s7.py re-exports it. The compiler turns every
absolute access into a closure over the PLC memory `m` (m.I / m.Q / m.M are the I, Q and M bytearrays of m.img,
DBs are m.A[(0x84, n)]), so compiled code stays shared between memory copies.
Big-endian; Real is IEEE single precision, LReal double; integers wrap to the width of the address.
"""
from __future__ import annotations

import struct

from .addr import AREA, AREA_BYTES, NBYTES, decode, encode, parse_s7

AREA_SIZE = {0x81: AREA_BYTES['I'], 0x82: AREA_BYTES['Q'], 0x83: AREA_BYTES['M']}


class S7Error(Exception):
    def __init__(self, code):
        super().__init__(hex(code))
        self.code = code


class S7Memory:
    def __init__(self, dbs=None, db_size=1024):
        self.areas: dict = {(a, 0): bytearray(n) for a, n in AREA_SIZE.items()}
        self.db_size = db_size
        for d in dbs or ():
            self.declare_db(d)

    def declare_db(self, db, size=None):
        key = (0x84, int(db))
        if key not in self.areas:
            self.areas[key] = bytearray(size or self.db_size)
        return self.areas[key]

    def _buf(self, area, db):
        b = self.areas.get((area, db if area == 0x84 else 0))
        if b is None:
            raise S7Error(0x0A)
        return b

    def read(self, area, db, start, n) -> bytes:
        b = self._buf(area, db)
        if start < 0 or start + n > len(b):
            raise S7Error(0x05)
        return bytes(b[start:start + n])

    def write(self, area, db, start, data):
        b = self._buf(area, db)
        if start < 0 or start + len(data) > len(b):
            raise S7Error(0x05)
        b[start:start + len(data)] = data

    def write_bit(self, area, db, byte, bit, v):
        b = self._buf(area, db)
        if byte < 0 or byte >= len(b):
            raise S7Error(0x05)
        if v:
            b[byte] |= 1 << bit
        else:
            b[byte] &= ~(1 << bit) & 0xFF

    # by address string (training bench, soft PLC mapping)
    def get(self, addr, dtype='BOOL'):
        a, db, byte, bit, size = parse_s7(addr)
        if a == 0x84:
            self.declare_db(db)
        if size == 'X':
            return bool((self.read(a, db, byte, 1)[0] >> bit) & 1)
        return decode(dtype.upper(), size, self.read(a, db, byte, NBYTES[size]))

    def set(self, addr, dtype, value):
        a, db, byte, bit, size = parse_s7(addr)
        if a == 0x84:
            self.declare_db(db)
        if size == 'X':
            self.write_bit(a, db, byte, bit, bool(value))
        else:
            self.write(a, db, byte, encode(dtype.upper(), size, value))


# ---------------------------------------------------------------- typed accessors (compiler / runtime)
SIGNED = {'SINT', 'INT', 'DINT', 'LINT', 'TIME', 'ANY_INT'}
TYPE_BYTES = {'BOOL': 0, 'BYTE': 1, 'SINT': 1, 'USINT': 1, 'CHAR': 1, 'INT': 2, 'UINT': 2, 'WORD': 2, 'DINT': 4, 'UDINT': 4, 'DWORD': 4,
              'REAL': 4, 'TIME': 4, 'LINT': 8, 'ULINT': 8, 'LWORD': 8, 'LREAL': 8}
_U = {1: struct.Struct('>B'), 2: struct.Struct('>H'), 4: struct.Struct('>I'), 8: struct.Struct('>Q')}
_S = {1: struct.Struct('>b'), 2: struct.Struct('>h'), 4: struct.Struct('>i'), 8: struct.Struct('>q')}
_F = {4: struct.Struct('>f'), 8: struct.Struct('>d')}
_FLT_MAX = 3.4028234663852886e38
_TINY = {4: 1.1754943508222875e-38, 8: 2.2250738585072014e-308}     # smallest normal REAL / LREAL


def _f4(v):
    """写进 4 字节 REAL：超出范围 → ±无穷大（和真实 PLC 一样），不抛 OverflowError。"""
    v = float(v)
    if -_FLT_MAX <= v <= _FLT_MAX or v != v:
        return v
    try:
        _F[4].pack(v)
        return v
    except OverflowError:
        return float('inf') if v > 0 else float('-inf')


def area_key(area, db=0):
    return (AREA[area], int(db) if area == 'DB' else 0)


def width_problem(size, typ):
    """'' when type typ can live at an address of width size (X/B/W/D/L), else the reason (Chinese, translated by caller)."""
    if typ == 'BOOL':
        return '' if size == 'X' else 'bool'
    if size == 'X':
        return 'bit'
    if typ in ('REAL', 'LREAL'):
        return '' if NBYTES[size] == TYPE_BYTES[typ] else 'real'
    if typ not in TYPE_BYTES:
        return 'type'
    return ''


def _buf_getter(area, db):
    if area == 'I':
        return lambda m: m.I
    if area == 'Q':
        return lambda m: m.Q
    if area == 'M':
        return lambda m: m.M
    k = area_key(area, db)
    return lambda m, k=k: m.A[k]


def getter(area, db, byte, bit, size, typ):
    """Read closure fn(m) for a fixed address. typ = declared (elementary) type."""
    if size == 'X':
        mask = 1 << bit
        if area == 'I':
            return lambda m, n=byte, k=mask: (m.I[n] & k) != 0
        if area == 'Q':
            return lambda m, n=byte, k=mask: (m.Q[n] & k) != 0
        if area == 'M':
            return lambda m, n=byte, k=mask: (m.M[n] & k) != 0
        key = area_key(area, db)
        return lambda m, n=byte, k=mask, key=key: (m.A[key][n] & k) != 0
    w = NBYTES[size]
    buf = _buf_getter(area, db)
    if typ in ('REAL', 'LREAL'):
        f = _F[w].unpack_from

        def gr(m, n=byte, f=f, buf=buf, lo=_TINY[w]):
            x = f(buf(m), n)[0]
            return 0.0 if x and -lo < x < lo else x      # subnormal reads as 0 (S7-1500)
        return gr
    st = (_S if typ in SIGNED else _U)[w]
    f = st.unpack_from
    if typ in TYPE_BYTES and TYPE_BYTES[typ] < w:          # e.g. INT at %MD: read the whole width, then wrap to the type
        from .compiler import wrapper
        wr = wrapper(typ)
        return lambda m, n=byte, f=f, buf=buf, wr=wr: wr(f(buf(m), n)[0])
    if area == 'I':
        return lambda m, n=byte, f=f: f(m.I, n)[0]
    if area == 'Q':
        return lambda m, n=byte, f=f: f(m.Q, n)[0]
    if area == 'M':
        return lambda m, n=byte, f=f: f(m.M, n)[0]
    return lambda m, n=byte, f=f, buf=buf: f(buf(m), n)[0]


def setter(area, db, byte, bit, size, typ):
    """Write closure fn(m, v) for a fixed address; v is already wrapped to the declared type."""
    if size == 'X':
        mask, inv = 1 << bit, ~(1 << bit) & 0xFF
        if area == 'I':
            def si(m, v, n=byte, k=mask, inv=inv):
                if v:
                    m.I[n] |= k
                else:
                    m.I[n] &= inv
            return si
        if area == 'Q':
            def sq(m, v, n=byte, k=mask, inv=inv):
                if v:
                    m.Q[n] |= k
                else:
                    m.Q[n] &= inv
            return sq
        if area == 'M':
            def sm(m, v, n=byte, k=mask, inv=inv):
                if v:
                    m.M[n] |= k
                else:
                    m.M[n] &= inv
            return sm
        key = area_key(area, db)

        def sdb(m, v, n=byte, k=mask, inv=inv, key=key):
            b = m.A[key]
            if v:
                b[n] |= k
            else:
                b[n] &= inv
        return sdb
    w = NBYTES[size]
    buf = _buf_getter(area, db)
    if typ in ('REAL', 'LREAL'):
        p = _F[w].pack_into
        fv = _f4 if w == 4 else float
        return lambda m, v, n=byte, p=p, buf=buf, fv=fv: p(buf(m), n, fv(v))
    p = _U[w].pack_into
    mask = (1 << (8 * w)) - 1
    return lambda m, v, n=byte, p=p, buf=buf, mask=mask: p(buf(m), n, int(v) & mask)


def dyn_getter(buf, typ):
    """fn(m, byte_offset, bit) for computed offsets (arrays in non-optimized DBs). buf = fn(m) → bytearray."""
    if typ == 'BOOL':
        return lambda m, n, b: (buf(m)[n] >> b) & 1 == 1
    w = TYPE_BYTES[typ]
    if typ in ('REAL', 'LREAL'):
        f = _F[w].unpack_from

        def gr(m, n, b, f=f, lo=_TINY[w]):
            x = f(buf(m), n)[0]
            return 0.0 if x and -lo < x < lo else x      # subnormal reads as 0
        return gr
    f = (_S if typ in SIGNED else _U)[w].unpack_from
    return lambda m, n, b: f(buf(m), n)[0]


def dyn_setter(buf, typ):
    if typ == 'BOOL':
        def s(m, n, b, v):
            x = buf(m)
            if v:
                x[n] |= 1 << b
            else:
                x[n] &= ~(1 << b) & 0xFF
        return s
    w = TYPE_BYTES[typ]
    if typ in ('REAL', 'LREAL'):
        p = _F[w].pack_into
        fv = _f4 if w == 4 else float
        return lambda m, n, b, v: p(buf(m), n, fv(v))
    p = _U[w].pack_into
    mask = (1 << (8 * w)) - 1
    return lambda m, n, b, v: p(buf(m), n, int(v) & mask)
