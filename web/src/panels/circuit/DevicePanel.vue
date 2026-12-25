<template>
  <div ref="host" class="dp" data-k="circuit-devpanel">
    <div class="dp-box" :style="boxStyle">
      <div v-for="(fr, i) in frames" :key="'f' + i" class="dp-frame" :style="place(fr.at, fr.size)"><span>{{ fr.label }}</span></div>
      <div v-for="it in items" :key="it.dev" class="dp-it" :class="['t-' + it.c.type, { wide: isWide(it) }]" :style="place(it.at)" :data-dev="it.dev" :title="`${it.dev} ${it.c.label || ''}`">
        <!-- push buttons: pressed while held -->
        <template v-if="it.c.type === 'button' && it.c.params?.kind !== 'estop'">
          <button class="pj-pb" :class="['c-' + (dv(it).color || 'green'), { down: dv(it).pressed }]" :disabled="!can" @pointerdown.prevent="press(it.dev)"
            @pointerup="release(it.dev)" @pointerleave="release(it.dev)" />
        </template>
        <template v-else-if="it.c.type === 'button'">
          <button class="es" :class="{ down: dv(it).pressed }" :disabled="!can" @click="op(it.dev, 'press')" />
          <a v-if="dv(it).pressed" class="lnk small" @click="op(it.dev, 'reset')">{{ $t('circuit.estopTurn') }}</a>
        </template>
        <template v-else-if="it.c.type === 'switch'">
          <button class="lever" :class="{ on: dv(it).on }" :disabled="!can" @click="op(it.dev, dv(it).on ? 'off' : 'on')"><i /></button>
          <span class="small" :class="dv(it).on ? 'ok' : 'muted'">{{ dv(it).on ? 'ON' : 'OFF' }}<b v-if="dv(it).tripped" class="bad"> {{ $t('circuit.tripped') }}</b></span>
        </template>
        <template v-else-if="it.c.type === 'fr'">
          <div class="frbox" :class="{ trip: dv(it).tripped }"><i :style="{ width: Math.min(100, (dv(it).heat || 0) * 100) + '%' }" /></div>
          <el-button size="small" :disabled="!can || !dv(it).tripped" @click="op(it.dev, 'reset')">{{ $t('circuit.opReset') }}</el-button>
        </template>
        <template v-else-if="it.c.type === 'selector' || it.c.type === 'handle'">
          <div class="sel" :class="{ hd: it.c.type === 'handle' }">
            <button v-for="p in dv(it).positions || []" :key="p" :class="{ on: dv(it).pos === p }" :disabled="!can"
              @pointerdown.prevent="selectPos(it, p)" @pointerup="springBack(it, p)" @pointerleave="springBack(it, p)">{{ posLabel(it, p) }}</button>
          </div>
        </template>
        <template v-else-if="it.c.type === 'limit' && it.momentary">
          <button class="pj-pb mom" :class="{ down: dv(it).on }" :disabled="!can || !(it.c.ops || []).length" @pointerdown.prevent="actuate(it.dev)"
            @pointerup="unactuate(it.dev)" @pointerleave="unactuate(it.dev)" />
        </template>
        <template v-else-if="it.c.type === 'limit'">
          <button class="sq" :class="{ on: dv(it).on }" :disabled="!can || !(it.c.ops || []).length" @click="op(it.dev, dv(it).on ? 'release' : 'actuate')">
            {{ dv(it).on ? $t('circuit.sqActuated') : $t('circuit.sqReleased') }}</button>
        </template>
        <template v-else-if="it.c.type === 'connector'">
          <button class="sq" :class="{ on: dv(it).plugged }" :disabled="!can" @click="op(it.dev, dv(it).plugged ? 'unplug' : 'plug')">
            {{ dv(it).plugged ? $t('circuit.plugged') : $t('circuit.unplugged') }}</button>
        </template>
        <template v-else-if="it.c.type === 'lamp'">
          <span class="pj-lamp" :class="[dv(it).lit ? 'lit c-' + (dv(it).color || 'green') : '']" />
        </template>
        <template v-else-if="it.c.type === 'motor'">
          <span class="mot" :class="{ run: dv(it).running, hum: dv(it).hum }">M</span>
          <!-- 7.0 S11: turn the shaft by hand (power off, locked out) to feel a jammed pump -->
          <a v-if="can && (it.c.ops || []).includes('turn')" class="lnk small" data-k="motor-turn" @click="op(it.dev, 'turn')">{{ $t('circuit.turnShaft') }}</a>
          <span v-if="dv(it).hand" class="small" :class="dv(it).hand === 'stiff' ? 'bad' : 'ok'">{{ dv(it).hand === 'stiff' ? $t('circuit.shaftStiff') : $t('circuit.shaftFree') }}</span>
        </template>
        <template v-else-if="it.c.type === 'vfd'">
          <!-- drive: keypad display and the CHARGE lamp (lit while the DC link is above the safe voltage, also after the mains are off) -->
          <div class="pj-vfd"><span class="pj-vfd-lcd mono">{{ dv(it).display || '' }}</span>
            <span class="pj-chg" :class="{ on: dv(it).charge }" data-k="vfd-charge" :title="$t('circuit.chargeLamp')">CHARGE</span></div>
        </template>
        <span class="cap" :style="capStyle(it)"><b>{{ code(it.c) }}</b> {{ it.label }}</span>
      </div>
    </div>
    <div v-if="machine.length" class="dp-strip" data-k="circuit-machine">
      <span v-for="m in machine" :key="m.src" class="ms"><span class="muted">{{ mLabel[m.src] || m.label }}</span> <b class="mono">{{ fmtVal(m) }}</b> {{ m.unit }}</span>
    </div>
  </div>
</template>

<script setup lang="ts">
// Operating panel of the circuit (netlist "panel": {size, items: [{dev, at, label?, momentary?}], frames?: [{label, at, size}]}; without one, every
// hand-operated device and lamp in a row) and the machine-state strip (netlist "machine" rows).
import { $t } from '../../i18n';
import { computed, onBeforeUnmount, onMounted, ref } from 'vue';
import { ElMessage } from 'element-plus';
import { ck, operate } from './state';

const props = defineProps<{ pid: string; can: boolean; std: boolean }>();
const host = ref<HTMLElement | null>(null);
const avail = ref(360);
let ro: ResizeObserver | null = null;
onMounted(() => { if (host.value) { avail.value = host.value.clientWidth || 360; ro = new ResizeObserver(() => { avail.value = host.value?.clientWidth || avail.value; }); ro.observe(host.value); } });
onBeforeUnmount(() => ro?.disconnect());
/** Pixels per panel grid unit: the panel fits the column (14 to 24 px). */
const U = computed(() => Math.max(14, Math.min(24, Math.floor((avail.value - 6) / Math.max(1, size.value[0])))));
const nl = computed(() => ck.data?.netlist || {});
const byId = computed<Record<string, any>>(() => Object.fromEntries((nl.value.components || []).map((c: any) => [c.id, c])));
const panel = computed(() => nl.value.panel || null);
const items = computed(() => {
  let list: any[] = panel.value?.items || [];
  if (!list.length) {
    const auto = (nl.value.components || []).filter((c: any) => c.operator || c.type === 'lamp');
    list = auto.map((c: any, i: number) => ({ dev: c.id, at: [1 + (i % 6) * 4, 1 + Math.floor(i / 6) * 4] }));
  }
  return list.filter((x: any) => byId.value[x.dev]).map((x: any) => ({ ...x, c: byId.value[x.dev], label: x.label || byId.value[x.dev].label || '' }));
});
const frames = computed(() => panel.value?.frames || []);
const size = computed(() => {
  if (panel.value?.size) return panel.value.size;
  const n = items.value.length;
  return [Math.min(6, Math.max(1, n)) * 4 + 1, Math.ceil(Math.max(1, n) / 6) * 4 + 1];
});
const boxStyle = computed(() => ({ width: size.value[0] * U.value + 'px', height: size.value[1] * U.value + 'px' }));
const place = (at: number[], sz?: number[]) => { const u = U.value; return { left: at[0] * u + 'px', top: at[1] * u + 'px', ...(sz ? { width: sz[0] * u + 'px', height: sz[1] * u + 'px' } : {}) }; };
/** Captions stay inside the space up to the next device of the row, so long (English) names do not run into each other; a narrow caption may take a third line. */
function capStyle(it: any) {
  const near = items.value.filter((x: any) => x !== it && Math.abs(x.at[1] - it.at[1]) < 3).map((x: any) => Math.abs(x.at[0] - it.at[0]));
  const w = Math.floor(Math.min(...near, 99) * U.value) - 4;
  if (isWide(it) || w >= 70) return {};
  const below = items.value.some((x: any) => x.at[1] > it.at[1] && x.at[1] - it.at[1] < 5 && Math.abs(x.at[0] - it.at[0]) < 3);
  return { maxWidth: Math.max(36, w) + 'px', ...(below ? {} : { WebkitLineClamp: 3 }) };
}
const dv = (it: any) => ck.st?.devs?.[it.dev] || {};
const code = (c: any) => (props.std ? c.std || c.id : c.id);
const machine = computed(() => ck.st?.machine || []);
/** Strip labels from the translated netlist (the live state carries the source texts). */
const mLabel = computed<Record<string, string>>(() => Object.fromEntries((nl.value.machine || []).map((r: any) => [r.src, r.label])));
const posLabel = (it: any, p: string) => (it.c.params?.pos_labels || {})[p] || p;
/** Handles and selectors with more than two positions are laid out from their left edge at their natural width. */
const isWide = (it: any) => it.c.type === 'handle' || (it.c.type === 'selector' && (it.c.params?.positions || []).length > 2);

function fmtVal(m: any) {
  const v = m.value;
  if (m.fmt === 'dir') return v > 0 ? $t('circuit.dirFwd') : v < 0 ? $t('circuit.dirRev') : $t('circuit.dirStop');
  if (typeof v === 'boolean') return v ? $t('circuit.on') : $t('circuit.off');
  if (typeof v === 'number') return Math.abs(v) >= 100 ? v.toFixed(0) : v.toFixed(Math.abs(v) >= 10 ? 1 : 2);
  return v ?? '—';
}
async function op(dev: string, action: string, value: any = null, hold: any = null) {
  try { await operate(props.pid, dev, action, value, hold); } catch (e: any) { ElMessage.warning(e?.message || String(e)); }
}
// push buttons: held at least 0.3 s, so a quick click still reaches the running circuit
const downAt: Record<string, number> = {};
function press(dev: string) { downAt[dev] = Date.now(); op(dev, 'press'); }
function release(dev: string) {
  if (!downAt[dev]) return;
  const left = 300 - (Date.now() - downAt[dev]);
  delete downAt[dev];
  setTimeout(() => op(dev, 'release'), Math.max(0, left));
}
// momentary position switches (change-speed jog switches): operated while held
function actuate(dev: string) { downAt[dev] = Date.now(); op(dev, 'actuate'); }
function unactuate(dev: string) {
  if (!downAt[dev]) return;
  const left = 300 - (Date.now() - downAt[dev]);
  delete downAt[dev];
  setTimeout(() => op(dev, 'release'), Math.max(0, left));
}
// selector: spring-return positions (params.spring {pos: back}) act while held
const springs = (it: any) => it.c.params?.spring || {};
function selectPos(it: any, p: string) { if (p in springs(it)) downAt[it.dev + '#'] = Date.now(); op(it.dev, 'select', p); }
function springBack(it: any, p: string) {
  if (!(p in springs(it)) || !downAt[it.dev + '#']) return;
  const left = 300 - (Date.now() - downAt[it.dev + '#']);
  delete downAt[it.dev + '#'];
  setTimeout(() => op(it.dev, 'release'), Math.max(0, left));
}
</script>

<style scoped>
.dp { display: flex; flex-direction: column; gap: 6px; }
.dp-box { position: relative; background: #eef2f6; border: 1px solid var(--el-border-color); border-radius: 6px; overflow: visible; max-width: 100%; }
.dp-frame { position: absolute; border: 1px dashed #94a3b8; border-radius: 4px; }
.dp-frame span { position: absolute; top: -8px; left: 6px; font-size: 10px; background: #eef2f6; padding: 0 3px; color: #475569; }
.dp-it { position: absolute; display: flex; flex-direction: column; align-items: center; gap: 2px; width: 64px; transform: translateX(-10px); }
.dp-it.wide { width: max-content; align-items: flex-start; transform: none; }
.dp-it.wide .cap { text-align: left; max-width: 120px; }
.cap { font-size: 10.5px; text-align: center; line-height: 1.2; color: #1f2937; max-width: 70px; overflow: hidden; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; }
.cap b { font-weight: 700; }
.pj-pb { width: 34px; height: 34px; border-radius: 50%; border: 3px solid #475569; cursor: pointer; box-shadow: 0 3px 0 #334155; transition: transform 0.05s; }
.pj-pb.down { transform: translateY(2px); box-shadow: 0 1px 0 #334155; filter: brightness(0.85); }
.pj-pb:disabled, .es:disabled, .lever:disabled { cursor: default; opacity: 0.6; }
.c-green { background: #22c55e; } .c-red { background: #ef4444; } .c-yellow { background: #facc15; } .c-black { background: #1f2937; } .c-blue { background: #3b82f6; } .c-white { background: #f8fafc; }
.es { width: 40px; height: 40px; border-radius: 50%; background: radial-gradient(circle at 40% 35%, #f87171, #b91c1c); border: 4px solid #facc15; cursor: pointer; }
.es.down { transform: scale(0.92); filter: brightness(0.8); }
.lever { width: 30px; height: 40px; border-radius: 4px; background: #334155; border: 0; position: relative; cursor: pointer; }
.lever i { position: absolute; left: 8px; width: 14px; height: 16px; border-radius: 3px; background: #f97316; top: 20px; transition: top 0.1s; }
.lever.on i { top: 4px; }
.frbox { width: 46px; height: 8px; border: 1px solid #475569; border-radius: 2px; background: #fff; overflow: hidden; }
.frbox i { display: block; height: 100%; background: #f59e0b; }
.frbox.trip { border-color: #dc2626; } .frbox.trip i { background: #dc2626; }
.sel { display: flex; gap: 1px; background: #475569; padding: 1px; border-radius: 4px; }
.sel button { border: 0; background: #f1f5f9; font-size: 10.5px; padding: 3px 5px; cursor: pointer; min-width: 20px; }
.sel button.on { background: #1e40af; color: #fff; }
.sel.hd { background: #78350f; } .sel.hd button.on { background: #b45309; }
.pj-pb.mom { border-radius: 6px; background: #cbd5e1; width: 30px; height: 26px; }
.sq { font-size: 10.5px; border: 1px solid #64748b; border-radius: 4px; background: #fff; padding: 3px 6px; cursor: pointer; }
.sq.on { background: #dbeafe; border-color: #2563eb; }
.pj-lamp { width: 24px; height: 24px; border-radius: 50%; background: #cbd5e1; border: 2px solid #64748b; }
.pj-lamp.lit { box-shadow: 0 0 10px 3px rgba(250, 204, 21, 0.65); }
.mot { width: 30px; height: 30px; border-radius: 50%; border: 2px solid #475569; display: flex; align-items: center; justify-content: center; font-weight: 700; background: #fff; }
.mot.run { background: #dcfce7; border-color: #15803d; } .mot.hum { background: #fee2e2; border-color: #b91c1c; }
.pj-vfd { display: flex; flex-direction: column; align-items: center; gap: 3px; padding: 3px 5px; background: #1f2937; border-radius: 4px; }
.pj-vfd-lcd { min-width: 46px; height: 16px; line-height: 16px; text-align: right; font-size: 12px; padding: 0 4px; background: #0f172a; color: #f87171; border-radius: 2px; }
.pj-chg { font-size: 8.5px; letter-spacing: 0.5px; color: #64748b; display: flex; align-items: center; gap: 3px; }
.pj-chg::before { content: ''; width: 7px; height: 7px; border-radius: 50%; background: #475569; }
.pj-chg.on { color: #fca5a5; } .pj-chg.on::before { background: #ef4444; box-shadow: 0 0 6px 2px rgba(239, 68, 68, 0.6); }
.dp-strip { display: flex; flex-wrap: wrap; gap: 4px 12px; font-size: 12px; padding: 4px 8px; background: var(--el-fill-color-light); border-radius: 4px; }
.ms b { font-size: 13px; }
.small { font-size: 11px; } .muted { color: var(--el-text-color-secondary); } .mono { font-family: var(--hm-font-mono); } .ok { color: #15803d; } .bad { color: #dc2626; }
.lnk { cursor: pointer; color: var(--el-color-primary); }
</style>
