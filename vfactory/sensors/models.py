"""Sensor part numbers of the sensor bench (7.0 S9) and the detection physics behind them.

A part number fixes the component type and its rated values; what the student may still set (sensitivity, mounting gap,
light-on / dark-on, NO / NC, PNP / NPN) is decided per station (bench.py). Figures marked "review" are textbook values a
technician should check against real data sheets:

  inductive    reach = Sn x k(metal) x 0.81: 0.81 Sn is the assured operating distance Sa (real units switch between 0.9 and
               1.1 Sn, minus 10 % for temperature and supply), so a target inside 0.81 Sn is always seen. Correction factors k
               (review): mild steel 1, stainless 0.7, brass 0.45, aluminium 0.4, copper 0.3. Only metal is seen.
  capacitive   reach = Sn x k(material) x 0.81; k (review): metal and water 1, glass 0.6, plastic 0.5, wood and rubber 0.4,
               paper / carton 0.3.
  diffuse      excess gain = sensitivity setting x reflectance / distance to the nearest surface on the beam (a part, else the
               station's background 'bg' with 'bg_refl'). Seen at >= 1; the received signal varies +-10 % from scan to scan,
               so between 0.9 and 1.1 the output chatters (the stability lamp is off there). Boxes, totes and pallets show the
               sensor a flat face, other parts a round one. Reflectance relative to white paper (review): white 1, yellow 0.9,
               orange 0.8, red 0.7, green 0.6, blue 0.55, grey 0.5, brown carton 0.4, black 0.25, clear plastic 0.1, shiny
               metal 0.2 (a mirror-like surface sends the light away from the receiver).
  retro        beam to a reflector at the station's beam length; detected when the beam is broken. A shiny part sends the
               light back like the reflector (missed) unless the sensor has a polarising filter; a clear bottle lets the
               light through (missed) unless it is a clear-object sensor. A beam longer than the rated range never gets
               light back: the output stays on (review: real margin curves are not linear).
  through      separate emitter and receiver: shiny parts are seen, clear bottles are not.
Part attributes (emitter templates): material metal / plastic / glass / wood / rubber / paper / water; alloy steel / stainless /
aluminium / brass / copper (metal parts); finish 'shiny'; clear true (transparent PET or glass); color (diffuse reflectance).
"""
from __future__ import annotations

import math

SA = 0.81                   # assured operating distance / Sn
BLIND = 0.010               # diffuse blind zone in front of the lens, m (review)
UNSTABLE = (0.9, 1.1)       # diffuse excess gain band shown as unstable (stability lamp off)
NOISE = 0.10                # diffuse: the received signal varies +-10 % from scan to scan (part surface, vibration; review). Real
                            # units add a switching hysteresis of a few % which is left out: a marginal setting must show chatter
FLAT = ('box', 'tote', 'pallet')   # parts with a flat face towards a side-mounted sensor (others are round)
K_IND = {'steel': 1.0, 'stainless': 0.7, 'brass': 0.45, 'aluminium': 0.4, 'copper': 0.3}
K_CAP = {'metal': 1.0, 'water': 1.0, 'glass': 0.6, 'plastic': 0.5, 'rubber': 0.4, 'wood': 0.4, 'paper': 0.3}
REFL = {'white': 1.0, 'yellow': 0.9, 'orange': 0.8, 'red': 0.7, 'green': 0.6, 'blue': 0.55, 'grey': 0.5, 'gray': 0.5, 'brown': 0.4,
        'black': 0.25}
REFL_CLEAR, REFL_SHINY = 0.1, 0.2        # shiny: the mirror-like surface sends the light away from the receiver (review)

# Part numbers. 'label' is Chinese source text (English through vfactory/locale/en.json). params go into the component;
# range_max: the sensitivity (diffuse sensing distance) can be set from 0 up to this; rated: retro / through-beam range.
MODELS = {
    'IND-M12-4': {'type': 'inductive', 'label': '电感式接近开关 M12 齐平安装 Sn = 4 mm', 'params': {'range': 0.004}},
    'IND-M18-8': {'type': 'inductive', 'label': '电感式接近开关 M18 齐平安装 Sn = 8 mm', 'params': {'range': 0.008}},
    'IND-M30-15': {'type': 'inductive', 'label': '电感式接近开关 M30 齐平安装 Sn = 15 mm', 'params': {'range': 0.015}},
    'CAP-M18-8': {'type': 'capacitive', 'label': '电容式接近开关 M18 Sn = 8 mm', 'params': {'range': 0.008}},
    'CAP-M30-20': {'type': 'capacitive', 'label': '电容式接近开关 M30 Sn = 20 mm', 'params': {'range': 0.020}},
    'PD-300': {'type': 'diffuse_sensor', 'label': '漫反射光电开关，检测距离 0–300 mm 可调', 'params': {}, 'range_max': 0.3},
    'PD-1000': {'type': 'diffuse_sensor', 'label': '漫反射光电开关，检测距离 0–1000 mm 可调', 'params': {}, 'range_max': 1.0},
    'PR-3M': {'type': 'retro_sensor', 'label': '反射板式光电开关 3 m（普通型）', 'params': {'beam': 'retro', 'polar': False, 'clear': False}, 'rated': 3.0},
    'PR-3M-P': {'type': 'retro_sensor', 'label': '反射板式光电开关 3 m（带偏振滤镜）', 'params': {'beam': 'retro', 'polar': True, 'clear': False}, 'rated': 3.0},
    'PR-2M-C': {'type': 'retro_sensor', 'label': '透明体检测光电开关 2 m（反射板式，带偏振滤镜）', 'params': {'beam': 'retro', 'polar': True, 'clear': True},
                'rated': 2.0},
    'PT-10M': {'type': 'retro_sensor', 'label': '对射式光电开关 10 m（发射器 + 接收器）', 'params': {'beam': 'through', 'polar': False, 'clear': False},
               'rated': 10.0},
}
KINDS = {'inductive': 'prox', 'capacitive': 'prox', 'diffuse_sensor': 'diffuse', 'retro_sensor': 'beam'}


def _f(v, d=0.0):
    try:
        return float(v)
    except (TypeError, ValueError):
        return d


def attrs(p):
    a = getattr(p, 'attrs', None)
    return a if isinstance(a, dict) else {}


def is_clear(p):
    return bool(attrs(p).get('clear'))


def is_shiny(p):
    return str(attrs(p).get('finish') or '') == 'shiny'


def k_inductive(p):
    if str(p.material) != 'metal':
        return 0.0
    return K_IND.get(str(attrs(p).get('alloy') or 'steel'), 1.0)


def k_capacitive(p):
    return K_CAP.get(str(p.material), 0.5)


def reflectance(p):
    if is_clear(p):
        return REFL_CLEAR
    if is_shiny(p):
        return REFL_SHINY
    return REFL.get(str(p.color), 0.6)


def face_distance(lx, ly, r, flat=False):
    """Distance along the sensor axis (local -y from the face at the local origin) to the surface of a part of radius (half width) r
    centred at (lx, ly): round, or with a flat face towards the sensor; None when the axis misses the part or the part is behind the
    face. Negative: the part overlaps the face."""
    if abs(lx) >= r or ly > r:
        return None
    if flat:
        return -ly - r
    return -ly - math.sqrt(max(0.0, r * r - lx * lx))


def prox_reach(typ, sn, p):
    k = k_inductive(p) if typ == 'inductive' else k_capacitive(p)
    return sn * k * SA


def beam_sees(p, prm):
    """Does a part that crosses the beam of a retro-reflective / through-beam sensor interrupt it?"""
    if is_clear(p):
        return bool(prm.get('clear'))
    if is_shiny(p) and str(prm.get('beam') or 'retro') == 'retro':
        return bool(prm.get('polar'))
    return True


def model_of(mid):
    return MODELS.get(str(mid or ''))


def params_of(mid):
    """Component params a part number sets (type separately: MODELS[mid]['type'])."""
    m = model_of(mid)
    if m is None:
        return {}
    out = dict(m['params'], model=mid)
    if 'rated' in m:
        out['rated'] = m['rated']
    if 'range_max' in m:
        out['range_max'] = m['range_max']
    return out
