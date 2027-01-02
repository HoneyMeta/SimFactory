<template>
  <div class="plv" data-k="daq-plat">
    <div class="plb">
      <span class="cnt" :class="{ full: p?.n }" data-k="daq-plat-n"><i />{{ $t('daq.platGot', [p?.n ?? 0]) }}</span>
      <span v-if="p?.other" class="bad" data-k="daq-plat-other">{{ $t('daq.platOther', [p.other]) }}</span>
      <span class="grow" />
      <span v-if="p && !p.wan" class="cut"><i />{{ $t('daq.wanOff') }}</span>
      <button class="plc-btn" :disabled="!p || readOnly" data-k="daq-wan" @click="wan(!p.wan)"><el-icon><component :is="p?.wan === false ? 'Connection' : 'SwitchButton'" /></el-icon>{{ $t(p?.wan === false ? 'daq.wanConnect' : 'daq.wanCut') }}</button>
    </div>
    <div class="plm">
      <div class="ls"><table>
        <thead><tr><th>{{ $t('daq.point') }}</th><th class="r">{{ $t('daq.platValue') }}</th><th class="r">{{ $t('daq.platTime') }}</th></tr></thead>
        <tbody><tr v-for="t in list" :key="t.name" :class="{ on: t.name === cur }" :data-plat="t.name" @click="pick = t.name">
          <td><button class="nm mono" :aria-pressed="t.name === cur">{{ t.name }}</button></td>
          <td class="r mono"><b>{{ t.last ? num(t.last.v) : '—' }}</b> <small>{{ t.unit }}</small></td>
          <td class="r mono" :class="{ bad: t.last && far(t.last.t) }">{{ t.last ? when(t.last.t) : $t('daq.platNone') }}</td></tr></tbody>
      </table></div>
      <div ref="box" class="plc-c" data-k="daq-plat-chart">
        <svg v-if="pts.length" :viewBox="`0 0 ${w} ${h}`" :width="w" :height="h" role="img" :aria-label="cur">
          <line v-for="y in grid.y" :key="'y' + y.v" class="gl" :x1="L" :x2="w - 8" :y1="y.y" :y2="y.y" /><text v-for="y in grid.y" :key="'t' + y.v" class="tx" :x="L - 6" :y="y.y + 3.5" text-anchor="end">{{ y.v }}</text>
          <text v-for="x in grid.x" :key="'x' + x.t" class="tx" :x="x.x" :y="h - 5" text-anchor="middle">{{ clock(x.t) }}</text>
          <g v-for="(g, i) in holes" :key="'g' + i" data-hole><rect class="gap" :x="g.x" :y="T" :width="g.w" :height="h - T - B" /><text v-if="g.w > 50" class="gt" :x="g.x + g.w / 2" :y="T + 13" text-anchor="middle">{{ $t('daq.platGap', [g.s]) }}</text></g>
          <polyline v-for="(l, i) in lines" :key="'l' + i" class="ln" :points="l" />
          <circle v-for="q in pts" :key="q.n" :class="['pt', { late: q.late }]" :cx="q.x" :cy="q.y" r="2.6"><title>{{ clock(q.t) }}  {{ num(q.v) }}</title></circle>
        </svg>
        <div v-else class="emp muted">{{ $t(p?.n ? 'daq.platFar' : 'daq.platEmpty') }}</div>
        <div v-if="pts.some((q) => q.late)" class="lg"><i class="late" />{{ $t('daq.platLate') }}</div>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
// The other end of the upload: what the platform has received, filed under the time it goes by, and the curve of one point with its
// gaps. The line to the outside can be cut here to see what the gateway makes of it.
import { $t } from '../../i18n';
import { computed, onBeforeUnmount, onMounted, ref } from 'vue';
import { dq, num, readOnly, wan } from './state';

const SPAN = 180, L = 52, T = 8, B = 20;                              // seconds shown at most, margins
const p = computed(() => dq.plat), pick = ref('');
const every = computed(() => dq.data.platform.every_s);
const now = computed(() => dq.st?.t ?? 0);
const tasks = computed<any[]>(() => dq.data.task.points);
const cur = computed(() => (tasks.value.some((t) => t.name === pick.value) ? pick.value : tasks.value[0]?.name));
const low = (s: any) => String(s).trim().toLowerCase();
/** All values of a point as the platform has them: {n, t: filed under, at: arrived, v}. */
const series = (name: string) => { const k = low(name); return (p.value?.rows || []).flatMap((r: any) => { const f = Object.keys(r.v).find((x) => low(x) === k); return f ? [{ n: r.n, t: r.t, at: r.at, v: Number(r.v[f]) }] : []; }); };
const list = computed(() => tasks.value.map((t) => ({ name: t.name, unit: t.unit, last: series(t.name).sort((a: any, b: any) => a.t - b.t).pop() })));
const two = (x: number) => String(x).padStart(2, '0');
const at = (t: number) => new Date((dq.data.platform.epoch + t) * 1000);
const clock = (t: number) => { const d = at(t); return `${two(d.getUTCHours())}:${two(d.getUTCMinutes())}:${two(d.getUTCSeconds())}`; };
const far = (t: number) => Math.abs(t - now.value) > 86400;           // filed under a completely different day
const when = (t: number) => (far(t) ? at(t).toISOString().slice(0, 10) + ' ' : '') + clock(t);

const box = ref<HTMLElement | null>(null), w = ref(420), h = ref(150);
let ro: ResizeObserver | null = null;
onMounted(() => { ro = new ResizeObserver((e) => { const r = e[0].contentRect; w.value = Math.max(220, Math.floor(r.width)); h.value = Math.max(90, Math.floor(r.height)); }); if (box.value) ro.observe(box.value); });
onBeforeUnmount(() => ro?.disconnect());

const from = computed(() => Math.max(0, now.value - SPAN)), span = computed(() => Math.max(60, Math.min(SPAN, now.value - from.value)));
const xOf = (t: number) => L + ((t - from.value) / span.value) * (w.value - L - 12);
const raw = computed(() => series(cur.value).filter((q: any) => q.t >= from.value - 1 && q.t <= now.value + 5).sort((a: any, b: any) => a.t - b.t || a.n - b.n));
const scale = computed(() => {
  const v = raw.value.map((q: any) => q.v), a = Math.min(...v), b = Math.max(...v), m = Math.max((b - a) * 0.12, Math.abs(b) * 0.002, 1e-3);
  return [a - m, b + m];
});
const yOf = (v: number) => T + (1 - (v - scale.value[0]) / (scale.value[1] - scale.value[0])) * (h.value - T - B);
const pts = computed<any[]>(() => raw.value.map((q: any) => ({ ...q, x: xOf(q.t), y: yOf(q.v), late: q.at - q.t > 3 })));
/** Longer than two and a half intervals without a value: a gap. The end of the curve counts as well. */
const breaks = computed(() => {
  const out: any[] = [], q = pts.value, max = Math.max(every.value, dq.work.up?.every_s || 0) * 2.5;
  for (let i = 1; i < q.length; i++) if (q[i].t - q[i - 1].t > max) out.push({ i, a: q[i - 1].t, b: q[i].t });
  if (q.length && now.value - q[q.length - 1].t > max) out.push({ i: q.length, a: q[q.length - 1].t, b: now.value });
  return out;
});
const holes = computed(() => breaks.value.map((g) => ({ x: xOf(g.a), w: xOf(g.b) - xOf(g.a), s: Math.round(g.b - g.a) })));
const lines = computed(() => {
  const cut = [0, ...breaks.value.map((g) => g.i), pts.value.length];
  return cut.slice(1).map((b, k) => pts.value.slice(cut[k], b).map((q) => `${q.x.toFixed(1)},${q.y.toFixed(1)}`).join(' ')).filter(Boolean);
});
const step = computed(() => [10, 15, 30, 60].find((s) => (s / span.value) * (w.value - L) > 76) || 60);     // room for the time under each line
const grid = computed(() => {
  const [a, b] = scale.value, n = h.value > 130 ? 3 : 2, d = Math.max(0, Math.min(4, Math.ceil(-Math.log10((b - a) / n)) + 1));
  return { y: Array.from({ length: n + 1 }, (_, i) => a + ((b - a) * (i + 0.5)) / (n + 1)).map((v) => ({ v: v.toFixed(d), y: yOf(v) })),
    x: Array.from({ length: 20 }, (_, i) => Math.ceil((from.value + 2) / step.value + i) * step.value).filter((t) => xOf(t) > L + 22 && xOf(t) < w.value - 32).map((t) => ({ t, x: xOf(t) })) };
});
</script>

<style scoped>
.plv { display: flex; flex-direction: column; min-height: 0; background: var(--ld-card); }
.plb { display: flex; align-items: center; flex-wrap: wrap; gap: 6px 10px; padding: 5px 12px 7px; flex: none; font-size: 11.5px; } .grow { flex: 1; } .bad { color: var(--hm-fault-ink); }
.cnt { display: inline-flex; align-items: center; gap: 5px; height: 22px; padding: 0 9px; border-radius: 11px; background: var(--hm-surface-3); color: var(--hm-text-2); white-space: nowrap; } .cnt i, .cut i { width: 7px; height: 7px; border-radius: 50%; background: var(--hm-text-3); } .cnt.full { background: var(--hm-run-soft); color: var(--hm-run-ink); } .cnt.full i { background: var(--hm-run); }
.cut { display: inline-flex; align-items: center; gap: 5px; color: var(--hm-fault-ink); font-weight: 600; } .cut i { background: var(--hm-fault); }
.plm { flex: 1; min-height: 0; display: flex; border-top: 1px solid var(--hm-surface-3); }
.ls { flex: 0 0 min(390px, 46%); overflow: auto; border-right: 1px solid var(--ld-ln); }
table { width: 100%; border-collapse: collapse; font-size: 12px; } th { position: sticky; top: 0; background: var(--ld-card); text-align: left; font-weight: 500; font-size: 11px; color: var(--hm-text-2); padding: 5px 10px 4px; border-bottom: 1px solid var(--ld-ln2); white-space: nowrap; } .r { text-align: right; }
td { padding: 4px 10px; border-bottom: 1px solid var(--hm-surface-3); white-space: nowrap; } td small { font-size: 11px; color: var(--hm-text-2); font-family: var(--hm-font); } tbody tr { cursor: pointer; } tbody tr:hover { background: var(--ld-hov); } tr.on { background: var(--ld-selbg); } .nm { border: 0; background: none; padding: 0; font-size: 12px; font-weight: 600; color: var(--ld-tx); cursor: pointer; }
.plc-c { flex: 1; min-width: 0; min-height: 0; position: relative; overflow: hidden; } .plc-c svg { display: block; position: absolute; inset: 0; } .emp { padding: 14px; font-size: 12px; line-height: 1.6; }
.gl { stroke: var(--hm-surface-3); } .tx { font-size: 10.5px; fill: var(--hm-text-2); font-variant-numeric: tabular-nums; } .ln { fill: none; stroke: var(--ld-acc); stroke-width: 1.6; } .pt { fill: var(--ld-acc); } .pt.late { fill: var(--hm-amber-ink); }
.gap { fill: var(--hm-fault-soft); opacity: .7; } .gt { font-size: 11px; fill: var(--hm-fault-ink); }
.lg { position: absolute; right: 12px; top: 6px; display: flex; align-items: center; gap: 5px; font-size: 11px; color: var(--hm-text-2); background: var(--ld-card); border-radius: 8px; padding: 1px 7px; } .lg i { width: 7px; height: 7px; border-radius: 50%; background: var(--hm-amber-ink); }
.dq:not(.wide) .plm { flex-direction: column; } .dq:not(.wide) .ls { flex: 0 1 auto; max-height: 55%; border-right: 0; border-bottom: 1px solid var(--ld-ln); } .dq:not(.wide) .plc-c { min-height: 130px; } .dq:not(.wide) td, .dq:not(.wide) th { padding-left: 7px; padding-right: 7px; }
button:focus-visible { outline: 2px solid var(--ld-acc); outline-offset: 1px; }
</style>
