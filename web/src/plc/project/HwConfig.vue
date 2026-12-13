<template>
  <!-- Device configuration: CPU, signal board, signal modules in slots 2–9, system / clock memory bytes; address overview from the kernel. -->
  <div class="hw" data-k="hw-config">
    <div v-if="!dev" class="hw-none">
      <p>{{ $t('plcProject.noDeviceYet') }}</p>
      <button v-if="!ro" class="plc-btn pri" data-act="hw-create" @click="create">{{ $t('plcProject.configureDevice') }}</button>
    </div>
    <template v-else>
      <!-- Rack: CPU (slot 1, with optional signal board) then modules -->
      <div class="rack" data-k="hw-rack">
        <div class="mod cpu" :class="{ sel: selSlot === 1 }" @click="selSlot = 1">
          <div class="mh">{{ $t('plcProject.slot0', [1]) }}</div>
          <b>{{ cpuOf(dev.cpu)?.name || dev.cpu }}</b>
          <div class="muted small mono">{{ cpuOf(dev.cpu)?.mlfb }}</div>
          <div v-if="dev.board" class="sb">{{ boardOf(dev.board)?.name || dev.board }}</div>
        </div>
        <div v-for="n in slotNums" :key="n" class="mod" :class="{ empty: !modAt(n), sel: selSlot === n }" :data-slot="n" @click="selSlot = n">
          <div class="mh">{{ $t('plcProject.slot0', [n]) }}</div>
          <template v-if="modAt(n)"><b>{{ moduleOf(modAt(n).type)?.name || modAt(n).type }}</b><div class="muted small mono">{{ moduleOf(modAt(n).type)?.mlfb }}</div></template>
          <span v-else class="muted small">{{ $t('plcProject.emptySlot') }}</span>
        </div>
      </div>

      <div class="hw-body">
        <div class="props">
          <template v-if="selSlot === 1">
            <h4>{{ $t('plcProject.cpu') }}</h4>
            <label>{{ $t('plcProject.cpuType') }}
              <el-select :model-value="dev.cpu" size="small" :disabled="ro" data-k="hw-cpu" @update:model-value="(v: string) => setDev('cpu', v)">
                <el-option v-for="c in cat.cpus" :key="c.id" :value="c.id" :label="`${c.name}  ${c.mlfb || ''}`" />
              </el-select></label>
            <label>{{ $t('plcProject.signalBoard') }}
              <el-select :model-value="dev.board || ''" size="small" :disabled="ro" @update:model-value="(v: string) => setDev('board', v || null)">
                <el-option value="" :label="$t('plcProject.none')" />
                <el-option v-for="b in cat.boards" :key="b.id" :value="b.id" :label="b.name" />
              </el-select></label>
            <label>{{ $t('plcProject.ipAddress') }}<el-input :model-value="dev.ip" size="small" :disabled="ro" @change="(v: string) => setDev('ip', v)" /></label>
            <h4>{{ $t('plcProject.systemAndClockMemory') }}</h4>
            <div class="row"><el-checkbox :model-value="!!dev.sysmem?.enable" :disabled="ro" data-k="hw-sysmem" @update:model-value="(v: any) => setMem('sysmem', 'enable', !!v)">{{ $t('plcProject.enableSystemMemory') }}</el-checkbox>
              MB <el-input-number :model-value="dev.sysmem?.byte ?? 1" size="small" :min="0" :max="1023" :disabled="ro || !dev.sysmem?.enable" controls-position="right" @change="(v: any) => setMem('sysmem', 'byte', Number(v))" /></div>
            <div v-if="dev.sysmem?.enable" class="hint">{{ $t('plcProject.sysmemBits', [dev.sysmem.byte]) }}</div>
            <div class="row"><el-checkbox :model-value="!!dev.clockmem?.enable" :disabled="ro" data-k="hw-clockmem" @update:model-value="(v: any) => setMem('clockmem', 'enable', !!v)">{{ $t('plcProject.enableClockMemory') }}</el-checkbox>
              MB <el-input-number :model-value="dev.clockmem?.byte ?? 0" size="small" :min="0" :max="1023" :disabled="ro || !dev.clockmem?.enable" controls-position="right" @change="(v: any) => setMem('clockmem', 'byte', Number(v))" /></div>
            <div v-if="dev.clockmem?.enable" class="hint">{{ $t('plcProject.clockBits', [dev.clockmem.byte]) }}</div>
            <h4>{{ $t('plcProject.retentiveAndErrors') }}</h4>
            <label>{{ $t('plcProject.retainMb') }}<el-input-number :model-value="dev.retain_mb || 0" size="small" :min="0" :max="1024" :disabled="ro" controls-position="right" @change="(v: any) => setDev('retain_mb', Number(v))" /></label>
            <label v-if="dialect === 'siemens'">{{ $t('plcProject.onRuntimeError') }}
              <el-radio-group :model-value="dev.on_error || 'diag'" size="small" :disabled="ro" @update:model-value="(v: any) => setDev('on_error', v)">
                <el-radio-button value="diag">{{ $t('plcProject.keepRunningDiag') }}</el-radio-button>
                <el-radio-button value="stop">{{ $t('plcProject.goToStop') }}</el-radio-button>
              </el-radio-group></label>
            <button v-if="!ro" class="plc-btn" style="margin-top: 10px" @click="removeDev">{{ $t('plcProject.removeConfiguration') }}</button>
          </template>
          <template v-else>
            <h4>{{ $t('plcProject.slot0', [selSlot]) }}</h4>
            <label>{{ $t('plcProject.module') }}
              <el-select :model-value="modAt(selSlot)?.type || ''" size="small" :disabled="ro" :data-k="'hw-slot-' + selSlot" @update:model-value="(v: string) => setModule(selSlot, v)">
                <el-option value="" :label="$t('plcProject.emptySlot')" />
                <el-option v-for="m in cat.modules" :key="m.id" :value="m.id" :label="`${m.name}  ${m.mlfb || ''}`" />
              </el-select></label>
            <p class="hint">{{ $t('plcProject.slotHint') }}</p>
          </template>
        </div>
        <div class="addrs">
          <h4>{{ $t('plcProject.ioAddresses') }}</h4>
          <table class="pj-t">
            <thead><tr><th>{{ $t('plcProject.slot') }}</th><th>{{ $t('plcProject.module') }}</th><th>{{ $t('common.type') }}</th><th>{{ $t('plcProject.startAddress') }}</th><th>{{ $t('plcProject.endAddress') }}</th><th>{{ $t('plcProject.channels') }}</th></tr></thead>
            <tbody>
              <tr v-for="(r, i) in lay.rows" :key="i" :data-k="'hw-row-' + r.slot + '-' + r.kind"><td>{{ r.slot }}</td><td>{{ r.name }}</td><td>{{ r.kind }}</td><td class="mono">{{ r.start }}</td><td class="mono">{{ r.end }}</td><td>{{ r.count }}</td></tr>
              <tr v-if="!lay.rows.length"><td colspan="6" class="muted">{{ $t('plcProject.none') }}</td></tr>
            </tbody>
          </table>
          <div v-for="(c, i) in [...(lay.errors || []), ...(lay.checks || [])]" :key="i" class="chk" :class="c.level || 'error'" data-k="hw-check">{{ c.level === 'warning' ? '⚠' : '✖' }} {{ c.msg }}</div>
        </div>
      </div>
    </template>
  </div>
</template>

<script setup lang="ts">
import { $t } from '../../i18n';
import { computed, onMounted, reactive, ref, watch } from 'vue';
import { plcApi } from '../plcApi';
import type { Proj } from '../project';

const props = defineProps<{ proj: Proj; ro?: boolean }>();
const P = props.proj;
const cat = reactive<any>({ cpus: [], boards: [], modules: [], slots: { first: 2, last: 9 } });
const lay = reactive<any>({ rows: [], errors: [], checks: [] });
const selSlot = ref(1);
const dev = computed(() => P.s.project?.device || null);
const dialect = computed(() => P.s.project?.dialect || 'iec');
const slotNums = computed(() => { const a: number[] = []; for (let n = cat.slots.first || 2; n <= (cat.slots.last || 9); n++) a.push(n); return a; });
const cpuOf = (id: string) => cat.cpus.find((c: any) => c.id === id);
const boardOf = (id: string) => cat.boards.find((c: any) => c.id === id);
const moduleOf = (id: string) => cat.modules.find((c: any) => c.id === id);
const modAt = (n: number) => (dev.value?.modules || []).find((m: any) => Number(m.slot) === n);

function create() {
  P.change((p) => { p.device = { cpu: 'c14', ip: '192.168.0.1', board: null, modules: [], sysmem: { enable: true, byte: 1 }, clockmem: { enable: true, byte: 0 }, retain_mb: 0, on_error: 'diag' }; });
}
function removeDev() { P.change((p) => { p.device = null; }); }
function setDev(k: string, v: any) { P.change((p) => { p.device[k] = v; }); }
function setMem(k: string, f: string, v: any) { P.change((p) => { p.device[k] = { enable: false, byte: k === 'sysmem' ? 1 : 0, ...(p.device[k] || {}), [f]: v }; }); }
function setModule(n: number, type: string) {
  P.change((p) => {
    p.device.modules = (p.device.modules || []).filter((m: any) => Number(m.slot) !== n);
    if (type) { p.device.modules.push({ slot: n, type }); p.device.modules.sort((a: any, b: any) => a.slot - b.slot); }
  });
}
let seq = 0;
async function relayout() {
  const my = ++seq;
  if (!dev.value) { Object.assign(lay, { rows: [], errors: [], checks: [] }); return; }
  try {
    const r = await plcApi.hwLayout(dev.value);
    if (my === seq) Object.assign(lay, { rows: r.rows || [], errors: r.errors || [], checks: r.checks || [] });
  } catch (e: any) { if (my === seq) Object.assign(lay, { rows: [], errors: [{ level: 'error', msg: e?.message || String(e) }], checks: [] }); }
}
onMounted(async () => { try { Object.assign(cat, await plcApi.hw()); } catch { /* catalogue stays empty */ } relayout(); });
watch(() => JSON.stringify(dev.value), relayout);
</script>

<style scoped>
.hw { padding: 10px 12px; height: 100%; overflow: auto; box-sizing: border-box; }
.hw-none { padding: 30px; text-align: center; color: var(--ld-mu); }
.rack { display: flex; gap: 3px; padding: 10px; background: #dfe5ec; border: 1px solid var(--ld-ln2); border-radius: 6px; overflow-x: auto; }
.mod { flex: none; width: 92px; min-height: 96px; background: #f4f6f8; border: 1px solid #b7c2cf; border-radius: 3px; padding: 4px 6px; cursor: pointer; font-size: 11.5px;
  display: flex; flex-direction: column; gap: 3px; box-shadow: inset 0 -3px 0 #c5ced9; }
.mod.cpu { width: 150px; background: #e9eef4; }
.mod.empty { background: transparent; border-style: dashed; box-shadow: none; }
.mod.sel { outline: 2px solid var(--ld-sel); outline-offset: 1px; }
.mod b { font-size: 12px; line-height: 1.25; }
.mh { font-size: 10.5px; color: var(--ld-mu); }
.sb { margin-top: auto; font-size: 10.5px; background: #fff; border: 1px solid #b7c2cf; border-radius: 2px; padding: 1px 4px; }
.hw-body { display: flex; gap: 16px; margin-top: 12px; align-items: flex-start; flex-wrap: wrap; }
.props { width: 340px; flex: none; display: flex; flex-direction: column; gap: 6px; }
.props > label { display: flex; flex-direction: column; gap: 3px; font-size: 12px; color: var(--ld-mu); }
.props .row { display: flex; align-items: center; gap: 8px; font-size: 12px; white-space: nowrap; }
.props h4, .addrs h4 { margin: 8px 0 2px; font-size: 12.5px; }
.hint { font-size: 11.5px; color: var(--ld-mu); line-height: 1.5; }
.addrs { flex: 1; min-width: 360px; }
.pj-t { width: 100%; border-collapse: collapse; font-size: 12px; background: var(--ld-card); }
.pj-t th { text-align: left; color: var(--ld-mu); font-weight: 600; padding: 4px 6px; border-bottom: 1px solid var(--ld-ln); background: var(--ld-bar); }
.pj-t td { padding: 3px 6px; border-bottom: 1px solid var(--ld-ln); }
.chk { font-size: 12px; padding: 3px 0; color: var(--ld-bad); }
.chk.warning { color: var(--ld-warn); }
.small { font-size: 11px; }
</style>
