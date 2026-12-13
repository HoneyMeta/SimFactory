"""Modified nodal analysis for the relay-and-contactor circuit simulator (numpy).

One `Net` is one network build for one analysis mode:
  'ac'   50 Hz phasors (complex): mains sources, coils, motors, transformers (ideal, stamped into the matrix)
  'dc'   DC (real): rectifier outputs, PLC 24 V supplies; AC sources are off (their internal resistance stays)
  'ohm'  resistance meter (real): every source removed, DC resistances of windings, coils and lamps (cold)

Elements:
  link(a, b)          ideal connection (wires, closed contacts): both nodes are merged into one before the solve
  y(a, b, y)          admittance between two nodes; returns a handle for its current afterwards
  isrc(a, b, i)       current source: i flows out of node a and into node b (Norton equivalent of a source)
  xfmr(p1, p2, secs)  ideal transformer, AC only: secs = [(s1, s2, n)], V(s1) - V(s2) = n (V(p1) - V(p2)), power conserved

Every node gets a 1 nS conductance to ground (node '0'), so open parts of the circuit float at a defined potential and the
matrix is never singular. Node names are strings 'COMP:TERM' (internal nodes 'COMP:#x').
"""
from __future__ import annotations

import numpy as np

GND = '0'
G_LEAK = 1e-9


class Net:
    __slots__ = ('mode', 'links', 'ys', 'srcs', 'xfs', 'extra', 'idx', 'n', 'x', 'ok', 'keys')

    def __init__(self, mode):
        self.mode = mode
        self.links = []
        self.ys = []
        self.srcs = []
        self.xfs = []
        self.extra = set()          # nodes that must exist even if no element touches them (meter probes)
        self.keys = {}              # element key -> index in ys (devices read their element currents by key)
        self.idx = {}
        self.n = 0
        self.x = None
        self.ok = False

    # ---------------- building ----------------
    def link(self, a, b):
        self.links.append((a, b))

    def y(self, a, b, y, key=None):
        self.ys.append((a, b, y))
        if key is not None:
            self.keys[key] = len(self.ys) - 1
        return len(self.ys) - 1

    def isrc(self, a, b, i):
        self.srcs.append((a, b, i))

    def xfmr(self, p1, p2, secs):
        self.xfs.append((p1, p2, list(secs)))

    def node(self, a):
        self.extra.add(a)

    # ---------------- solving ----------------
    def solve(self):
        par = {}

        def find(a):
            r = a
            while par.get(r, r) != r:
                r = par[r]
            while par.get(a, a) != r:            # path compression
                par[a], a = r, par[a]
            return r

        def union(a, b):
            ra, rb = find(a), find(b)
            if ra == rb:
                return
            if rb == GND or (ra != GND and rb < ra):     # ground (or the smaller name) is the root: deterministic
                ra, rb = rb, ra
            par[rb] = ra

        names = set(self.extra)
        for a, b in self.links:
            names.add(a)
            names.add(b)
            union(a, b)
        for a, b, _ in self.ys:
            names.add(a)
            names.add(b)
        for a, b, _ in self.srcs:
            names.add(a)
            names.add(b)
        for p1, p2, secs in self.xfs:
            names.update((p1, p2))
            for s1, s2, _ in secs:
                names.update((s1, s2))
        roots = {}
        for nm in sorted(names):
            r = find(nm)
            if r == GND:
                continue
            if r not in roots:
                roots[r] = len(roots)
        idx = {nm: (-1 if find(nm) == GND else roots[find(nm)]) for nm in names}
        idx[GND] = -1
        nn = len(roots)
        nx = sum(len(s) for _, _, s in self.xfs)
        n = nn + nx
        dt = complex if self.mode == 'ac' else float
        Y = np.zeros((n, n), dtype=dt)
        J = np.zeros(n, dtype=dt)
        if nn:
            Y[np.arange(nn), np.arange(nn)] = G_LEAK
        for a, b, y in self.ys:
            ia, ib = idx[a], idx[b]
            if ia == ib:
                continue
            if ia >= 0:
                Y[ia, ia] += y
            if ib >= 0:
                Y[ib, ib] += y
            if ia >= 0 and ib >= 0:
                Y[ia, ib] -= y
                Y[ib, ia] -= y
        for a, b, i in self.srcs:
            ia, ib = idx[a], idx[b]
            if ia == ib:
                continue
            if ib >= 0:
                J[ib] += i
            if ia >= 0:
                J[ia] -= i
        m = nn
        for p1, p2, secs in self.xfs:
            ip1, ip2 = idx[p1], idx[p2]
            for s1, s2, ratio in secs:
                is1, is2 = idx[s1], idx[s2]
                # unknown m: current entering the dotted secondary terminal from node s1
                for node, coef in ((is1, 1.0), (is2, -1.0), (ip1, -ratio), (ip2, ratio)):
                    if node >= 0:
                        Y[node, m] += coef
                        Y[m, node] += coef
                if is1 == is2 and ip1 == ip2:
                    Y[m, m] = 1.0               # both windings shorted: the current is undefined, pin it to 0
                m += 1
        self.idx, self.n = idx, nn
        if n == 0:
            self.x = np.zeros(0, dtype=dt)
            self.ok = True
            return self
        try:
            self.x = np.linalg.solve(Y, J)
            self.ok = True
        except np.linalg.LinAlgError:
            self.x, _res, _rk, _sv = np.linalg.lstsq(Y, J, rcond=None)
            self.ok = False
        return self

    # ---------------- results ----------------
    def v(self, a):
        i = self.idx.get(a, -1)
        if i < 0:
            return 0j if self.mode == 'ac' else 0.0
        x = self.x[i]
        return complex(x) if self.mode == 'ac' else float(x)

    def vd(self, a, b):
        return self.v(a) - self.v(b)

    def i(self, h):
        """Current through admittance element h (from its first node to its second)."""
        a, b, y = self.ys[h]
        i = y * (self.v(a) - self.v(b))
        return complex(i) if self.mode == 'ac' else float(i.real if isinstance(i, complex) else i)

    def ik(self, key):
        """Current through the element registered under key (0 if this build has no such element)."""
        h = self.keys.get(key)
        return 0.0 if h is None else self.i(h)

    def same(self, a, b):
        """Merged into one node (ideal connection)?"""
        ia, ib = self.idx.get(a), self.idx.get(b)
        return ia is not None and ia == ib


def phasor(mag, deg):
    import math
    r = math.radians(deg)
    return complex(mag * math.cos(r), mag * math.sin(r))


class _Zero:
    """Stand-in for a network that was not solved (no DC sources at all): every voltage and current is 0."""
    mode = 'dc'
    ys: list = []
    keys: dict = {}
    ok = True

    def v(self, a):
        return 0.0

    def vd(self, a, b):
        return 0.0

    def i(self, h):
        return 0.0

    def ik(self, key):
        return 0.0

    def same(self, a, b):
        return False


ZERO = _Zero()
