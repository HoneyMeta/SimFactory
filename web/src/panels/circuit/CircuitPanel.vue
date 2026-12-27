<template>
  <div class="ckp" :class="{ wide }" data-k="circuit-panel">
    <EmptyState v-if="!circuitCells.length" kind="data" class="dock-empty" :title="noCkt[0]" :desc="noCkt.slice(1).join(' ')">
      <div v-if="staff && layerCell" class="row io-on">
        <el-select v-model="ioStyle" size="small" style="width: 150px"><el-option value="pnp" :label="$t('circuit.stylePnp')" /><el-option value="npn" :label="$t('circuit.styleNpn')" /></el-select>
        <el-tooltip :content="$t('circuit.ioLayerTip')"><el-button size="small" type="primary" :loading="layerBusy" data-k="circuit-io-on" @click="setLayer(true)">
          {{ $t('circuit.ioLayerFor', [layerCell.name || layerCell.id]) }}</el-button></el-tooltip>
      </div>
    </EmptyState>
    <template v-else>
      <div class="ck-bar">
        <el-select v-if="circuitCells.length > 1" :model-value="ck.bid" size="small" style="width: 140px" @update:model-value="onCell">
          <el-option v-for="b in circuitCells" :key="b.id" :value="b.id" :label="`${b.id} ${b.name || ''}`" /></el-select>
        <el-select v-if="circuitComps.length > 1" :model-value="ck.comp" size="small" style="width: 120px" @update:model-value="onComp">
          <el-option v-for="c in circuitComps" :key="c.id" :value="c.id" :label="`${c.id} ${c.label || ''}`" /></el-select>
        <b v-if="nl" class="ttl" :title="nl.desc || ''">{{ nl.name }}</b>
        <div v-if="nl" class="sheets">
          <button v-for="s in nl.sheets || []" :key="s.id" :class="{ on: sheetId === s.id }" :data-sheet="s.id" @click="sheetId = s.id">{{ s.name }}</button>
        </div>
        <span class="grow" />
        <el-button-group size="small">
          <el-button :type="zoom === 0 ? 'primary' : ''" plain @click="zoom = 0">{{ $t('circuit.fit') }}</el-button>
          <el-button @click="zoomBy(1 / 1.25)">-</el-button>
          <el-button @click="zoomBy(1.25)">+</el-button>
        </el-button-group>
        <el-tooltip :content="st && !st.energised ? $t('circuit.energisedOffByTeacher') : $t('circuit.energisedTip')">
          <el-checkbox v-model="showLive" size="small" :disabled="st && !st.energised" data-k="circuit-energised">{{ $t('circuit.energised') }}</el-checkbox></el-tooltip>
        <el-tooltip :content="$t('circuit.newCodesTip')"><el-checkbox v-model="std" size="small">{{ $t('circuit.newCodes') }}</el-checkbox></el-tooltip>
        <template v-if="staff && layerCell">
          <el-button v-if="layerOn" size="small" :loading="layerBusy" data-k="circuit-io-off" @click="setLayer(false)">{{ $t('circuit.ioLayerOff') }}</el-button>
          <template v-else>
            <el-select v-model="ioStyle" size="small" style="width: 120px"><el-option value="pnp" :label="$t('circuit.stylePnp')" /><el-option value="npn" :label="$t('circuit.styleNpn')" /></el-select>
            <el-tooltip :content="$t('circuit.ioLayerTip')"><el-button size="small" :loading="layerBusy" data-k="circuit-io-on" @click="setLayer(true)">
              {{ layerCell.id === ck.bid ? $t('circuit.ioLayerOn') : $t('circuit.ioLayerFor', [layerCell.name || layerCell.id]) }}</el-button></el-tooltip>
          </template>
        </template>
      </div>
      <div v-if="nl" class="ck-bar">
        <div class="modes">
          <button v-for="m in modes" :key="m" :class="{ on: mode === m }" :data-mode="m" @click="setMode(m)">{{ modeName(m) }}</button>
        </div>
        <!-- in a work order, switching and lockout are done in the work order's safety card (same effect, all sources, the procedure's steps): not twice -->
        <template v-if="!inWo">
          <el-button size="small" :type="st?.power?.on ? 'danger' : 'success'" :disabled="!can" data-k="circuit-power" @click="togglePower">
            {{ st?.power?.on ? $t('circuit.powerOff') : $t('circuit.powerOn') }}</el-button>
          <el-button size="small" :type="st?.power?.locked ? 'warning' : ''" :disabled="!can" data-k="circuit-lockout" @click="toggleLock">
            {{ st?.power?.locked ? $t('circuit.unlock') : $t('circuit.lockout') }}</el-button>
        </template>
        <el-button size="small" :disabled="!can" @click="toggleCabinet">{{ st?.cabinet ? $t('circuit.closeCabinet') : $t('circuit.openCabinet') }}</el-button>
        <el-tooltip v-if="!inWo" :content="$t('circuit.resetTip')"><el-button size="small" :disabled="!can" @click="doReset(false)">{{ $t('circuit.reset') }}</el-button></el-tooltip>
        <span class="grow" />
        <span class="pw" :class="{ on: st?.power?.on, lk: st?.power?.locked }">
          <i />{{ st?.power?.locked ? $t('circuit.lockedTag', [st.power.tag || '']) : st?.power?.on ? $t('circuit.powered') : $t('circuit.dead') }}</span>
        <span class="mono muted small">{{ fmtT(st?.t) }}</span>
      </div>
      <div v-if="ck.data?.io_link && !ck.err" class="ck-hint">{{ $t('circuit.ioLayerHint') }}</div>
      <div v-if="inWo && !ck.err" class="ck-hint" data-k="circuit-wo-hint">{{ $t('circuit.woHint') }}</div>
      <div v-if="ck.err" class="ck-hint err">{{ ck.err }} <a class="lnk" @click="load(pid)">{{ $t('circuit.retry') }}</a></div>
      <div v-else-if="runMode !== 'running' && nl" class="ck-hint">{{ $t('circuit.notRunningHint') }}</div>
      <div v-if="mode === 'wire' && nl" class="ck-hint">{{ wfrom ? $t('circuit.wireHintSecond', [wfrom]) : $t('circuit.wireHintFirst') }}</div>
      <div v-if="nl" class="ck-main">
        <Schematic v-if="sheet" class="ck-sch" :nl="nl" :st="st" :sheet="sheet" :energised="showLive && !!st?.energised" :std="std" :sel="sel" :sel-wire="selWire"
          :pick="wfrom ? [wfrom] : []" :show-pins="mode !== 'op'" :probes="mode === 'meter' || meter.a ? { a: meter.a, b: meter.b } : { a: '', b: '' }" :zoom="zoom"
          :sheet-name="sheetName" @dev="onDev" @term="onTerm" @wire="onWire" @wire-menu="onWireMenu" @zoom="(z) => (zoom = z)" @blank="sel = ''; selWire = ''" />
        <div class="ck-side">
          <DevicePanel :pid="pid" :can="can" :std="std" />
          <div class="tabs">
            <button v-for="t in tabs" :key="t" :class="{ on: tab === t }" :data-tab="'circuit-' + t" @click="openTab(t)">{{ tabName(t) }}</button>
          </div>
          <div class="ck-tab">
            <!-- multimeter -->
            <Multimeter v-if="tab === 'meter'" :pid="pid" />
            <!-- component / wire information, repair -->
            <div v-else-if="tab === 'info'" class="info">
              <template v-if="selComp">
                <div class="ih"><b>{{ selComp.id }}</b><span v-if="selComp.std && selComp.std !== selComp.id" class="muted"> / {{ selComp.std }}</span>
                  <el-tag v-if="selComp.std_review" size="small" type="warning">{{ $t('circuit.stdReview') }}</el-tag>
                  <span class="grow" /><span class="muted small">{{ typeLabel(selComp.type) }}</span></div>
                <div class="muted">{{ selComp.label }}</div>
                <table class="kv"><tr v-for="(v, k) in selState" :key="k"><td class="muted">{{ k }}</td><td class="mono">{{ show(v) }}</td></tr></table>
                <div v-if="selOps.length" class="row">
                  <el-button v-for="o in selOps" :key="o" size="small" :disabled="!can" @click="op(selComp.id, o)">{{ opLabel(o) }}</el-button></div>
                <div v-if="selState.positions" class="row"><span class="muted">{{ opLabel('select') }}</span>
                  <el-button v-for="p in selState.positions" :key="p" size="small" :type="selState.pos === p ? 'primary' : ''" :disabled="!can" @click="selectPos(selComp.id, p)">
                    {{ (selComp.params?.pos_labels || {})[p] || p }}</el-button></div>
                <div class="sub">{{ $t('circuit.terminals') }}</div>
                <div class="chips"><span v-for="t in nl.terminals?.[selComp.id] || []" :key="t" class="chip mono" :class="{ pa: meter.a === selComp.id + ':' + t, 'pj-pb': meter.b === selComp.id + ':' + t }"
                  @click="onTerm(selComp.id + ':' + t)">{{ t }}</span></div>
                <div class="muted small">{{ $t('circuit.terminalChipHint') }}</div>
              </template>
              <template v-else-if="selW">
                <div class="ih"><b>{{ $t('circuit.wire') }} {{ selW.no || '' }}</b><span class="muted mono small">{{ selW.id }}</span>
                  <el-tag v-if="selW.user" size="small">{{ $t('circuit.userWire') }}</el-tag></div>
                <div class="mono">{{ selW.from }} &#8212; {{ selW.to }}</div>
                <el-button v-if="mode === 'wire'" size="small" type="danger" plain :disabled="!can" @click="removeWire(selW)">{{ $t('circuit.deleteWire') }}</el-button>
              </template>
              <div v-else class="muted">{{ $t('circuit.clickSomething') }}</div>
              <template v-if="repTargets.length && !inWo">
                <div class="sub">{{ $t('circuit.repair') }}</div>
                <div class="row">
                  <el-select v-model="rep.target" size="small" style="width: 130px" :placeholder="$t('circuit.repairTarget')">
                    <el-option v-for="t in repTargets" :key="t" :value="t" :label="t" /></el-select>
                  <el-select v-model="rep.action" size="small" style="width: 130px" :placeholder="$t('circuit.repairAction')">
                    <el-option v-for="a in repActions" :key="a" :value="a" :label="repairLabel(a)" /></el-select>
                  <el-button size="small" type="primary" :disabled="!can || !rep.target || !rep.action" data-k="circuit-repair" @click="doRepair">{{ $t('circuit.doRepair') }}</el-button>
                </div>
                <div v-if="st?.power?.on" class="warnline">{{ $t('circuit.repairLiveWarn') }}</div>
              </template>
            </div>
            <!-- wiring -->
            <div v-else-if="tab === 'wiring'" class="info">
              <div class="row"><span class="muted">{{ $t('circuit.newWireNo') }}</span><el-input v-model="wno" size="small" style="width: 90px" :placeholder="$t('circuit.optional')" />
                <el-button size="small" @click="setMode('wire')" :type="mode === 'wire' ? 'primary' : ''">{{ $t('circuit.modeWire') }}</el-button></div>
              <div class="row">
                <el-button size="small" type="primary" :loading="checking" :disabled="!can" data-k="circuit-check" @click="doCheck">{{ $t('circuit.checkWiring') }}</el-button>
                <el-button v-if="staff" size="small" :disabled="!can" @click="doReset(true)">{{ $t('circuit.resetWiring') }}</el-button>
              </div>
              <div v-if="ck.check" class="chk" :class="ck.check.ok ? 'good' : 'bad'">
                <b>{{ ck.check.msg }}</b>
                <div class="small">{{ $t('circuit.checkCounts', [ck.check.n_student, ck.check.n_ref]) }}</div>
                <div v-if="ck.check.missing?.length" class="small"><span class="muted">{{ $t('circuit.missing') }}</span>
                  <span v-for="(m, i) in ck.check.missing.slice(0, 12)" :key="'m' + i" class="mono pair">{{ m[0] }} &#8212; {{ m[1] }}</span></div>
                <div v-if="ck.check.extra?.length" class="small"><span class="muted">{{ $t('circuit.extra') }}</span>
                  <span v-for="(m, i) in ck.check.extra.slice(0, 12)" :key="'e' + i" class="mono pair">{{ m[0] }} &#8212; {{ m[1] }}</span></div>
                <div v-for="t in ck.check.tests || []" :key="t.name" class="small">{{ t.ok ? '✔' : '✖' }} {{ t.name }}
                  <span v-for="(fl, i) in (t.failed || []).slice(0, 3)" :key="i" class="muted mono"> {{ fl.path }}={{ show(fl.got) }} ({{ $t('circuit.want') }} {{ show(fl.want) }})</span></div>
              </div>
              <div class="sub">{{ $t('circuit.userWires') }}</div>
              <div v-for="w in userWires" :key="w.id" class="wl mono" :class="{ on: selWire === w.id }" @click="onWire(w.id)">
                {{ w.no || '' }} {{ w.from }} &#8212; {{ w.to }}<span class="grow" /><a class="lnk" @click.stop="removeWire(w)">{{ $t('circuit.delete') }}</a></div>
              <div v-if="!userWires.length" class="muted small">{{ $t('circuit.noUserWires') }}</div>
            </div>
            <!-- staff: fault points, active faults -->
            <div v-else-if="tab === 'faults'" class="info">
              <div class="row"><el-switch :model-value="!!st?.energised" size="small" @change="setEnergised" /><span>{{ $t('circuit.allowEnergised') }}</span>
                <span class="grow" /><el-button size="small" @click="refreshFaults">{{ $t('circuit.refresh') }}</el-button></div>
              <div class="sub">{{ $t('circuit.faultPoints') }}</div>
              <div v-for="fp in ck.faults?.points || []" :key="fp.no" class="fp">
                <b class="no">{{ fp.no }}</b>
                <div class="grow"><div>{{ fp.symptom }}</div><div class="muted small">{{ faultLabel(fp.kind) }} @ <span class="mono">{{ fp.target }}</span>
                  <el-tag v-if="fp.review" size="small" type="warning">{{ $t('circuit.review') }}</el-tag></div></div>
                <el-button size="small" :disabled="isActive(fp)" @click="inject({ point: fp.no })">{{ $t('circuit.inject') }}</el-button>
              </div>
              <div v-if="!(ck.faults?.points || []).length" class="muted small">{{ $t('circuit.noFaultPoints') }}</div>
              <div class="sub">{{ $t('circuit.customFault') }}</div>
              <div class="row">
                <el-select v-model="cf.kind" size="small" style="width: 150px"><el-option v-for="k in ck.faults?.kinds || []" :key="k.kind" :value="k.kind" :label="k.label" /></el-select>
                <el-input v-model="cf.target" size="small" style="width: 100px" :placeholder="$t('circuit.target')" />
                <el-input v-if="cf.kind === 'short'" v-model="cf.b" size="small" style="width: 90px" placeholder="b" />
                <el-button size="small" :disabled="!cf.kind || !cf.target" @click="inject({ kind: cf.kind, target: cf.target, b: cf.b || undefined })">{{ $t('circuit.inject') }}</el-button>
              </div>
              <div class="sub">{{ $t('circuit.activeFaults') }}<span class="grow" /><a v-if="(ck.faults?.active || []).length" class="lnk" @click="clearF('')">{{ $t('circuit.clearAll') }}</a></div>
              <div v-for="f in ck.faults?.active || []" :key="f.id" class="fp">
                <div class="grow"><div>{{ faultLabel(f.kind) }} @ <span class="mono">{{ f.target }}{{ f.b ? ' | ' + f.b : '' }}</span></div><div class="muted small">{{ f.symptom }}</div></div>
                <a class="lnk" @click="clearF(f.id)">{{ $t('circuit.clear') }}</a></div>
              <div v-if="!(ck.faults?.active || []).length" class="muted small">{{ $t('circuit.noActiveFaults') }}</div>
            </div>
            <!-- event log -->
            <div v-else class="log">
              <div v-for="e in [...ck.events].reverse()" :key="e.seq" class="ev" :class="{ sf: e.kind === 'safety', ft: e.kind === 'trip' || e.kind === 'fuse_blown' }">
                <span class="mono muted">{{ fmtT(e.t) }}</span> {{ evText(e) }}<span v-if="e.actor" class="muted"> · {{ e.actor }}</span></div>
              <div v-if="!ck.events.length" class="muted small">{{ $t('circuit.noEvents') }}</div>
            </div>
          </div>
        </div>
      </div>
      <div v-else-if="ck.loading" class="pad muted">{{ $t('circuit.loading') }}</div>
    </template>
  </div>
</template>

<script setup lang="ts">
// Relay and contactor circuit panel: schematic sheets (GB/T 4728-style symbols, wire and terminal numbers, zones, coil contact index),
// energised highlight, operating panel and machine strip, virtual multimeter, power / lockout-tagout, wiring mode with a check
// against the reference netlist, repair actions, and (staff) fault points. Server side: vfactory/circuit/api.py.
import { $t } from '../../i18n';
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue';
import { ElMessage, ElMessageBox } from 'element-plus';
import { canEdit, get, P, session } from '../../api';
import { blocksById, ed, mode as runModeRef } from '../../editor/store';
import { cellBlocks, cs } from '../cell/state';
import EmptyState from '../../components/EmptyState.vue';
import Schematic from './Schematic.vue';
import Multimeter from './Multimeter.vue';
import DevicePanel from './DevicePanel.vue';
import {
  addFault, addWire, cabinet, checkWiring, circuitCells, circuitComps, ck, clearFault, delWire, evText, faultLabel, follow, ioLayer, isStaff, load, loadFaults,
  lockout, meter, meterTerm, opLabel, operate, pick, poll, power, repair, repairLabel, resetCircuit, setFlags,
} from './state';

const props = defineProps<{ pid: string; wide?: boolean }>();
/** "No circuit here. Add one …": the first sentence is the title, the rest the explanation */
const noCkt = computed(() => $t('circuit.noCircuit').split(/(?<=[\u3002.])\s*/).filter(Boolean));
const MODES = ['op', 'meter', 'wire'];
const mode = ref('op');
const tab = ref('meter');
const sheetId = ref('');
const zoom = ref(0);
const showLive = ref(true);
const std = ref(false);
const sel = ref('');
const selWire = ref('');
const wfrom = ref('');
const wno = ref('');
const checking = ref(false);
const rep = reactive({ target: '', action: '' });
const cf = reactive({ kind: 'open_wire', target: '', b: '' });

const nl = computed<any>(() => ck.data?.netlist || null);
const st = computed<any>(() => ck.st);
const staff = computed(() => isStaff() || !!ck.data?.staff);
const can = computed(() => canEdit() || ['student', 'teacher'].includes(session.user?.role));
const runMode = computed(() => runModeRef.value);
const sheet = computed(() => (nl.value?.sheets || []).find((s: any) => s.id === sheetId.value) || (nl.value?.sheets || [])[0] || null);
const sheetName = (id: string) => (nl.value?.sheets || []).find((s: any) => s.id === id)?.name || id;
/** A circuit work order runs on this sandbox (students): repairs go through the work order, no rewiring or reset here. */
const inWo = computed(() => !!ck.data?.wo && !staff.value);
const modes = computed(() => (inWo.value ? MODES.filter((m) => m !== 'wire') : MODES));
const tabs = computed(() => ['meter', 'info', ...(inWo.value ? [] : ['wiring']), ...(staff.value ? ['faults'] : []), 'log']);
const tabName = (t: string) => ({ meter: $t('circuit.tabMeter'), info: $t('circuit.tabInfo'), wiring: $t('circuit.tabWiring'), faults: $t('circuit.tabFaults'), log: $t('circuit.tabLog') } as any)[t];
const modeName = (m: string) => ({ op: $t('circuit.modeOperate'), meter: $t('circuit.modeMeter'), wire: $t('circuit.modeWire') } as any)[m];
const fmtT = (t: any) => (typeof t === 'number' ? `${Math.floor(t / 60)}:${(t % 60).toFixed(1).padStart(4, '0')}` : '');
const typeLabel = (t: string) => ck.data?.labels?.types?.[t] || t;
const show = (v: any) => (typeof v === 'boolean' ? (v ? $t('circuit.on') : $t('circuit.off')) : Array.isArray(v) ? v.join(', ') : v === null || v === undefined ? '—' : String(v));

const selComp = computed<any>(() => (sel.value ? (nl.value?.components || []).find((c: any) => c.id === sel.value) : null));
const selW = computed<any>(() => (selWire.value && !selComp.value ? (nl.value?.wires || []).find((w: any) => w.id === selWire.value) : null));
const selState = computed(() => (selComp.value ? st.value?.devs?.[selComp.value.id] || {} : {}));
const COILS = ['contactor', 'relay', 'timer', 'current_relay'];
const selOps = computed(() => {
  const c = selComp.value;
  if (!c) return [];
  const ops = [...(c.ops || [])];
  if (COILS.includes(c.type)) ops.push(selState.value.push ? 'release_push' : 'push');
  return ops.filter((o: string) => o !== 'select' && (!['press', 'release'].includes(o) || c.type !== 'button'));
});
const userWires = computed(() => (nl.value?.wires || []).filter((w: any) => w.user));
const repTargets = computed(() => {
  if (selComp.value) {
    const id = selComp.value.id;
    const parts = (nl.value?.parts?.[id] || []).filter((p: any) => /^\w+-\w+$/.test(p.name)).map((p: any) => `${id}:${p.name}`);
    const main = (nl.value?.parts?.[id] || []).some((p: any) => p.name === 'main' && p.sym === 'km') ? [`${id}:main`] : [];
    const terms = (nl.value?.terminals?.[id] || []).map((t: string) => `${id}:${t}`);
    return [id, ...main, ...parts, ...terms];
  }
  if (selW.value) return [selW.value.id];
  return [];
});
const repActions = computed(() => ['reconnect', 'replace', 'tighten', 'clean', 'repair', 'reset', 'adjust', 'insulate']);
watch(repTargets, (t) => { rep.target = t[0] || ''; });

// ---------------- loading, polling ----------------
let timer: any = null;
function onCell(v: string) { pick(v, ''); load(props.pid); }
function onComp(v: string) { pick(ck.bid, v); load(props.pid); }
onMounted(async () => {
  follow();
  if (ck.bid && !ck.data) await load(props.pid);
  timer = setInterval(() => { if (!document.hidden) poll(props.pid); }, 400);
});
onBeforeUnmount(() => clearInterval(timer));
watch(() => [circuitCells.value.map((b: any) => b.id).join(','), (ed.sel || []).join(',')], () => {
  const before = ck.bid;
  follow();
  if (ck.bid && (ck.bid !== before || !ck.data)) load(props.pid);
});
watch(nl, (n) => {
  if (!n || (n.sheets || []).some((s: any) => s.id === sheetId.value)) return;
  const t = ck.data?.task;                                    // wiring lesson: open the sheet to be wired, ready to wire
  sheetId.value = (n.sheets || []).find((s: any) => s.id === t?.sheet)?.id || n.sheets?.[0]?.id || '';
  if (t) setMode('wire');
});
async function reloadNet() {
  try { const r = await get(P(props.pid) + `/cells/${encodeURIComponent(ck.bid)}/circuit` + (ck.comp ? `?comp=${encodeURIComponent(ck.comp)}` : ''), true); ck.data = r; ck.st = r.state; } catch { /* */ }
}

// ---------------- schematic interaction ----------------
function setMode(m: string) {
  mode.value = m; wfrom.value = '';
  if (m === 'meter') tab.value = 'meter';
  if (m === 'wire') tab.value = 'wiring';
}
function openTab(t: string) { tab.value = t; if (t === 'faults') refreshFaults(); }
function onDev(id: string) { sel.value = id; selWire.value = ''; ck.picked = id; if (mode.value === 'op') tab.value = 'info'; }
function onWire(id: string) { selWire.value = id; sel.value = ''; ck.picked = id; if (mode.value !== 'meter') tab.value = 'info'; }
async function onTerm(r: string) {
  ck.picked = r;
  if (mode.value === 'meter') return meterTerm(props.pid, r);
  if (mode.value !== 'wire') { setMode('meter'); return meterTerm(props.pid, r); }
  if (!wfrom.value) { wfrom.value = r; return; }
  if (wfrom.value === r) { wfrom.value = ''; return; }
  try {
    const res = await addWire(props.pid, wfrom.value, r, wno.value.trim());
    ElMessage.success($t('circuit.wireAdded', [res.wire?.from, res.wire?.to]));
    await reloadNet();
  } catch { /* message shown by the API helper */ }
  wfrom.value = '';
}
async function onWireMenu(id: string) {
  if (mode.value !== 'wire') return;
  const w = (nl.value?.wires || []).find((x: any) => x.id === id);
  if (w) await removeWire(w);
}
async function removeWire(w: any) {
  if (!w.user) {
    try { await ElMessageBox.confirm($t('circuit.deleteRefWireConfirm', [w.no || w.id, w.from, w.to]), $t('circuit.deleteWire'), { type: 'warning' }); } catch { return; }
  }
  try { await delWire(props.pid, w.id); selWire.value = ''; await reloadNet(); } catch { /* */ }
}
function zoomBy(k: number) {
  const el = document.querySelector('.ckp .ck-sch') as HTMLElement | null;
  const z0 = zoom.value || (el && sheet.value ? el.clientWidth / ((sheet.value.size[0] + 6) * 16) : 1);
  zoom.value = Math.max(0.4, Math.min(4, z0 * k));
}

// ---------------- actions ----------------
async function op(dev: string, action: string) { try { await operate(props.pid, dev, action); } catch { /* */ } }
async function selectPos(dev: string, p: string) { try { await operate(props.pid, dev, 'select', p); } catch { /* */ } }
async function togglePower() { try { await power(props.pid, !st.value?.power?.on); } catch { /* */ } }
async function toggleLock() {
  if (st.value?.power?.locked) { try { await lockout(props.pid, false, ''); } catch { /* */ } return; }
  let tag = session.user?.name || session.user?.username || '';
  try {
    const r: any = await ElMessageBox.prompt($t('circuit.lockoutPrompt'), $t('circuit.lockout'), { inputValue: tag });
    tag = r.value || tag;
  } catch { return; }
  try { await lockout(props.pid, true, tag); ElMessage.success($t('circuit.lockedDone')); } catch { /* */ }
}
async function toggleCabinet() { try { await cabinet(props.pid, !st.value?.cabinet); await poll(props.pid); } catch { /* */ } }
async function doReset(wiring: boolean) {
  if (wiring) { try { await ElMessageBox.confirm($t('circuit.resetWiringConfirm'), $t('circuit.resetWiring'), { type: 'warning' }); } catch { return; } }
  try { await resetCircuit(props.pid, wiring); if (wiring) await reloadNet(); } catch { /* */ }
}
async function doRepair() {
  try {
    const r = await repair(props.pid, rep.target, rep.action);
    (r.fixed?.length ? ElMessage.success : ElMessage.info)(r.msg || (r.fixed?.length ? $t('circuit.evRepairFixed') : $t('circuit.evRepairNothing')));
  } catch { /* */ }
}
async function doCheck() {
  checking.value = true;
  try { ck.check = await checkWiring(props.pid); } catch { /* */ } finally { checking.value = false; }
}
async function refreshFaults() { await loadFaults(props.pid); }
const isActive = (fp: any) => (ck.faults?.active || []).some((f: any) => f.point === fp.no || (f.kind === fp.kind && f.target === fp.target));
async function inject(f: any) { try { const r = await addFault(props.pid, f); ck.faults = { ...(ck.faults || {}), active: r.active }; } catch { /* */ } }
async function clearF(id: string) { try { const r = await clearFault(props.pid, id); ck.faults = { ...(ck.faults || {}), active: r.active }; } catch { /* */ } }
async function setEnergised(v: any) { try { await setFlags(props.pid, { energised: !!v }); await poll(props.pid); } catch { /* */ } }

// ---------------- PLC I/O wiring diagram of a control cell (staff) ----------------
const ioStyle = ref('pnp');
const layerBusy = ref(false);
/** The cell the switch works on: the control cell selected in the Workbench, else the one shown, else the first one. */
const layerCell = computed<any>(() => (cs.bid && blocksById.value[cs.bid]?.type === 'cell' ? blocksById.value[cs.bid] : blocksById.value[ck.bid]) || cellBlocks.value[0] || null);
const layerOn = computed(() => (layerCell.value?.params?.cell?.components || []).some((c: any) => c.type === 'circuit' && c.params?.io_link));
async function setLayer(on: boolean) {
  const b = layerCell.value;
  if (!b) return;
  if (!on) {
    try { await ElMessageBox.confirm($t('circuit.ioLayerOffConfirm', [b.name || b.id]), $t('circuit.ioLayerOff'), { type: 'warning' }); } catch { return; }
  }
  layerBusy.value = true;
  try {
    const r = await ioLayer(props.pid, b.id, on, ioStyle.value);
    const blk = blocksById.value[b.id];
    if (r?.cell && blk) blk.params = { ...(blk.params || {}), cell: r.cell };   // the server saved the model and the draft already
    pick('', '');
    follow();
    if (ck.bid) await load(props.pid);
  } catch { /* message shown by the API helper */ } finally { layerBusy.value = false; }
}
</script>

<style scoped>
.ckp { display: flex; flex-direction: column; gap: 5px; padding: 6px 8px; height: 100%; box-sizing: border-box; color: var(--el-text-color-primary); background: var(--el-bg-color); font-size: 12.5px; min-height: 0; }
.ck-bar { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
.ttl { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; max-width: 220px; }
.sheets, .modes, .tabs { display: flex; gap: 2px; }
.sheets button, .modes button { border: 1px solid var(--el-border-color); background: var(--el-fill-color-blank); border-radius: 4px; padding: 2px 9px; font-size: 12px; cursor: pointer; color: var(--el-text-color-regular); }
.sheets button.on, .modes button.on { background: var(--el-color-primary-light-9); border-color: var(--el-color-primary); color: var(--el-color-primary-dark-2, var(--el-color-primary)); font-weight: 600; }
.tabs { border-bottom: 1px solid var(--el-border-color-lighter); }
.tabs button { border: 0; background: none; padding: 3px 9px; font-size: 12px; color: var(--el-text-color-secondary); cursor: pointer; border-bottom: 2px solid transparent; }
.tabs button.on { color: var(--el-text-color-primary); border-bottom-color: var(--el-color-primary); }
.grow { flex: 1; }
.pw { display: inline-flex; align-items: center; gap: 4px; font-size: 12px; }
.pw i { width: 9px; height: 9px; border-radius: 50%; background: #94a3b8; }
.pw.on i { background: #dc2626; box-shadow: 0 0 4px #dc2626; }
.pw.lk { color: #b45309; font-weight: 600; } .pw.lk i { background: #f59e0b; }
.ck-hint { font-size: 12px; line-height: 1.5; color: var(--el-color-primary-dark-2, #ae7b12); background: var(--el-color-primary-light-9); border-radius: 4px; padding: 3px 8px; }
.ck-hint.err { color: var(--el-color-danger); background: var(--el-color-danger-light-9); }
.ck-main { flex: 1; min-height: 0; display: flex; flex-direction: column; gap: 6px; }
.ck-sch { flex: none; height: 46vh; }
.ck-side { display: flex; flex-direction: column; gap: 6px; min-height: 0; }
.wide .ck-main { flex-direction: row; }
.wide .ck-sch { flex: 1; height: auto; min-width: 0; }
.wide .ck-side { width: 384px; flex: none; overflow: auto; }
.ck-tab { flex: 1; min-height: 120px; overflow: auto; }
.info { display: flex; flex-direction: column; gap: 5px; }
.ih { display: flex; align-items: center; gap: 6px; }
.sub { display: flex; align-items: center; font-weight: 600; margin-top: 4px; color: var(--el-text-color-regular); }
.row { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
.io-on { margin-top: 8px; }
.kv { border-collapse: collapse; font-size: 12px; } .kv td { padding: 1px 8px 1px 0; }
.chips { display: flex; flex-wrap: wrap; gap: 3px; }
.chip { border: 1px solid var(--el-border-color); border-radius: 3px; padding: 0 5px; cursor: pointer; font-size: 11.5px; background: var(--el-fill-color-blank); }
.chip:hover { border-color: var(--el-color-primary); }
.chip.pa { background: #fee2e2; border-color: #ef4444; } .chip.pj-pb { background: #e5e7eb; border-color: #111827; }
.warnline { font-size: 12px; color: #b45309; }
.chk { border-radius: 4px; padding: 5px 8px; display: flex; flex-direction: column; gap: 3px; }
.chk.good { background: var(--el-color-success-light-9); border: 1px solid var(--el-color-success-light-5); }
.chk.bad { background: var(--el-color-danger-light-9); border: 1px solid var(--el-color-danger-light-5); }
.pair { margin-left: 6px; white-space: nowrap; }
.wl { display: flex; gap: 6px; font-size: 12px; padding: 1px 4px; border-radius: 3px; cursor: pointer; }
.wl.on, .wl:hover { background: var(--el-fill-color-light); }
.fp { display: flex; align-items: flex-start; gap: 6px; padding: 4px 0; border-bottom: 1px solid var(--el-border-color-lighter); }
.fp .no { min-width: 20px; text-align: center; background: var(--el-fill-color); border-radius: 3px; }
.log { display: flex; flex-direction: column; gap: 1px; font-size: 12px; }
.ev { padding: 1px 2px; } .ev.sf { color: var(--el-color-danger); font-weight: 600; } .ev.ft { color: #b45309; }
.lnk { cursor: pointer; color: var(--el-color-primary); }
.muted { color: var(--el-text-color-secondary); } .small { font-size: 11.5px; } .mono { font-family: var(--hm-font-mono); } .pad { padding: 12px; }
</style>
