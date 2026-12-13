<template>
  <div ref="box" class="sch" :class="{ fit: zoom === 0, probing: showPins }" @wheel="onWheel" @pointerdown="onDown" @pointermove="onMove" @pointerup="onUp">
    <!-- eslint-disable-next-line vue/no-v-html -->
    <svg class="sch-svg" :viewBox="box0.vb" :width="zoom ? box0.w * zoom : undefined" :height="zoom ? box0.h * zoom : undefined"
      xmlns="http://www.w3.org/2000/svg" data-k="circuit-sheet" @click="onClick" @contextmenu="onCtx" v-html="svg" />
  </div>
</template>

<script setup lang="ts">
// One sheet of the circuit schematic (symbols.ts draws it as one SVG string). Clicks are delegated: terminal -> 'term', wire -> 'wire',
// component -> 'dev'; right click on a wire -> 'wire-menu'. Ctrl + wheel zooms, dragging the background pans (when zoomed).
import { computed, ref } from 'vue';
import { drawSheet, pinMap, sheetBox } from './symbols';

const props = defineProps<{ nl: any; st: any; sheet: any; energised: boolean; std: boolean; sel: string; selWire?: string; pick: string[];
  showPins: boolean; probes: { a: string; b: string }; zoom: number; sheetName: (id: string) => string }>();
const emit = defineEmits<{ (e: 'dev', id: string): void; (e: 'term', ref: string): void; (e: 'wire', id: string): void;
  (e: 'wire-menu', id: string, ev: MouseEvent): void; (e: 'zoom', z: number): void; (e: 'blank'): void }>();

const box = ref<HTMLElement | null>(null);
const pins = computed(() => pinMap(props.nl));
const box0 = computed(() => sheetBox(props.sheet));
const svg = computed(() => drawSheet({ nl: props.nl, st: props.st, sheet: props.sheet, energised: props.energised, std: props.std, sel: props.sel,
  selWire: props.selWire, pick: props.pick, showPins: props.showPins, probes: props.probes }, pins.value, { sheetOf: props.sheetName }));

function target(e: Event) {
  const el = e.target as Element | null;
  return { term: el?.closest?.('[data-term]')?.getAttribute('data-term') || '', wire: el?.closest?.('[data-wire]')?.getAttribute('data-wire') || '',
    dev: el?.closest?.('[data-dev]')?.getAttribute('data-dev') || '' };
}
function onClick(e: MouseEvent) {
  if (moved) return;
  const t = target(e);
  if (t.term) emit('term', t.term);
  else if (t.wire) emit('wire', t.wire);
  else if (t.dev) emit('dev', t.dev);
  else emit('blank');
}
function onCtx(e: MouseEvent) {
  const t = target(e);
  if (t.wire) { e.preventDefault(); emit('wire-menu', t.wire, e); }
}
function onWheel(e: WheelEvent) {
  if (!e.ctrlKey) return;
  e.preventDefault();
  const z0 = props.zoom || (box.value ? box.value.clientWidth / box0.value.w : 1);
  emit('zoom', Math.max(0.4, Math.min(4, z0 * (e.deltaY < 0 ? 1.15 : 1 / 1.15))));
}
// drag to pan (zoomed)
let drag: { x: number; y: number; sl: number; st: number } | null = null;
let moved = false;
function onDown(e: PointerEvent) {
  moved = false;
  if (!props.zoom || e.button !== 0 || !box.value) return;
  const t = target(e);
  if (t.term || t.wire || t.dev) return;
  drag = { x: e.clientX, y: e.clientY, sl: box.value.scrollLeft, st: box.value.scrollTop };
}
function onMove(e: PointerEvent) {
  if (!drag || !box.value) return;
  const dx = e.clientX - drag.x, dy = e.clientY - drag.y;
  if (Math.abs(dx) + Math.abs(dy) > 3) moved = true;
  box.value.scrollLeft = drag.sl - dx; box.value.scrollTop = drag.st - dy;
}
function onUp() { drag = null; setTimeout(() => { moved = false; }, 0); }
</script>

<style scoped>
.sch { position: relative; overflow: auto; background: var(--el-fill-color-lighter); border: 1px solid var(--el-border-color-lighter); border-radius: 4px; min-height: 0; }
.sch.fit .sch-svg { width: 100%; height: 100%; display: block; }
.sch-svg { display: block; user-select: none; font-family: 'Segoe UI', Arial, sans-serif; }
.sch :deep(.frame) { fill: #fff; stroke: #cbd5e1; stroke-width: 1px; vector-effect: non-scaling-stroke; }
.sch :deep(.zone) { fill: #f8fafc; stroke: #cbd5e1; stroke-width: 1px; vector-effect: non-scaling-stroke; }
.sch :deep(.zn) { font-size: 12px; fill: #475569; text-anchor: middle; font-weight: 600; }
.sch :deep(.zl) { font-size: 8.5px; fill: #64748b; text-anchor: middle; }
.sch :deep(.sy) { fill: none; stroke: #1f2937; stroke-width: 1.3px; vector-effect: non-scaling-stroke; stroke-linecap: round; stroke-linejoin: round; }
.sch :deep(.sy.bg) { fill: #fff; }
.sch :deep(.sy.fi) { fill: #1f2937; }
.sch :deep(.sy.da) { stroke-dasharray: 3 2; stroke-width: 1px; }
.sch :deep(.sy.th) { stroke-width: 2.6px; }
.sch :deep(.sy.cl) { stroke: #15803d; stroke-width: 1.8px; }
.sch :deep(.sy.on) { fill: #fde68a; stroke: #b45309; }
.sch :deep(.sy.run) { fill: #dcfce7; stroke: #15803d; }
.sch :deep(.sy.hum) { fill: #fee2e2; stroke: #b91c1c; }
.sch :deep(.sy.bad) { stroke: #dc2626; stroke-width: 1.8px; }
.sch :deep(.sy.lit) { stroke: #1f2937; }
.sch :deep(.lit-green) { fill: #4ade80; } .sch :deep(.lit-red) { fill: #f87171; } .sch :deep(.lit-yellow) { fill: #facc15; }
.sch :deep(.lit-white) { fill: #fef9c3; } .sch :deep(.lit-blue) { fill: #60a5fa; }
.sch :deep(.w) { fill: none; stroke: #334155; stroke-width: 1.2px; vector-effect: non-scaling-stroke; stroke-linejoin: round; }
.sch :deep(.w.user) { stroke: #7c3aed; stroke-dasharray: 5 3; }
.sch :deep(.w.live-ac) { stroke: #dc2626; stroke-width: 2px; }
.sch :deep(.w.live-dc) { stroke: #2563eb; stroke-width: 2px; }
.sch :deep(.w.selw) { stroke-width: 3px; filter: drop-shadow(0 0 1.5px #f59e0b); }
.sch :deep(.wh) { fill: none; stroke: transparent; stroke-width: 9px; vector-effect: non-scaling-stroke; cursor: pointer; pointer-events: stroke; }
.sch :deep(.wh:hover) { stroke: rgba(245, 158, 11, 0.28); }
.sch :deep(.dot) { fill: #1f2937; }
.sch :deep(.xa) { fill: #7c3aed; }
.sch :deep(.no) { font-size: 9.5px; fill: #0f172a; cursor: pointer; }
.sch :deep(.no.user) { fill: #7c3aed; }
.sch :deep(.xs) { font-size: 9px; fill: #7c3aed; }
.sch :deep(.tn) { font-size: 8px; fill: #64748b; }
.sch :deep(.dc) { font-size: 11.5px; fill: #0f172a; font-weight: 600; cursor: pointer; }
.sch :deep(.dc.rv) { fill: #b45309; }
.sch :deep(.tm) { font-size: 21px; text-anchor: middle; dominant-baseline: central; fill: #0f172a; }
.sch :deep(.ts) { font-size: 9px; text-anchor: middle; dominant-baseline: central; fill: #334155; }
.sch :deep(.tp) { font-size: 10px; text-anchor: middle; fill: #0f172a; font-weight: 600; }
.sch :deep(.xrl) { fill: none; stroke: #94a3b8; stroke-width: 1px; vector-effect: non-scaling-stroke; }
.sch :deep(.xt) { font-size: 8px; text-anchor: middle; fill: #334155; }
.sch :deep(.xh) { font-size: 9px; text-anchor: middle; fill: #0f172a; font-weight: 600; }
.sch :deep(.part) { cursor: pointer; }
.sch :deep(.part .hit) { fill: transparent; stroke: none; }
.sch :deep(.part:hover .hit) { fill: rgba(59, 130, 246, 0.07); }
.sch :deep(.part.sel .hit) { fill: rgba(59, 130, 246, 0.12); stroke: #3b82f6; stroke-width: 1px; stroke-dasharray: 3 2; vector-effect: non-scaling-stroke; }
.sch :deep(.pin) { fill: #fff; stroke: #2563eb; stroke-width: 1.2px; vector-effect: non-scaling-stroke; cursor: crosshair; }
.sch :deep(.pin:hover) { fill: #bfdbfe; }
.sch :deep(.pin.pa) { fill: #ef4444; stroke: #991b1b; }
.sch :deep(.pin.pb) { fill: #111827; stroke: #111827; }
.sch :deep(.pin.pk) { fill: #a855f7; stroke: #6b21a8; }
</style>
