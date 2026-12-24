// Chart colors and reference lines, without ECharts: the design entry (loaded with the first page) uses them, ECharts loads with the first chart.
/** Categorical colors: cobalt, cyan, amber, purple, turquoise, magenta, slate, sky blue. The first three are most common, with distinct lightness for color-vision accessibility. */
export const PALETTE = ['#1463d6', '#0ba5c4', '#d9822b', '#6d5ae6', '#12a37f', '#d9466f', '#64748b', '#5b9bf0'];

/** Semantic colors (match status colors in tokens.css) */
export const CH = {
  primary: '#1463d6', cyan: '#0ba5c4', amber: '#d9822b', violet: '#6d5ae6',
  ok: '#15a34a', warn: '#d99a16', bad: '#dc2b2b', idle: '#d99a16', setup: '#1463d6', offline: '#94a3b8',
  /** Reference lines (target, average, control limits): medium-gray dashed lines; use bad for limit violations. */
  ref: '#7b8aa0', grid: '#edf1f6', axis: '#cbd5e1', text: '#0f1b2d', text2: '#44536a', text3: '#7b8aa0',
  /** Light bar fill (comparison baseline, previous period) */
  soft: 'rgba(20, 99, 214, .16)',
};
/** Equipment state → color (running/idle/changeover/downtime/offline) */
export const STATE_COLOR: Record<string, string> = { running: CH.ok, Executing: CH.ok, idle: CH.idle, Idle: CH.idle, setup: CH.setup, Setup: CH.setup, down: CH.bad, Stopped: CH.bad, offline: CH.offline };

/** Sequential color scale (heatmaps, ranges): light → dark cobalt */
export function seq(n: number, from = '#d3e3fb', to = '#0c479f') {
  const a = hex(from), b = hex(to);
  return Array.from({ length: n }, (_, i) => { const t = n === 1 ? 1 : i / (n - 1); return `rgb(${a.map((v, k) => Math.round(v + (b[k] - v) * t)).join(',')})`; });
}
function hex(h: string) { const s = h.replace('#', ''); return [0, 2, 4].map((i) => parseInt(s.slice(i, i + 2), 16)); }

/** Reference line style: spread into a markLine data item: { yAxis: v, ...targetLine('Target') } */
export function targetLine(label: string, color = CH.ref) {
  return { name: label, lineStyle: { color, type: 'dashed', width: 1 }, label: { formatter: label, position: 'insideEndTop', color, fontSize: 11 } };
}
