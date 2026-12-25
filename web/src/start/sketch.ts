// Plant sketch: reduce factory/template layouts to boxes in a small SVG (previews of templates and of factories without a screenshot).
// Same data format as backend vfactory/sketch.py: { floor: [width, depth], areas: [[x0, x1, color]], r: [[x, y, w, h, type]] }; coordinates in meters, x/y denote centers.
export type Sketch = { floor: number[]; areas?: any[][]; r: any[][] };

const CONTROL = new Set(['plc', 'hmi', 'soft_plc']), NETWORK = new Set(['gateway', 'switch', 'router', 'iot_gateway']), IT = new Set(['scada', 'mes', 'erp', 'historian']);
const SKIP = new Set(['transporter', 'operators', 'agv_fleet', 'crew']);
const kindOf = (t: string) => (CONTROL.has(t) ? 'c' : NETWORK.has(t) ? 'n' : IT.has(t) ? 'i' : t === 'cell' ? 'u' : 'p');
const r2 = (v: any, d = 0) => { const n = Number(v); return Number.isFinite(n) ? Math.round(n * 100) / 100 : d; };

/** Compute a sketch from the editor model (ed.model). */
export function sketchFromModel(m: any, limit = 300): Sketch | null {
  if (!m) return null;
  const rects: any[][] = [];
  for (const b of m.blocks || []) {
    if (!b || SKIP.has(b.type)) continue;
    let [w, h] = [r2(b.size?.[0], 3), r2(b.size?.[1] ?? b.size?.[0], 3)];
    if (Math.round(r2(b.rot)) % 180 === 90) [w, h] = [h, w];
    const x = r2(b.pos?.[0]), y = r2(b.pos?.[1]);
    rects.push([x, y, w, h, kindOf(b.type)]);
    if (b.type === 'cell') for (const c of b.params?.cell?.components || []) {
      const small = /sensor|button|switch|lamp|estop|knob|display|pot|encoder|proximity|photo/.test(String(c.type || ''));
      let [cw, ch] = [r2(c.size?.[0], 0.5), r2(c.size?.[1] ?? c.size?.[0], 0.5)];
      if (Math.round(r2(c.rot)) % 180 === 90) [cw, ch] = [ch, cw];
      rects.push([r2(x + r2(c.pos?.[0])), r2(y + r2(c.pos?.[1])), Math.max(cw, 0.25), Math.max(ch, 0.25), small ? 's' : 'e']);
    }
    if (rects.length >= limit) break;
  }
  if (!rects.length) return null;
  const fl = m.plant?.floor || m.layout?.floor;
  const floor = Array.isArray(fl) && fl.length >= 2 ? [r2(fl[0], 40), r2(fl[1], 30)]
    : [Math.max(...rects.map((r) => r[0] + r[2] / 2)) + 2, Math.max(...rects.map((r) => r[1] + r[3] / 2)) + 2];
  const areas = (m.areas || []).filter((a: any) => Array.isArray(a?.x)).slice(0, 20).map((a: any) => [r2(a.x[0]), r2(a.x[1]), String(a.color || '')]);
  return { floor, areas, r: rects };
}

// ---- Drawing: the plant as a small isometric model on a white slab (7.1), in the paint of the 3D view: white bodies, graphite conveyors, honey control panels, teal IT
type Box = { x0: number; y0: number; x1: number; y1: number; h: number; k: string };
const PAINT: Record<string, [string, string, string]> = {            // top, left (+y) face, right (+x) face
  body: ['#ffffff', '#dfe7f3', '#c6d2e4'], belt: ['#66728a', '#434e63', '#333d50'], store: ['#ffd998', '#eeb75f', '#d99a3a'],
  c: ['#ffc25f', '#f0a02c', '#cf8016'], n: ['#7fe0d2', '#2fb9a6', '#1d998a'], i: ['#56d0bf', '#1fa896', '#15877a'], s: ['#5f9cf5', '#2f74e0', '#1c58b8'],
};
const esc = (s: string) => s.replace(/[^#0-9a-fA-F]/g, '');
const CX = Math.cos(Math.PI / 6), CY = 0.5;

/** Render as an SVG string (transparent background, scaled to fit and centered). */
export function sketchSvg(sk: Sketch | null | undefined, w = 320, h = 180): string {
  const head = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${w} ${h}" width="${w}" height="${h}">`;
  const rects = sk?.r?.length ? sk.r : [];
  // Bounds: the equipment, not the entire plant, so the equipment does not occupy just one corner
  let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
  for (const [x, y, rw, rh] of rects) { x0 = Math.min(x0, x - rw / 2); y0 = Math.min(y0, y - rh / 2); x1 = Math.max(x1, x + rw / 2); y1 = Math.max(y1, y + rh / 2); }
  if (!rects.length) { x0 = 0; y0 = 0; x1 = 16; y1 = 10; }
  const span = Math.max(x1 - x0, y1 - y0), pad = Math.max(0.5, span * 0.05);
  x0 -= pad; y0 -= pad; x1 += pad; y1 += pad;
  const sides = rects.filter((r) => r[4] !== 'u' && r[4] !== 's').map((r) => Math.min(r[2], r[3])).sort((a, b) => a - b);
  const unit = Math.min(span * 0.09, Math.max(span * 0.034, sides[sides.length >> 1] || span * 0.05));     // height scale: a typical machine is about as tall as it is deep
  const slab = span * 0.02, floorArea = (x1 - x0) * (y1 - y0);
  const boxes: Box[] = rects.map(([x, y, rw, rh, kind]) => {
    const lo = Math.max(0.05, Math.min(rw, rh)), hi = Math.max(rw, rh);
    let k = kind, t = unit;
    if (kind === 'p' || kind === 'e') {
      if (hi / lo >= 3.2) { k = 'belt'; t = unit * 0.34; } else if (kind === 'p' && rw * rh > floorArea * 0.05 && rw * rh > unit * unit * 7) { k = 'store'; t = unit * 1.15; } else { k = 'body'; t = Math.min(unit * 1.25, Math.max(unit * 0.55, lo * 0.9)); }
    } else if (kind === 'u') t = 0; else if (kind === 's') t = unit * 0.3; else if (kind === 'c') t = unit * 1.1; else t = unit * 1.35;
    return { x0: x - rw / 2, y0: y - rh / 2, x1: x + rw / 2, y1: y + rh / 2, h: t, k };
  });
  // Fit: screen x = (x - y) cos30, screen y = (x + y) / 2 - z
  const L = (x0 - y1) * CX, R = (x1 - y0) * CX, T = (x0 + y0) * CY - unit * 0.7, B = (x1 + y1) * CY + slab;
  const s = Math.min((w * 0.94) / (R - L), (h * 0.9) / (B - T)), ox = (w - (R - L) * s) / 2 - L * s, oy = (h - (B - T) * s) / 2 - T * s;
  const pt = (x: number, y: number, z = 0) => [ox + (x - y) * CX * s, oy + ((x + y) * CY - z) * s];
  const f = (p: number[]) => p[0].toFixed(1) + ' ' + p[1].toFixed(1);
  const quad = (ps: number[][], fill: string, more = '') => `<path d="M${ps.map(f).join('L')}Z" fill="${fill}"${more}/>`;
  const plate = (a0: number, b0: number, a1: number, b1: number, r: number, z: number) => {        // rounded plate lying on the floor plane
    const P = [[a0 + r, b0], [a1 - r, b0], [a1, b0], [a1, b0 + r], [a1, b1 - r], [a1, b1], [a1 - r, b1], [a0 + r, b1], [a0, b1], [a0, b1 - r], [a0, b0 + r], [a0, b0]].map(([x, y]) => f(pt(x, y, z)));
    return `M${P[0]}L${P[1]}Q${P[2]} ${P[3]}L${P[4]}Q${P[5]} ${P[6]}L${P[7]}Q${P[8]} ${P[9]}L${P[10]}Q${P[11]} ${P[0]}Z`;
  };
  const rr = Math.min(x1 - x0, y1 - y0) * 0.07;
  let out = head + `<path d="${plate(x0 + span * 0.012, y0 + span * 0.012, x1 + span * 0.012, y1 + span * 0.012, rr, -slab * 2.1)}" fill="#1b3c73" opacity=".08"/>`;
  for (const q of [1, 0.66, 0.33]) out += `<path d="${plate(x0, y0, x1, y1, rr, -slab * q)}" fill="${q === 1 ? '#b9c7dc' : '#c9d5e7'}"/>`;
  out += `<path d="${plate(x0, y0, x1, y1, rr, 0)}" fill="${rects.length ? '#f8fbff' : '#fbfdff'}" stroke="#dbe5f3" stroke-width=".8"/>`;
  if (!rects.length) return out + `<path d="${plate(x0 + 2, y0 + 1.6, x1 - 2, y1 - 1.6, rr, 0)}" fill="none" stroke="#9db6da" stroke-width="1.4" stroke-dasharray="5 4"/></svg>`;
  for (const a of sk!.areas || []) {
    const a0 = Math.max(Number(a[0]), x0 + rr * 0.6), a1 = Math.min(Number(a[1]), x1 - rr * 0.6), m = pad * 0.45;
    if (!(a1 - a0 > span * 0.01)) continue;
    out += `<path d="${plate(a0 + span * 0.003, y0 + m, a1 - span * 0.003, y1 - m, Math.min(rr * 0.5, (a1 - a0) / 3), 0)}" fill="${esc(String(a[2] || '')) || '#e9eef3'}" opacity=".62"/>`;
  }
  // Painter's order: a box is behind another if it ends before the other starts on x or y
  const n = boxes.length, seen = new Uint8Array(n), order: Box[] = [], E = 1e-3;
  const before = (a: Box, b: Box) => a.x1 <= b.x0 + E || a.y1 <= b.y0 + E;
  const visit = (i: number) => { seen[i] = 1; for (let j = 0; j < n; j++) if (!seen[j] && before(boxes[j], boxes[i]) && !before(boxes[i], boxes[j])) visit(j); order.push(boxes[i]); };
  const plates = boxes.filter((b) => b.k === 'u');
  for (let i = 0; i < n; i++) if (!seen[i] && boxes[i].k !== 'u') visit(i);
  for (const b of plates) out += `<path d="${plate(b.x0, b.y0, b.x1, b.y1, Math.min(b.x1 - b.x0, b.y1 - b.y0) * 0.08, 0)}" fill="#1463d6" fill-opacity=".07" stroke="#1463d6" stroke-opacity=".55" stroke-width="1"/>`;
  for (const b of order) if (b.k !== 'u') out += quad([pt(b.x0, b.y0), pt(b.x1 + b.h * 0.42, b.y0 + b.h * 0.1), pt(b.x1 + b.h * 0.42, b.y1 + b.h * 0.1), pt(b.x0 + b.h * 0.2, b.y1 + b.h * 0.1)], '#17335f', ' opacity=".10"');
  for (const b of order) {
    if (b.k === 'u') continue;
    const [top, left, right] = PAINT[b.k] || PAINT.body, z = b.h;
    out += quad([pt(b.x0, b.y1), pt(b.x1, b.y1), pt(b.x1, b.y1, z), pt(b.x0, b.y1, z)], left) + quad([pt(b.x1, b.y1), pt(b.x1, b.y0), pt(b.x1, b.y0, z), pt(b.x1, b.y1, z)], right)
      + quad([pt(b.x0, b.y0, z), pt(b.x1, b.y0, z), pt(b.x1, b.y1, z), pt(b.x0, b.y1, z)], top);
    const dx = b.x1 - b.x0, dy = b.y1 - b.y0;
    if (b.k === 'body' && Math.min(dx, dy) * s > 7) {                 // machine window on the front, cobalt lid on the top
      out += quad([pt(b.x0 + dx * 0.16, b.y1, z * 0.32), pt(b.x0 + dx * 0.7, b.y1, z * 0.32), pt(b.x0 + dx * 0.7, b.y1, z * 0.8), pt(b.x0 + dx * 0.16, b.y1, z * 0.8)], '#3a4a66')
        + quad([pt(b.x0 + dx * 0.24, b.y0 + dy * 0.24, z), pt(b.x1 - dx * 0.24, b.y0 + dy * 0.24, z), pt(b.x1 - dx * 0.24, b.y1 - dy * 0.24, z), pt(b.x0 + dx * 0.24, b.y1 - dy * 0.24, z)], '#cfe0fb');
    } else if (b.k === 'belt' && Math.min(dx, dy) * s > 3) {
      const m = Math.min(dx, dy) * 0.2;
      out += quad([pt(b.x0 + m, b.y0 + m, z), pt(b.x1 - m, b.y0 + m, z), pt(b.x1 - m, b.y1 - m, z), pt(b.x0 + m, b.y1 - m, z)], '#8793aa');
    }
  }
  return out + '</svg>';
}
const urls = new WeakMap<object, string>();
export function sketchUrl(sk: Sketch | null | undefined, w = 320, h = 180) {
  const hit = sk && w === 320 ? urls.get(sk) : '';
  if (hit) return hit;
  const u = 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(sketchSvg(sk, w, h));
  if (sk && w === 320) urls.set(sk, u);
  return u;
}
