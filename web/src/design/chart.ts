// Shared ECharts theme: colors, axes, tooltips, legends, and donut labels for all pages; applied automatically by components/Chart.vue.
// Pages should only define data and chart types, not hardcode colors; use the exported CH for semantic colors (pass/warning/fail, target lines).
//   import { CH, PALETTE, seq } from '../design/chart';
//   series: [{ type: 'bar', data, itemStyle: { color: CH.bad } }]
//   markLine: { data: [{ yAxis: 0.85, ...targetLine('Target 85%') }] }
// Donut charts (pie + radius array): show unclipped "name + percentage" labels outside, aligned in a column on each side (outer radius capped at 60% for label space); use a right-side legend for more than 6 slices.
import { $t } from '../i18n';
import * as echarts from 'echarts';

export * from './colors';
import { CH, PALETTE } from './colors';

const FONT = '"HM Sans", "HarmonyOS Sans SC", "PingFang SC", "Microsoft YaHei UI", "Microsoft YaHei", "Segoe UI", system-ui, sans-serif';
const NUMF = FONT;
const axis = (vert = false, k = 1) => ({
  axisLine: { show: !vert, lineStyle: { color: CH.axis } },
  axisTick: { show: false },
  axisLabel: { color: CH.text3, fontSize: 11 * k, fontFamily: NUMF, hideOverlap: true },
  splitLine: { show: vert, lineStyle: { color: CH.grid } },
  nameTextStyle: { color: CH.text3, fontSize: 11 * k },
});

/** Theme (k = density --hm-scale: 1 / 1.125 / 1.25) */
export const buildTheme = (k = 1) => ({
  color: PALETTE,
  backgroundColor: 'transparent',
  textStyle: { fontFamily: FONT, color: CH.text2, fontSize: 12 * k },
  title: { textStyle: { color: CH.text, fontSize: 13 * k, fontWeight: 600 }, subtextStyle: { color: CH.text3 } },
  legend: { textStyle: { color: CH.text2, fontSize: 12 * k }, icon: 'roundRect', itemWidth: 9 * k, itemHeight: 9 * k, itemGap: 16, pageIconColor: CH.primary, pageTextStyle: { color: CH.text3 } },
  tooltip: {
    backgroundColor: 'rgba(255,255,255,.96)', borderColor: '#e2e8f0', borderWidth: 1, padding: [8, 10],
    textStyle: { color: CH.text, fontSize: 12 * k, fontFamily: FONT },
    extraCssText: 'box-shadow: 0 2px 6px rgba(15,32,60,.08), 0 10px 28px rgba(15,32,60,.12); border-radius: 10px;',
    axisPointer: { lineStyle: { color: '#94a3b8', type: 'dashed' }, crossStyle: { color: '#94a3b8' }, shadowStyle: { color: 'rgba(20,99,214,.06)' } },
  },
  categoryAxis: axis(false, k),
  valueAxis: axis(true, k),
  timeAxis: axis(false, k),
  logAxis: axis(true, k),
  line: { symbol: 'circle', symbolSize: 6, showSymbol: false, smooth: false, lineStyle: { width: 2, cap: 'round', join: 'round' }, emphasis: { focus: 'series' } },
  bar: { barMaxWidth: 26, itemStyle: { borderRadius: [4, 4, 0, 0] } },
  pie: { itemStyle: { borderColor: '#fff', borderWidth: 2 } },
  scatter: { symbolSize: 6 },
  markLine: { symbol: 'none' },
  dataZoom: { borderColor: '#e2e8f0', fillerColor: 'rgba(20,99,214,.08)', handleStyle: { color: '#fff', borderColor: '#94a3b8' }, textStyle: { color: CH.text3 } },
});
export const THEME = buildTheme(1);
echarts.registerTheme('hm', THEME);
/** Theme name for the current density (registered on first use) */
export function chartScale() {
  try { return parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--hm-scale')) || 1; } catch { return 1; }
}
const made = new Set(['hm']);
export function themeName(k = chartScale()) {
  const n = k === 1 ? 'hm' : `hm-${k}`;
  if (!made.has(n)) { echarts.registerTheme(n, buildTheme(k)); made.add(n); }
  return n;
}

/** containLabel leaves room for tick labels only: an axis title in the middle needs its own (the scatter plots lost both titles). */
function axisNameRoom(o: any) {
  const mid = (a: any) => [a].flat().find((x: any) => x?.name && ['middle', 'center'].includes(x.nameLocation));
  const x = mid(o.xAxis), y = mid(o.yAxis);
  // a title at the end of a vertical axis sits where the legend row is: move the plot down so that both fit
  const lg = [o.legend].flat()[0], g = [o.grid].flat()[0];
  const top = lg && lg.show !== false && lg.bottom === undefined && lg.orient !== 'vertical' && !(Number(lg.top) > 20) && [o.yAxis].flat().some((a: any) => a?.name && (a.nameLocation ?? 'end') === 'end');
  return { ...(top && (typeof g?.top !== 'number' || g.top < 52) ? { top: 52 } : {}), ...(x ? { bottom: Math.max(24, (x.nameGap ?? 15) - 2) } : {}), ...(y ? { left: Math.max(24, (y.nameGap ?? 15) - 10) } : {}) };
}

/** Inspect only the page-provided grid: enable containLabel if omitted to prevent axis label clipping. */
function fixGrid(g: any, endLabel = false, room: { left?: number; bottom?: number; top?: number } = {}) {
  if (!g) return { left: 8, right: endLabel ? 44 : 12, top: 30, bottom: 8, containLabel: true, ...room };
  // endLabel: bars with their value written behind the end; containLabel does not reserve room for it, so the right margin stays (7.0.5: "100%" was cut off to "10")
  const one = (x: any) => (x.containLabel === undefined ? { ...x, containLabel: true, left: shrink(x.left), right: endLabel ? Math.max(44, Number(x.right) || 0) : shrink(x.right), bottom: shrink(x.bottom), ...room } : x);
  return Array.isArray(g) ? g.map(one) : one(g);
}
// Legacy pages reserve grid.left for axis labels (40~120); with containLabel, this leaves too much space
const shrink = (v: any) => (typeof v === 'number' && v > 16 ? Math.min(v, 16) : v);

/** Donut/pie labels: outside, aligned on both sides, name + percentage on two lines, no truncation; use a legend for many slices. */
function fixPie(s: any, height: number, k = 1) {
  if (s.type !== 'pie') return s;
  const n = (s.data || []).length;
  const out: any = { avoidLabelOverlap: true, minShowLabelAngle: 4, ...s };
  if (!s.label || s.label.position === undefined || s.label.position === 'outside') {
    out.label = {
      show: n <= 6, position: 'outside', alignTo: 'labelLine', edgeDistance: 6, bleedMargin: 4, minMargin: 4, overflow: 'none', lineHeight: 15 * k,
      formatter: '{b|{b}}\n{d|{d}%}',
      rich: { b: { color: CH.text2, fontSize: 11.5 * k }, d: { color: CH.text, fontSize: 12 * k, fontWeight: 600, fontFamily: NUMF } },
      ...(s.label || {}),
    };
    if (s.label?.formatter && !s.label.rich) out.label.rich = undefined;
    out.labelLine = { length: 10, length2: 14, smooth: 0.2, lineStyle: { color: CH.axis }, ...(s.labelLine || {}) };
    out.labelLayout = { hideOverlap: true, ...(s.labelLayout || {}) };
    // Leave room for outer labels: cap the outer radius at 60% (smaller for short charts)
    const r = Array.isArray(s.radius) ? s.radius : s.radius ? [0, s.radius] : ['44%', '62%'];
    const cap = height < 200 ? 54 : 60;
    const pct = (v: any) => (typeof v === 'string' && v.endsWith('%') ? parseFloat(v) : null);
    const o = pct(r[1]), i = pct(r[0]);
    if (n <= 6 && o !== null && o > cap) out.radius = [i !== null ? `${Math.round(i * cap / o)}%` : r[0], `${cap}%`];
  }
  return out;
}

/** Page option → themed option (default grid, tooltips, donut labels). */
export function themed(opt: any, height = 260, k = 1) {
  if (!opt) return opt;
  const o: any = { ...opt };
  const hasAxis = o.xAxis || o.yAxis;
  if (hasAxis) o.grid = fixGrid(o.grid, [o.series].flat().some((s: any) => (s?.type === 'bar' && s.label?.show && s.label.position === 'right') || s?.markLine?.data?.some((m: any) => m?.label?.position === 'end')), axisNameRoom(o));
  if (o.legend && !Array.isArray(o.legend) && o.legend.top === undefined && o.legend.bottom === undefined) o.legend = { ...o.legend, top: 0 };
  if (o.legend && !Array.isArray(o.legend) && o.legend.type === undefined) o.legend = { type: 'scroll', ...o.legend };
  if (o.series) {
    const list = (Array.isArray(o.series) ? o.series : [o.series]).map((s: any) => fixPie(s, height, k))
      // ECharts rounds mark lines to 2 decimals by default: a limit of 40.014 would be drawn at 40.01, outside the chart
      .map((s: any) => (s?.markLine && s.markLine.precision === undefined ? { ...s, markLine: { precision: 8, ...s.markLine } } : s));
    const pies = list.filter((s: any) => s.type === 'pie');
    // Many slices: hide labels and show a vertical legend on the right (with percentages)
    if (pies.length === 1 && (pies[0].data || []).length > 6 && !o.legend) {
      const tot = pies[0].data.reduce((a: number, x: any) => a + (Number(x.value) || 0), 0) || 1;
      o.legend = { type: 'scroll', orient: 'vertical', right: 0, top: 'middle', formatter: (nm: string) => { const x = pies[0].data.find((d: any) => d.name === nm); return `${nm}  ${((Number(x?.value) || 0) / tot * 100).toFixed(1)}%`; } };
      pies[0].center = pies[0].center || ['34%', '50%'];
    }
    o.series = list;
    if (pies.length && !o.tooltip) o.tooltip = { trigger: 'item', formatter: $t('chart.bCD') };
  }
  return o;
}
