<template>
  <div class="sbn" :class="{ wide }">
    <div v-if="cells.length > 1 || d?.layer" class="bar">
      <el-select v-if="cells.length > 1" v-model="bid" size="small" style="width: 150px" :placeholder="$t('sensors.cell')">
        <el-option v-for="b in cells" :key="b.id" :value="b.id" :label="b.name || b.id" />
      </el-select>
      <span class="grow" />
      <button v-if="d?.layer" class="plc-btn" data-act="open-wiring" @click="openWiring"><el-icon><Connection /></el-icon>{{ $t('sensors.openWiring') }}</button>
    </div>
    <EmptyState v-if="!cells.length" kind="data" class="dock-empty" :title="$t('sensors.noBench')" />
    <div v-else-if="err && !d" class="pad muted">{{ err }}</div>
    <div v-else-if="d" class="body">
      <div v-for="s in d.stations" :key="s.comp" class="st" :data-station="s.comp">
        <div class="hd">
          <b class="mono">{{ s.comp }}</b><span class="lab">{{ s.label }}</span>
          <span class="grow" />
          <el-tooltip :content="$t('sensors.outputTip')"><span class="lamp out" :class="{ on: s.live.led }" data-lamp="out"><i />{{ $t('sensors.output') }}</span></el-tooltip>
          <el-tooltip v-if="s.kind === 'diffuse'" :content="$t('sensors.stableTip')"><span class="lamp stab" :class="{ on: s.live.stable }" data-lamp="stable"><i />{{ $t('sensors.stable') }}</span></el-tooltip>
          <el-tooltip v-if="s.io" :content="$t('sensors.plcTip')"><span class="lamp plc" :class="{ on: s.live.input }" data-lamp="plc"><i /><span class="mono">{{ s.io }}</span><small>{{ addr(s.addr) }}</small></span></el-tooltip>
        </div>
        <div class="job">{{ s.job }}</div>
        <div class="grid">
          <label>{{ $t('sensors.model') }}</label>
          <div>
            <el-select v-if="can(s, 'model')" :model-value="s.set.model" size="small" class="msel" :disabled="busy" data-field="model" @change="(v: any) => set(s, { model: v })">
              <el-option v-for="m in s.models" :key="m.id" :value="m.id" :label="m.id + '  ' + m.label" />
            </el-select>
            <span v-else class="fixed"><b class="mono">{{ s.set.model }}</b> <small class="muted">{{ modelOf(s)?.label }}</small></span>
          </div>
          <template v-if="s.kind === 'diffuse'">
            <label>{{ $t('sensors.range') }}</label>
            <div>
              <el-input-number v-if="can(s, 'range')" :model-value="mm(s.set.range)" :min="0" :max="mm(modelOf(s)?.range_max || 1)" :step="10" size="small" controls-position="right" style="width: 130px" :disabled="busy" data-field="range" @change="(v: any) => set(s, { range: (Number(v) || 0) / 1000 })" />
              <b v-else class="mono fixed">{{ mm(s.set.range) }}</b><i class="u">mm</i>
              <span class="muted small">{{ $t('sensors.gain', [f2(s.live.gain)]) }}</span>
            </div>
          </template>
          <template v-if="s.kind === 'prox'">
            <label>{{ $t('sensors.gap') }}</label>
            <div>
              <el-input-number v-if="can(s, 'gap')" :model-value="mm(s.set.gap, 1)" :min="0" :max="mm(s.gap_max || 0.02)" :step="0.1" :precision="1" size="small" controls-position="right" style="width: 130px" :disabled="busy" data-field="gap" @change="(v: any) => set(s, { gap: (Number(v) || 0) / 1000 })" />
              <b v-else class="mono fixed">{{ mm(s.set.gap, 1) }}</b><i class="u">mm</i>
              <span class="muted small">{{ s.live.dist !== undefined ? $t('sensors.dist', [mm(s.live.dist, 1)]) : $t('sensors.noPart') }}</span>
            </div>
            <label>{{ $t('sensors.contact') }}</label>
            <div>
              <el-radio-group v-if="can(s, 'nc')" :model-value="!!s.set.nc" size="small" :disabled="busy" data-field="nc" @change="(v: any) => set(s, { nc: !!v })">
                <el-radio-button :value="false">{{ $t('sensors.no') }}</el-radio-button>
                <el-radio-button :value="true">{{ $t('sensors.nc') }}</el-radio-button>
              </el-radio-group>
              <b v-else class="fixed">{{ s.set.nc ? $t('sensors.nc') : $t('sensors.no') }}</b>
            </div>
          </template>
          <template v-else>
            <label>{{ $t('sensors.mode') }}</label>
            <div>
              <el-radio-group v-if="can(s, 'mode')" :model-value="s.set.mode" size="small" :disabled="busy" data-field="mode" @change="(v: any) => set(s, { mode: v })">
                <el-radio-button value="L">{{ $t('sensors.lightOn') }}</el-radio-button>
                <el-radio-button value="D">{{ $t('sensors.darkOn') }}</el-radio-button>
              </el-radio-group>
              <b v-else class="fixed">{{ s.set.mode === 'D' ? $t('sensors.darkOn') : $t('sensors.lightOn') }}</b>
            </div>
          </template>
          <label>{{ $t('sensors.out') }}</label>
          <div>
            <el-radio-group v-if="can(s, 'out')" :model-value="s.set.out" size="small" :disabled="busy" data-field="out" @change="(v: any) => set(s, { out: v })">
              <el-radio-button value="pnp">{{ $t('sensors.pnp') }}</el-radio-button>
              <el-radio-button value="npn">{{ $t('sensors.npn') }}</el-radio-button>
            </el-radio-group>
            <b v-else class="fixed">{{ s.set.out === 'npn' ? $t('sensors.npn') : $t('sensors.pnp') }}</b>
          </div>
        </div>
        <div v-if="s.stats" class="stats muted">{{ $t('sensors.stats', [s.stats.pulses, s.stats.chatter, s.stats.hits]) }}</div>
      </div>
      <div class="tip muted">{{ $t('sensors.tip') }}</div>
    </div>
  </div>
</template>

<script setup lang="ts">
// Sensor bench (7.0 S9): per station the part number, sensing distance / mounting gap, light-on / dark-on, NO / NC, PNP / NPN, and
// the live lamps (sensor output, stability, the PLC input). Server side: vfactory/sensors/api.py.
import { $t } from '../../i18n';
import '../../plc/plc.css';
import { computed, onBeforeUnmount, ref, watch } from 'vue';
import { canEdit, get, P, post } from '../../api';
import { blocksById, ed } from '../../editor/store';
import { cs } from '../cell/state';
import { benchCells } from './open';
import EmptyState from '../../components/EmptyState.vue';

const props = defineProps<{ pid: string; wide?: boolean }>();
const ro = computed(() => !canEdit());
const cells = benchCells;
const bid = ref('');
const d = ref<any>(null);
const err = ref('');
const busy = ref(false);
const f2 = (v: any) => (typeof v === 'number' ? v.toFixed(2) : '—');
const mm = (v: any, dec = 0) => { const x = (Number(v) || 0) * 1000; return dec ? +x.toFixed(dec) : Math.round(x); };
const addr = (a: any) => String(a || '').replace(/^%/, '');
const can = (s: any, f: string) => !ro.value && (s.fields || []).includes(f);
const modelOf = (s: any) => (s.models || []).find((m: any) => m.id === s.set?.model);

/** Follow the cell selected in the Workbench / cell editor; else the first cell with a bench. */
function follow() {
  const has = (id: string) => cells.value.some((b: any) => b.id === id);
  const hit = [...(ed.sel || []), cs.bid].find((id: string) => id && has(id));
  if (hit && hit !== bid.value) bid.value = hit;
  if (bid.value && !has(bid.value)) bid.value = '';
  if (!bid.value && cells.value.length) bid.value = cells.value[0].id;
}
watch(() => [cells.value.map((b: any) => b.id).join(), (ed.sel || []).join(), cs.bid], follow, { immediate: true });
watch(bid, () => { d.value = null; load(); });

const base = () => P(props.pid) + `/cells/${encodeURIComponent(bid.value)}/sensors`;
async function load() {
  if (!bid.value) return;
  try { d.value = await get(base(), true); err.value = ''; } catch (e: any) { err.value = e?.message || String(e); }
}
let timer: any = null;
async function tick() {
  if (!document.hidden && !busy.value) await load();
  timer = setTimeout(tick, 400);
}
timer = setTimeout(tick, 400);
onBeforeUnmount(() => clearTimeout(timer));

/** Keep the editor's copy of the cell in step with the server (the 3D view draws from it, and a later draft save must not undo the change). */
function patchModel(r: any) {
  const cell = blocksById.value[bid.value]?.params?.cell;
  for (const s of r?.stations || []) {
    const c = (cell?.components || []).find((x: any) => String(x.id) === String(s.comp));
    if (c && s.def) Object.assign(c, s.def);
  }
}
async function set(s: any, change: any) {
  busy.value = true;
  try { const r = await post(base(), { comp: s.comp, ...change }); d.value = r; patchModel(r); } catch { /* already notified */ } finally { busy.value = false; }
}
function openWiring() { window.dispatchEvent(new CustomEvent('vf:open-panel', { detail: { id: 'circuit-float' } })); }
</script>

<style scoped>
.sbn { display: flex; flex-direction: column; height: 100%; min-height: 0; background: var(--ld-bg); }
.bar { display: flex; align-items: center; gap: 6px; padding: 6px 8px; border-bottom: 1px solid var(--ld-ln); background: var(--ld-card); flex-wrap: wrap; }
.body { flex: 1; min-height: 0; overflow: auto; display: flex; flex-direction: column; gap: 8px; padding: 10px; }
.wide .body { display: grid; grid-template-columns: repeat(auto-fill, minmax(420px, 1fr)); align-content: start; }
.st { border: 1px solid var(--ld-ln); border-radius: 8px; background: var(--ld-card); padding: 8px 10px; display: flex; flex-direction: column; gap: 6px; }
.hd { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
.hd b { font-size: 14px; }
.lab { font-weight: 600; }
.job { font-size: 12px; line-height: 1.5; color: var(--ld-tx); }
.grid { display: grid; grid-template-columns: auto 1fr; gap: 5px 10px; align-items: center; font-size: 12px; }
.grid label { color: var(--ld-mu); white-space: nowrap; }
.grid > div { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
.msel { width: 100%; max-width: 380px; }
.fixed { font-size: 12.5px; font-weight: 600; }
.fixed small { font-weight: 400; }
.u { font-style: normal; color: var(--ld-mu); font-size: 11px; }
.lamp { display: inline-flex; align-items: center; gap: 4px; padding: 2px 6px; border: 1px solid var(--ld-ln); border-radius: 5px; background: var(--ld-bg); font-size: 11.5px; }
.lamp i { width: 9px; height: 9px; border-radius: 50%; background: #c3cdd9; }
.lamp.out.on i { background: #f59e0b; box-shadow: 0 0 6px #f59e0b; }
.lamp.stab.on i { background: #22c55e; box-shadow: 0 0 5px #22c55e; }
.lamp.plc.on i { background: #22c55e; box-shadow: 0 0 5px #22c55e; }
.lamp small { color: var(--ld-mu); font-size: 10.5px; }
.stats { font-size: 11px; }
.tip { font-size: 11px; line-height: 1.6; }
.pad { padding: 16px; } .grow { flex: 1; } .small { font-size: 11px; }
</style>
