<template>
  <div class="mm" data-k="circuit-meter">
    <div class="mm-body">
      <div class="mm-lcd" :class="{ warn: res?.violation, beep: res?.beep }">
        <div class="mm-mode">{{ modeShort(meter.mode) }}<span v-if="res?.live && (meter.mode === 'ohm' || meter.mode === 'cont')" class="mm-flag">{{ $t('circuit.meterLive') }}</span></div>
        <div class="mm-val" data-k="circuit-meter-value">{{ meter.busy ? '....' : res ? res.display : '----' }}</div>
        <div class="mm-unit">{{ res ? res.unit : '' }}<span v-if="res?.beep" class="mm-beep">{{ $t('circuit.beep') }}</span></div>
      </div>
      <svg class="mm-knob" viewBox="-50 -50 100 100">
        <circle r="30" class="kb" />
        <line x1="0" y1="0" :x2="kx" :y2="ky" class="kp" />
        <circle r="6" class="kc" />
        <g v-for="(m, i) in MODES" :key="m" class="km" :class="{ on: meter.mode === m }" :data-mode="m" @click="setMode(m)">
          <circle :cx="pos(i)[0]" :cy="pos(i)[1]" r="11" class="kh" />
          <text :x="pos(i)[0]" :y="pos(i)[1]">{{ modeShort(m) }}</text>
        </g>
      </svg>
      <div class="mm-jacks">
        <button class="jack red" :class="{ armed: meter.armed === 'a' }" data-k="probe-red" @click="meter.armed = 'a'">
          <i />{{ $t('circuit.probeRed') }}<b class="mono">{{ meter.a || '—' }}</b></button>
        <button class="jack black" :class="{ armed: meter.armed === 'b' }" data-k="probe-black" :disabled="!meter.a" @click="meter.armed = 'b'">
          <i />{{ $t('circuit.probeBlack') }}<b class="mono">{{ meter.b || '—' }}</b></button>
      </div>
    </div>
    <div class="mm-hint muted">{{ meter.armed === 'b' ? $t('circuit.meterHintBlack') : $t('circuit.meterHintRed') }}</div>
    <div class="mm-row">
      <span class="muted">{{ $t('circuit.holdWhileMeasuring') }}</span>
      <el-select v-model="meter.hold" size="small" clearable :placeholder="$t('circuit.holdNone')" style="width: 150px">
        <el-option v-for="c in holds" :key="c.id" :value="c.id" :label="`${c.id} ${c.label || ''}`" /></el-select>
    </div>
    <div class="mm-row">
      <el-button size="small" type="primary" :disabled="!meter.a || !meter.b" :loading="meter.busy" data-k="meter-measure" @click="meterRead(pid)">{{ $t('circuit.measureAgain') }}</el-button>
      <el-button size="small" :disabled="!meter.a" @click="swap">{{ $t('circuit.swapProbes') }}</el-button>
      <el-button size="small" :disabled="!meter.a" @click="clear">{{ $t('circuit.clearProbes') }}</el-button>
      <el-button v-if="hasProver" size="small" :loading="swapping" data-k="meter-swap" :title="$t('circuit.meterSwapHint')" @click="newMeter">{{ $t('circuit.meterSwap') }}</el-button>
    </div>
    <div v-if="res?.violation" class="mm-alert">{{ $t('circuit.meterOhmLive') }}</div>
    <div v-if="meter.err" class="mm-alert">{{ meter.err }}</div>
  </div>
</template>

<script setup lang="ts">
// Virtual multimeter: knob (AC V, DC V, ohms, continuity), red / black probes placed by clicking terminals on the schematic,
// an optional push button held while measuring (e.g. hold SB2 to check the start branch with the power off).
import { $t } from '../../i18n';
import { computed, ref } from 'vue';
import { ElMessage } from 'element-plus';
import { ck, holdable, meter, meterRead, swapMeter } from './state';

const props = defineProps<{ pid: string }>();
const MODES = ['acv', 'dcv', 'ohm', 'cont'];
const ANG = [-135, -45, 45, 135];
const pos = (i: number) => { const a = ((ANG[i] - 90) * Math.PI) / 180; return [Math.round(40 * Math.cos(a) * 10) / 10, Math.round(40 * Math.sin(a) * 10) / 10]; };
const ki = computed(() => Math.max(0, MODES.indexOf(meter.mode)));
const kx = computed(() => pos(ki.value)[0] * 0.62);
const ky = computed(() => pos(ki.value)[1] * 0.62);
const res = computed(() => meter.res);
const holds = computed(() => holdable(ck.data?.netlist));
const modeShort = (m: string) => ({ acv: 'V~', dcv: 'V=', ohm: 'Ω', cont: '♪' } as any)[m] || m;

function setMode(m: string) {
  if (meter.mode === m) return;
  meter.mode = m; meter.res = null;
  // voltage ranges read at once; resistance / continuity wait for "measure again" (the probes may still sit on live terminals)
  if (meter.a && meter.b && (m === 'acv' || m === 'dcv')) meterRead(props.pid);
}
function swap() { const a = meter.a; meter.a = meter.b || a; meter.b = meter.b ? a : ''; if (meter.a && meter.b) meterRead(props.pid); }
function clear() { meter.a = ''; meter.b = ''; meter.res = null; meter.err = ''; meter.armed = 'a'; }
/** A circuit with a test socket (XS, a known live point): the meter in hand may have failed; fetch another one from the tool store. */
const hasProver = computed(() => (ck.data?.netlist?.components || []).some((c: any) => c.type === 'prover'));
const swapping = ref(false);
async function newMeter() {
  swapping.value = true;
  try { await swapMeter(props.pid); meter.res = null; meter.err = ''; ElMessage.success($t('circuit.meterSwapped')); }
  catch (e: any) { ElMessage.warning(e?.message || String(e)); }
  finally { swapping.value = false; }
}
</script>

<style scoped>
.mm { display: flex; flex-direction: column; gap: 6px; font-size: 12px; }
.mm-body { display: grid; grid-template-columns: 1fr 96px; grid-template-rows: auto auto; gap: 6px; padding: 8px; border-radius: 10px;
  background: #fbbf24; border: 1px solid #d97706; box-shadow: inset 0 0 0 3px #fcd34d; }
.mm-lcd { grid-column: 1; background: #d9e4c8; border: 2px solid #4b5563; border-radius: 4px; padding: 4px 8px; color: #111827; font-family: Consolas, monospace; min-height: 66px; }
.mm-lcd.warn { background: #fecaca; }
.mm-lcd.beep { background: #bbf7d0; }
.mm-mode { font-size: 11px; display: flex; gap: 6px; align-items: center; }
.mm-flag { font-size: 10px; background: #b91c1c; color: #fff; padding: 0 4px; border-radius: 2px; }
.mm-val { font-size: 30px; line-height: 1.1; text-align: right; letter-spacing: 1px; }
.mm-unit { text-align: right; font-size: 12px; display: flex; justify-content: flex-end; gap: 6px; }
.mm-beep { color: #15803d; font-weight: 700; }
.mm-knob { grid-column: 2; grid-row: 1 / span 2; width: 96px; height: 96px; }
.mm-knob .kb { fill: #374151; stroke: #111827; stroke-width: 2; }
.mm-knob .kp { stroke: #f9fafb; stroke-width: 5; stroke-linecap: round; }
.mm-knob .kc { fill: #9ca3af; }
.mm-knob .km { cursor: pointer; }
.mm-knob .kh { fill: #fef3c7; stroke: #92400e; stroke-width: 1.5; }
.mm-knob .km.on .kh { fill: #111827; }
.mm-knob text { font-size: 10px; text-anchor: middle; dominant-baseline: central; fill: #111827; font-weight: 700; pointer-events: none; }
.mm-knob .km.on text { fill: #fde68a; }
.mm-jacks { grid-column: 1; display: flex; gap: 6px; }
.jack { flex: 1; display: flex; align-items: center; gap: 4px; border: 1px solid #92400e; background: #fffbeb; border-radius: 4px; padding: 3px 6px; cursor: pointer; font-size: 11px; color: #111827; min-width: 0; }
.jack:disabled { opacity: 0.55; cursor: default; }
.jack i { width: 10px; height: 10px; border-radius: 50%; flex: none; }
.jack.red i { background: #ef4444; } .jack.black i { background: #111827; }
.jack.armed { outline: 2px solid #2563eb; }
.jack b { margin-left: auto; font-weight: 600; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.mm-hint { font-size: 11.5px; }
.mm-row { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
.mm-alert { font-size: 12px; padding: 4px 8px; border-radius: 4px; background: var(--el-color-danger-light-9); color: var(--el-color-danger); border: 1px solid var(--el-color-danger-light-5); }
.muted { color: var(--el-text-color-secondary); } .mono { font-family: Consolas, monospace; }
</style>
