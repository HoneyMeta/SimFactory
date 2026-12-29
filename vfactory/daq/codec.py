"""Data types, byte orders and Modbus frames of the acquisition gateway (no state, no I/O)."""
from __future__ import annotations

import math
import struct

ORDERS = ('ABCD', 'CDAB', 'BADC', 'DCBA')
# data type -> (registers, struct code); 'bit' = one bit of a register, 'bool' = a coil or a discrete input
DTYPES = {'bool': (1, None), 'bit': (1, None), 'int16': (1, '>h'), 'uint16': (1, '>H'), 'int32': (2, '>i'), 'uint32': (2, '>I'),
          'float32': (2, '>f'), 'float64': (4, '>d')}
AREAS = {'CO': 1, 'DI': 2, 'HR': 3, 'IR': 4}                  # memory area -> Modbus function code that reads it
FC_AREA = {v: k for k, v in AREAS.items()}
BIT_AREAS = ('CO', 'DI')


def regs_of(dtype):
    return DTYPES.get(dtype, (1, None))[0]


def reorder(data: bytes, order: str) -> bytes:
    """Bytes as they lie in the registers <-> big-endian bytes (the same operation both ways).
    ABCD nothing, CDAB registers in reverse, BADC the two bytes of every register swapped, DCBA both."""
    if order in ('BADC', 'DCBA'):
        data = b''.join(data[i:i + 2][::-1] for i in range(0, len(data), 2))
    if order in ('CDAB', 'DCBA'):
        data = b''.join(data[i:i + 2] for i in range(len(data) - 2, -1, -2))
    return data


def decode(data: bytes, dtype: str, order='ABCD', bit=0):
    """Register bytes -> number (before scale and offset). None: not a number."""
    if dtype == 'bool':
        return data[-1] & 1
    if dtype == 'bit':
        w = struct.unpack('>H', reorder(data[:2], order))[0]
        return (w >> (int(bit) & 15)) & 1
    n, code = DTYPES[dtype]
    v = struct.unpack(code, reorder(data[:n * 2], order))[0]
    if isinstance(v, float) and not math.isfinite(v):
        return None
    return v


def encode(value, dtype: str, order='ABCD') -> bytes:
    """Number -> register bytes; integers are rounded and clamped to their range (a real instrument does not wrap around)."""
    n, code = DTYPES[dtype]
    if code[1] in 'hHiI':
        bits = n * 16
        lo, hi = (-(1 << (bits - 1)), (1 << (bits - 1)) - 1) if code[1] in 'hi' else (0, (1 << bits) - 1)
        value = max(lo, min(hi, int(math.floor(float(value) + 0.5))))
    return reorder(struct.pack(code, value), order)


def crc16(data: bytes) -> bytes:
    c = 0xFFFF
    for b in data:
        c ^= b
        for _ in range(8):
            c = (c >> 1) ^ 0xA001 if c & 1 else c >> 1
    return struct.pack('<H', c)


def request_pdu(fc, addr, qty):
    return struct.pack('>BHH', fc, addr, qty)


def response_pdu(fc, data: bytes):
    return struct.pack('>BB', fc, len(data)) + data


def exception_pdu(fc, code):
    return struct.pack('>BB', fc | 0x80, code)


def tcp_adu(tid, unit, pdu):
    return struct.pack('>HHHB', tid & 0xFFFF, 0, len(pdu) + 1, unit) + pdu


def rtu_adu(unit, pdu):
    d = bytes([unit]) + pdu
    return d + crc16(d)


def hexs(b: bytes) -> str:
    return b.hex(' ').upper()


def pack_bits(bits):
    out = bytearray((len(bits) + 7) // 8)
    for i, v in enumerate(bits):
        if v:
            out[i // 8] |= 1 << (i % 8)
    return bytes(out)
