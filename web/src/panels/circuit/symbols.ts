// Schematic drawing for the circuit panel: our own GB/T 4728-style symbols, pin layout, wires, zone strip and the contact index
// under every coil. Everything is built as one SVG string per sheet (the panel renders it with v-html and handles clicks by
// event delegation on data-dev / data-term / data-wire attributes).
// Coordinates are grid units (the SVG viewBox is in grid units; PX pixels per unit at zoom 1). Two-pin symbols: pin 1 at (0,0), pin 2 at (0,4); pole k of a multi-pole symbol at (2k,0)-(2k,4).
// rot 90 maps (x,y) -> (y,x) (pin 1 left, poles stacked downward), 180 -> (x,-y), 270 -> (-y,x).

type Pt = [number, number];
/** Pixels per grid unit at zoom 1. */
export const PX = 16;

export function rotPt(r: number, x: number, y: number): Pt {
  switch (((Math.round(r) % 360) + 360) % 360) {
    case 90: return [y, x];
    case 180: return [x, -y];
    case 270: return [-y, x];
    default: return [x, y];
  }
}
const MATRIX: Record<number, string> = { 0: '1 0 0 1', 90: '0 1 1 0', 180: '1 0 0 -1', 270: '0 1 -1 0' };

/** Local pin positions of a drawn part. */
export function pinsOf(sym: string, terms: string[]): Record<string, Pt> {
  const out: Record<string, Pt> = {};
  switch (sym) {
    case 'supply3': terms.forEach((t, i) => { out[t] = [2 * i, 0]; }); break;
    case 'motor': terms.forEach((t, i) => { out[t] = [2 * i - 2, 0]; }); break;
    case 'motor6': terms.forEach((t, i) => { out[t] = i < 3 ? [2 * i - 2, 0] : [2 * (i - 3) - 2, 8]; }); break;
    case 'tc':
      out[terms[0]] = [0, 0]; out[terms[1]] = [4, 0];
      for (let k = 2; k + 1 < terms.length; k += 2) { const j = (k - 2) / 2; out[terms[k]] = [6 * j, 6]; out[terms[k + 1]] = [6 * j + 4, 6]; }
      break;
    case 'vc': out.AC1 = [0, 0]; out.AC2 = [4, 0]; out['+'] = [0, 6]; out['-'] = [4, 6]; break;
    case 'prover': terms.forEach((t, i) => { out[t] = [2 * i, 0]; }); break;      // test socket: L N + - side by side, on top
    case 'term': case 'plc_t': case 'plc_di': case 'plc_dq': out[terms[0]] = [0, 0]; break;
    default:
      for (let k = 0; k < terms.length; k += 2) { out[terms[k]] = [k, 0]; if (terms[k + 1] !== undefined) out[terms[k + 1]] = [k, 4]; }
  }
  return out;
}

const esc = (s: any) => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
const f = (n: number) => (Math.round(n * 100) / 100).toString();
const P = (d: string, cls = 'sy') => `<path class="${cls}" d="${d}"/>`;

// ---------------------------------------------------------------- glyphs (grid units, vertical orientation)
function contact(x: number, nc: boolean, closed: boolean, act = ''): string {
  let s = P(`M${x} 0V1.4M${x} 2.6V4`);
  if (nc) {
    s += P(`M${x} 1.4H${x + 0.7}`);
    s += P(closed ? `M${x} 2.6L${x + 0.8} 1.3` : `M${x} 2.6L${x + 0.1} 1.15`, closed ? 'sy cl' : 'sy');
  } else {
    s += P(closed ? `M${x} 2.6L${x - 0.15} 1.35` : `M${x} 2.6L${x - 0.85} 1.3`, closed ? 'sy cl' : 'sy');
  }
  const mx = nc ? x + (closed ? 0.4 : 0.05) : x - (closed ? 0.08 : 0.42);
  if (act === 'pb') s += P(`M${mx} 1.95H${x - 1.6}`, 'sy da') + P(`M${x - 1.35} 1.5H${x - 1.6}V2.4H${x - 1.35}`);
  else if (act === 'estop') s += P(`M${mx} 1.95H${x - 1.5}`, 'sy da') + P(`M${x - 1.5} 1.35A0.6 0.6 0 0 0 ${x - 1.5} 2.55Z`, 'sy fi');
  else if (act === 'sq') s += P(`M${mx} 1.95L${x - 1.3} 1.55L${x - 1.3} 2.35Z`);
  else if (act === 'fr') s += P(`M${mx} 1.95H${x - 1.0}`, 'sy da') + P(`M${x - 1.0} 1.95h-0.25v-0.4h-0.4v0.4h-0.25`);
  else if (act === 'ks') s += P(`M${mx} 1.95H${x - 1.1}`, 'sy da') + `<circle class="sy" cx="${x - 1.45}" cy="1.95" r="0.35"/>`;
  else if (act === 'sa') s += P(`M${mx} 1.95H${x - 1.2}`, 'sy da') + P(`M${x - 1.2} 1.6V2.3`);
  else if (act === 'ton' || act === 'toff') {
    s += P(`M${mx} 1.95H${x - 0.95}`);
    s += P(act === 'ton' ? `M${x - 0.95} 1.6A0.35 0.35 0 0 0 ${x - 0.95} 2.3` : `M${x - 0.95} 1.6A0.35 0.35 0 0 1 ${x - 0.95} 2.3`);
  }
  return s;
}

function link(xs: number[]): string {
  return xs.length > 1 ? P(`M${xs[0] - 0.45} 1.95H${xs[xs.length - 1] - 0.4}`, 'sy da') : '';
}

/** One part, vertical orientation, local grid coordinates. st: live state of the device; part: {name, sym, terms, kind, on...}. */
export function glyph(sym: string, terms: string[], st: any, cst: Record<string, boolean>, part: any, dev: any): string {
  const nPole = Math.max(1, Math.ceil(terms.length / 2));
  const poles = Array.from({ length: nPole }, (_, k) => 2 * k);
  const pairClosed = (k: number) => !!cst[`${terms[k]}-${terms[k + 1]}`];
  switch (sym) {
    case 'supply3':
      return terms.map((_t, i) => P(`M${2 * i} 0V-1.1`) + `<circle class="sy" cx="${2 * i}" cy="-1.4" r="0.3"/>`).join('');
    case 'dcsrc':
      return P('M0 0V1.7M-0.9 1.7H0.9M-0.45 2.3H0.45M0 2.3V4') + P('M-0.9 2.3H0.9', 'sy th');
    case 'qs': case 'qf':
      return poles.map((x) => contact(x, false, pairClosed(x)) + (sym === 'qf' ? P(`M${x - 0.2} 1.2L${x + 0.2} 1.6M${x + 0.2} 1.2L${x - 0.2} 1.6`) : '')).join('')
        + link(poles) + P(`M${-0.45} 1.95H-1.4M-1.4 1.6V2.3`);
    case 'km':
      return poles.map((x) => contact(x, false, pairClosed(x)) + P(`M${x - 0.25} 1.4A0.25 0.25 0 0 0 ${x + 0.25} 1.4`)).join('') + link(poles);
    case 'no': case 'nc': case 'pb_no': case 'pb_nc': case 'sq_no': case 'sq_nc': case 'ks_no': case 'ks_nc': case 'fr_nc': case 'fr_no': case 'estop':
    case 'tno_on': case 'tnc_on': case 'tno_off': case 'tnc_off': case 'sa': {
      const nc = /nc|estop/.test(sym) && !/tno/.test(sym);
      const act = sym.startsWith('pb') ? 'pb' : sym === 'estop' ? 'estop' : sym.startsWith('sq') ? 'sq' : sym.startsWith('ks') ? 'ks' : sym.startsWith('fr') ? 'fr'
        : sym === 'sa' ? 'sa' : sym.endsWith('_on') ? 'ton' : sym.endsWith('_off') ? 'toff' : '';
      return contact(0, nc, !!cst[part.name], act);
    }
    case 'shunt':                                     // shunt trip coil of a breaker
      return P('M0 0V1.3M0 2.7V4') + `<rect class="sy ${st?.shunt ? 'on' : 'bg'}" x="-1" y="1.3" width="2" height="1.4"/>` + P('M-0.6 2.4L0.6 1.6');
    case 'coil': case 'coil_ton': case 'coil_toff': case 'coil_i': {
      const on = !!st?.on;
      let s = P('M0 0V1.3M0 2.7V4') + `<rect class="sy ${on ? 'on' : 'bg'}" x="-1" y="1.3" width="2" height="1.4"/>`;
      if (sym === 'coil_ton') s += `<rect class="sy bg" x="1" y="1.3" width="0.8" height="1.4"/>` + P('M1 1.3L1.8 2.7M1.8 1.3L1 2.7');
      if (sym === 'coil_toff') s += `<rect class="sy fi" x="1" y="1.3" width="0.8" height="1.4"/>`;
      return s;
    }
    case 'fuse':
      return poles.map((x) => {
        const blown = (st?.blown || []).includes(`${terms[x]}-${terms[x + 1]}`);
        return `<rect class="sy bg" x="${x - 0.35}" y="1" width="0.7" height="2"/>` + P(`M${x} 0V4`)
          + (blown ? P(`M${x - 0.6} 1.4L${x + 0.6} 2.6M${x + 0.6} 1.4L${x - 0.6} 2.6`, 'sy bad') : '');
      }).join('');
    case 'fr':
      return poles.map((x) => `<rect class="sy bg" x="${x - 0.5}" y="1" width="1" height="2"/>` + P(`M${x} 0V1.5H${x + 0.25}V2H${x - 0.25}V2.5H${x}V4`)).join('')
        + link(poles);
    case 'lamp': {
      const lit = !!st?.lit;
      return P('M0 0V1.1M0 2.9V4') + `<circle class="sy ${lit ? 'lit lit-' + esc(st?.color || 'green') : 'bg'}" cx="0" cy="2" r="0.9"/>`
        + P('M-0.64 1.36L0.64 2.64M0.64 1.36L-0.64 2.64');
    }
    case 'res':
      return P('M0 0V1M0 3V4') + `<rect class="sy bg" x="-0.35" y="1" width="0.7" height="2"/>`;
    case 'ya': case 'yc': case 'yb': case 'yv': case 'yh':
      return P('M0 0V1.3M0 2.7V4') + `<rect class="sy ${st?.on ? 'on' : 'bg'}" x="-1.1" y="1.3" width="2.2" height="1.4"/>` + P('M-0.6 2.7L0.6 1.3');
    case 'motor': {
      const run = !!st?.running;
      return P('M-2 0V2.75M0 0V2M2 0V2.75') + `<circle class="sy ${run ? 'run' : st?.hum ? 'hum' : 'bg'}" cx="0" cy="4.2" r="2.2"/>`;
    }
    case 'motor6': {
      const run = !!st?.running;
      return P('M-2 0V2.55M0 0V1.8M2 0V2.55M-2 8V5.45M0 8V6.2M2 8V5.45') + `<circle class="sy ${run ? 'run' : st?.hum ? 'hum' : 'bg'}" cx="0" cy="4" r="2.2"/>`;
    }
    case 'tc': {
      const n = Math.max(1, Math.floor((terms.length - 2) / 2));
      const w = Math.max(4, 6 * n - 2);
      let s = P('M0 0V1M4 0V1') + P('M0 1a0.5 0.5 0 0 0 1 0a0.5 0.5 0 0 0 1 0a0.5 0.5 0 0 0 1 0a0.5 0.5 0 0 0 1 0');
      s += P(`M-0.3 2.15H${w + 0.3}M-0.3 2.55H${w + 0.3}`);
      for (let j = 0; j < n; j++) {
        const x = 6 * j;
        s += P(`M${x} 3.7a0.5 0.5 0 0 1 1 0a0.5 0.5 0 0 1 1 0a0.5 0.5 0 0 1 1 0a0.5 0.5 0 0 1 1 0`) + P(`M${x} 3.7V6M${x + 4} 3.7V6`);
      }
      return s;
    }
    case 'vc':
      return P('M0 0V0.8H2V1.4M4 0V0.6H4.6V5.2H2V4.6M0 6V3H0.4M4 6V3H3.6') + `<path class="sy bg" d="M2 1.4L3.6 3L2 4.6L0.4 3Z"/>`
        + P('M1.6 2.6L2.4 3L1.6 3.4ZM2.4 2.6V3.4');
    case 'xs':
      return poles.map((x) => {
        const on = st?.plugged !== false;
        return P(`M${x} 0V1.5M${x - 0.4} 1.5A0.4 0.4 0 0 0 ${x + 0.4} 1.5`) + P(`M${x} ${on ? 1.7 : 2.4}V4`) + `<rect class="sy fi" x="${x - 0.12}" y="${on ? 1.7 : 2.4}" width="0.24" height="0.5"/>`;
      }).join('');
    case 'term':
      return `<circle class="sy bg" cx="0" cy="0" r="0.32"/>` + P('M-0.22 0.22L0.22 -0.22');
    case 'prover':                                    // XS: a known live point (230 V AC and 24 V DC) to check the meter on
      return terms.map((_t, i) => P(`M${2 * i} 0V1.2`) + `<circle class="sy bg" cx="${2 * i}" cy="1.2" r="0.22"/>`).join('')
        + `<rect class="sy bg" x="-0.8" y="1.42" width="${f(2 * (terms.length - 1) + 1.6)}" height="2.1" rx="0.2"/>`;
    case 'bs3': case 'bs2': {                         // sensor of the PLC I/O diagram: square with a rhombus; bs3 BN top, BK bottom, BU top right
      let s = P('M0 0V1.2M0 2.8V4') + `<rect class="sy ${st?.out ? 'on' : 'bg'}" x="-1" y="1.2" width="2" height="1.6"/>` + P('M0 1.45L0.55 2L0 2.55L-0.55 2Z');
      if (sym === 'bs3') s += P('M2 0V2H1');
      return s;
    }
    case 'plc_t': case 'plc_di': case 'plc_dq': {
      const on = sym === 'plc_di' ? !!dev?.di?.[part.label] : sym === 'plc_dq' ? !!dev?.dq?.[part.label] : false;
      return P('M0 0V0.3') + `<rect class="sy ${on ? 'on' : 'bg'}" x="-1.3" y="0.3" width="2.6" height="1.4" rx="0.15"/>`;
    }
    default:
      return poles.map((x) => P(`M${x} 0V4`)).join('');
  }
}

/** Fixed texts inside a symbol, drawn upright: [local x, local y, text, class]. */
function innerTexts(sym: string, terms: string[], st: any, part: any, comp: any): [number, number, string, string][] {
  switch (sym) {
    case 'motor': return [[0, 3.8, 'M', 'tm'], [0, 5.0, '3~', 'ts']];
    case 'motor6': return [[0, 3.6, 'M', 'tm'], [0, 4.8, '3~', 'ts']];
    case 'coil_i': return [[0, 2.25, 'I<', 'ts']];
    case 'tc': {
      const out: [number, number, string, string][] = [];
      (part.secs || []).forEach((v: any, j: number) => out.push([6 * j + 2, 5.4, `${v}V`, 'ts']));
      out.push([2, -0.4, `${comp?.params?.vp ?? 380}V`, 'ts']);
      return out;
    }
    case 'ya': case 'yc': case 'yb': case 'yv': case 'yh': return [];
    case 'bs3': return [[2.5, 3.3, String(part.out || '').toUpperCase(), 'ts']];
    case 'sa': {
      const pl = comp?.params?.pos_labels || {};
      return [[1.0, 2.2, (part.on || []).map((x: string) => pl[x] ?? x).join(','), 'ts']];
    }
    case 'plc_t': case 'plc_di': case 'plc_dq': return [[0, 1.25, part.label && part.label !== terms[0] ? `${terms[0]} ${part.label}` : terms[0], 'ts']];
    case 'supply3': return terms.map((t, i) => [2 * i, -2.0, t, 'tp'] as [number, number, string, string]);
    case 'prover': return [[1, 2.5, `${comp?.params?.v ?? 230}V~`, 'ts'], [5, 2.5, `${comp?.params?.vdc ?? 24}V=`, 'ts']];
    default: return [];
  }
}

// ---------------------------------------------------------------- sheet
export type DrawCtx = {
  nl: any;            // netlist view from the server
  st: any;            // live state
  sheet: any;         // {id, name, size, zones, zone_labels}
  energised: boolean; // highlight live wires
  std: boolean;       // show the new GB codes
  sel: string;        // selected device
  selWire?: string;   // selected wire
  pick: string[];     // picked terminal (wiring: the first end)
  showPins: boolean;  // wiring or probing: show clickable terminals
  probes: { a: string; b: string };
};

export type PinMap = Record<string, { sheet: string; x: number; y: number; out: Pt }>;

/** Absolute pin positions of every drawn terminal ('KM1:A1' -> sheet, x, y, outward direction). */
export function pinMap(nl: any): PinMap {
  const out: PinMap = {};
  for (const c of nl.components || []) {
    const parts = nl.parts?.[c.id] || [];
    for (const d of c.draw || []) {
      const p = parts.find((q: any) => q.name === d.part);
      if (!p) continue;
      const pins = pinsOf(p.sym, p.terms);
      for (const t of p.terms) {
        const lp = pins[t];
        if (!lp) continue;
        const [dx, dy] = rotPt(d.rot || 0, lp[0], lp[1]);
        const dir = rotPt(d.rot || 0, 0, p.sym === 'supply3' || lp[1] > 0 ? 1 : -1);
        out[`${c.id}:${t}`] = { sheet: d.sheet, x: d.at[0] + dx, y: d.at[1] + dy, out: dir };
      }
    }
  }
  return out;
}

function ortho(pts: Pt[]): Pt[] {
  const out: Pt[] = [pts[0]];
  for (let i = 1; i < pts.length; i++) {
    const p = out[out.length - 1], q = pts[i];
    if (p[0] !== q[0] && p[1] !== q[1]) {
      if (pts.length === 2) { const m = (p[1] + q[1]) / 2; out.push([p[0], m], [q[0], m]); }
      else if (i === pts.length - 1) out.push([q[0], p[1]]);
      else out.push([p[0], q[1]]);
    }
    out.push(q);
  }
  return out;
}

function liveOf(st: any, ref: string): '' | 'ac' | 'dc' {
  const v = st?.nodes?.[ref];
  if (!v) return '';
  if (Math.abs(v[1]) > 5) return 'dc';
  return v[0] > 30 ? 'ac' : '';
}

export function sheetIndex(nl: any, id: string) { return Math.max(0, (nl.sheets || []).findIndex((s: any) => s.id === id)) + 1; }

/** The whole sheet as SVG content (inside an <svg> with the viewBox of sheetBox). Geometry is drawn in grid units inside scale(PX)
 *  groups; texts are placed in pixel units outside them (browsers clamp tiny font sizes, so a 0.5-unit font would not scale well). */
export function drawSheet(c: DrawCtx, pins: PinMap, labels: { sheetOf: (id: string) => string }): string {
  const { nl, st, sheet } = c;
  const [W, H] = sheet.size;
  const zones = Math.max(1, sheet.zones || 1);
  const zw = W / zones;
  const geo: string[] = [], txt: string[] = [], top: string[] = [];
  const T = (cls: string, x: number, y: number, s: any, attrs = '') => txt.push(`<text class="${cls}" x="${f(x * PX)}" y="${f(y * PX)}"${attrs}>${esc(s)}</text>`);
  // frame and zone strip
  geo.push(`<rect class="frame" x="-3" y="-4.2" width="${W + 5}" height="${H + 9.2}"/>`);
  for (let z = 0; z < zones; z++) {
    const x0 = z * zw;
    geo.push(`<rect class="zone" x="${f(x0)}" y="-4.2" width="${f(zw)}" height="2.4"/>`);
    T('zn', x0 + zw / 2, -3.3, z + 1);
    const zl = (sheet.zone_labels || [])[z];
    if (zl) T('zl', x0 + zw / 2, -2.2, zl);
  }
  // wires; junction dots where three or more directions meet (wire corners, wires passing through, the lead of a terminal)
  const segList: [Pt, Pt][] = [];
  const pinEnds: [Pt, Pt][] = [];                     // [pin position, inward direction]
  const addSeg = (a: Pt, b: Pt) => { if (a[0] !== b[0] || a[1] !== b[1]) segList.push([a, b]); };
  const wireSvg: string[] = [], hit: string[] = [];
  const busy = new Set<string>();                    // terminals with a wire that stays on this sheet
  const xsBoxes: number[][] = [];                    // [x0, y0, x1, y1] of the cross-sheet labels already placed
  for (const w of nl.wires || []) if (pins[w.from]?.sheet === sheet.id && pins[w.to]?.sheet === sheet.id) { busy.add(w.from); busy.add(w.to); }
  for (const w of nl.wires || []) {
    const a = pins[w.from], b = pins[w.to];
    if (!a && !b) continue;
    const live = c.energised ? liveOf(st, w.from) || liveOf(st, w.to) : '';
    const cls = `w${live ? ' live-' + live : ''}${w.user ? ' user' : ''}${c.selWire === w.id ? ' selw' : ''}`;
    const wa = ` data-wire="${esc(w.id)}"`;
    for (const p of [a, b]) if (p && p.sheet === sheet.id) pinEnds.push([[p.x, p.y], [-p.out[0], -p.out[1]]]);
    const one = (p: any, other: any, ref: string) => {  // wire to another sheet: wire number and the other sheet at a short stub
      const where = other ? labels.sheetOf(other.sheet) : '?';
      const tip = `<title>${esc(w.no ?? '')} \u2192 ${esc(where)}</title>`;
      if (busy.has(ref)) {                             // the terminal has wires on this sheet: a small arrow to the side, the full text as a tooltip
        const d = `M${f(p.x)} ${f(p.y)}h0.75`;
        wireSvg.push(`<path class="${cls}" d="${d}"/><path class="xa" d="M${f(p.x + 0.95)} ${f(p.y)}l-0.3 -0.18v0.36z"/>`);
        hit.push(`<path class="wh"${wa} d="${d}">${tip}</path>`);
        T('xs', p.x + 1.05, p.y + 0.18, `\u2192${sheetIndex(nl, other?.sheet)}`, wa);
        return;
      }
      const e: Pt = [p.x + p.out[0] * 1.4, p.y + p.out[1] * 1.4];
      const d = `M${f(p.x)} ${f(p.y)}L${f(e[0])} ${f(e[1])}`;
      wireSvg.push(`<path class="${cls}" d="${d}"/>`);
      hit.push(`<path class="wh"${wa} d="${d}">${tip}</path>`);
      const tx = e[0] + (p.out[0] ? p.out[0] * 0.3 : 0.25);
      let ty = e[1] + (p.out[1] > 0 ? 0.7 : p.out[1] < 0 ? -0.2 : 0.3);
      const s = `${w.no ?? ''} \u2192 ${where}`;
      const tw = [...s].reduce((n, ch) => n + (ch.charCodeAt(0) > 0x2e80 ? 0.57 : 0.32), 0);
      for (let k = 0; k < 6; k++) {                    // labels of neighbouring stubs (a transformer primary, three phases) must not overlap: move on a line
        const x0 = p.out[0] < 0 ? tx - tw : tx, box = [x0, ty - 0.5, x0 + tw, ty + 0.1];
        if (!xsBoxes.some((q) => q[0] < box[2] && box[0] < q[2] && q[1] < box[3] && box[1] < q[3])) { xsBoxes.push(box); break; }
        ty += p.out[1] < 0 ? -0.62 : 0.62;
      }
      T('xs', tx, ty, s, `${wa} text-anchor="${p.out[0] < 0 ? 'end' : 'start'}"`);
    };
    if (a && b && a.sheet === sheet.id && b.sheet === sheet.id) {
      const pts = ortho([[a.x, a.y], ...((w.via || []) as Pt[]), [b.x, b.y]]);
      for (let i = 1; i < pts.length; i++) addSeg(pts[i - 1], pts[i]);
      const d = 'M' + pts.map((p) => `${f(p[0])} ${f(p[1])}`).join('L');
      wireSvg.push(`<path class="${cls}" d="${d}"/>`);
      hit.push(`<path class="wh"${wa} d="${d}"/>`);
      if (w.no) {
        let best = 0, bi = 1;
        for (let i = 1; i < pts.length; i++) { const L = Math.abs(pts[i][0] - pts[i - 1][0]) + Math.abs(pts[i][1] - pts[i - 1][1]); if (L > best + 0.5) { best = L; bi = i; } }
        const p0 = pts[bi - 1], p1 = pts[bi];
        const vert = p0[0] === p1[0];
        const mx = (p0[0] + p1[0]) / 2, my = (p0[1] + p1[1]) / 2;
        T('no' + (w.user ? ' user' : ''), vert ? mx + 0.25 : mx, vert ? my + 0.25 : my - 0.25, w.no, wa + (vert ? '' : ' text-anchor="middle"'));
      }
    } else if (a && a.sheet === sheet.id) one(a, b, w.from);
    else if (b && b.sheet === sheet.id) one(b, a, w.to);
  }
  geo.push(...wireSvg, ...hit);
  const dirs = new Map<string, Set<string>>();
  const addDir = (p: Pt, dx: number, dy: number) => {
    const k = `${f(p[0])},${f(p[1])}`;
    if (!dirs.has(k)) dirs.set(k, new Set());
    dirs.get(k)!.add(`${Math.sign(dx)},${Math.sign(dy)}`);
  };
  const verts: Pt[] = [];
  for (const [a, b] of segList) { addDir(a, b[0] - a[0], b[1] - a[1]); addDir(b, a[0] - b[0], a[1] - b[1]); verts.push(a, b); }
  for (const v of verts) {
    for (const [a, b] of segList) {
      const inside = a[0] === b[0] ? v[0] === a[0] && v[1] > Math.min(a[1], b[1]) + 1e-6 && v[1] < Math.max(a[1], b[1]) - 1e-6
        : a[1] === b[1] && v[1] === a[1] && v[0] > Math.min(a[0], b[0]) + 1e-6 && v[0] < Math.max(a[0], b[0]) - 1e-6;
      if (inside) { addDir(v, b[0] - a[0], b[1] - a[1]); addDir(v, a[0] - b[0], a[1] - b[1]); }
    }
  }
  for (const [p, d] of pinEnds) if (dirs.has(`${f(p[0])},${f(p[1])}`)) addDir(p, d[0], d[1]);
  for (const [k, ds] of dirs) if (ds.size >= 3) { const [x, y] = k.split(','); geo.push(`<circle class="dot" cx="${x}" cy="${y}" r="0.26"/>`); }
  // parts
  const xref = nl.xref || {};
  for (const comp of nl.components || []) {
    const parts = nl.parts?.[comp.id] || [];
    const dv = st?.devs?.[comp.id] || {};
    const cst = st?.contacts?.[comp.id] || {};
    const code = c.std ? comp.std || comp.id : comp.id;
    const da = ` data-dev="${esc(comp.id)}"`;
    for (const d of comp.draw || []) {
      if (d.sheet !== sheet.id) continue;
      const p = parts.find((q: any) => q.name === d.part);
      if (!p) continue;
      const r = ((Math.round(d.rot || 0) % 360) + 360) % 360;
      const [x, y] = d.at;
      const sel = c.sel === comp.id ? ' sel' : '';
      const g = glyph(p.sym, p.terms, dv, cst, p, dv);
      const lpins = pinsOf(p.sym, p.terms);
      const xs = Object.values(lpins).map((q) => rotPt(r, q[0], q[1]));
      const big = p.sym === 'motor' || p.sym === 'motor6' ? 2.6 : 0;
      const minx = Math.min(...xs.map((q) => q[0])) - 1.6 - big, maxx = Math.max(...xs.map((q) => q[0])) + 1.0 + big;
      const miny = Math.min(...xs.map((q) => q[1]), p.sym === 'supply3' ? -1.8 : 0) - 0.2,
        maxy = Math.max(...xs.map((q) => q[1]), big ? 6.6 : 0, p.sym === 'prover' ? 3.5 : 0) + 0.2;
      geo.push(`<g class="part${sel}"${da}><rect class="hit" x="${f(x + minx)}" y="${f(y + miny)}" width="${f(maxx - minx)}" height="${f(maxy - miny)}"/>`
        + `<g transform="translate(${f(x)} ${f(y)}) matrix(${MATRIX[r] || MATRIX[0]} 0 0)">${g}</g></g>`);
      for (const [lx, ly, s, cl] of innerTexts(p.sym, p.terms, dv, p, comp)) {
        const [tx, ty] = rotPt(r, lx, ly);
        T(cl, x + tx, y + ty, s, da);
      }
      // device code beside the part
      const pin1 = ['term', 'plc_t', 'plc_di', 'plc_dq'].includes(p.sym);
      if (!pin1) {
        const [lx, ly] = p.sym === 'supply3' ? rotPt(r, -0.9, -1.0) : p.sym.startsWith('motor') ? rotPt(r, -2.8, 4.2) : rotPt(r, -1.3, 2.2);
        const hz = r === 90 || r === 270;
        T('dc' + (comp.std_review && c.std ? ' rv' : ''), x + lx, y + ly + (hz ? -0.35 : 0.3), code, `${da} text-anchor="${hz ? 'middle' : 'end'}"`);
      } else if (p.sym === 'term' && comp.type === 'terminal') {
        T('tn', x + 0.45, y - 0.4, `${code}:${p.terms[0]}`, da);
      }
      // terminal numbers
      if (!['supply3', 'term', 'plc_t', 'plc_di', 'plc_dq'].includes(p.sym)) {
        for (const t of p.terms) {
          const lp = lpins[t];
          if (!lp) continue;
          const off: Pt = lp[1] <= 0 ? [0.3, 0.8] : [0.3, lp[1] - 0.3];
          const [tx, ty] = rotPt(r, lp[0] + off[0], off[1]);
          T('tn', x + tx, y + ty, t, da);
        }
      }
      // contact index under the coil (GB/T 6988): main | NO | NC zones, at the foot of the coil's column
      if ((p.sym || '').startsWith('coil') && xref[comp.id]) {
        const xr = xref[comp.id];
        const z = (e: any) => (e.sheet === sheet.id ? String(e.zone) : `${sheetIndex(nl, e.sheet)}/${e.zone}`);
        const cols = [xr.main || [], xr.no || [], xr.nc || []];
        const y0 = H + 0.9;
        geo.push(P(`M${f(x - 1.65)} ${f(y0)}H${f(x + 1.65)}M${f(x - 0.55)} ${f(y0)}V${f(y0 + 3.1)}M${f(x + 0.55)} ${f(y0)}V${f(y0 + 3.1)}`, 'xrl'));
        cols.forEach((col: any[], i: number) => col.slice(0, 4).forEach((e: any, j: number) => T('xt', x - 1.1 + 1.1 * i, y0 + 0.8 + 0.72 * j, z(e), da)));
        T('xh', x, y0 - 0.3, code, da);
      }
    }
  }
  // terminals (probing / wiring) and probe marks
  if (c.showPins || c.probes.a || c.probes.b || c.pick.length) {
    for (const [ref, p] of Object.entries(pins)) {
      if (p.sheet !== sheet.id) continue;
      const cls = ref === c.probes.a ? 'pin pa' : ref === c.probes.b ? 'pin pb' : c.pick.includes(ref) ? 'pin pk' : c.showPins ? 'pin' : '';
      if (cls) top.push(`<circle class="${cls}" data-term="${esc(ref)}" cx="${f(p.x)}" cy="${f(p.y)}" r="0.45"><title>${esc(ref)}</title></circle>`);
    }
  }
  return `<g transform="scale(${PX})">${geo.join('')}</g>${txt.join('')}<g transform="scale(${PX})">${top.join('')}</g>`;
}

/** viewBox of a sheet (pixel units, PX per grid unit) and its size at zoom 1. */
export function sheetBox(sheet: any): { vb: string; w: number; h: number } {
  const [W, H] = sheet.size;
  return { vb: `${-3.5 * PX} ${-4.7 * PX} ${(W + 6) * PX} ${(H + 10.2) * PX}`, w: (W + 6) * PX, h: (H + 10.2) * PX };
}
