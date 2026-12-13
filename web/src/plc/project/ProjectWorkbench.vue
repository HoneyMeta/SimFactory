<template>
  <!-- 7.0 project workbench: project tree | open editors (blocks, DBs, data types, tags, device, watch / force tables, diagnostics) | instructions. -->
  <div class="pj" data-k="project-workbench" @keydown="onKey">
    <div class="pw-bar">
      <slot name="lead" />
      <el-select :model-value="P.dialect" size="small" class="dia" :disabled="ro" data-k="pj-dialect" @update:model-value="setDialect">
        <el-option value="iec" :label="$t('plcProject.dialectIec')" />
        <el-option value="siemens" :label="$t('plcProject.dialectSiemens')" />
      </el-select>
      <i class="plc-sep" />
      <button class="plc-btn" :title="$t('plcWorkbench.saveTheProjectCtrlS')" :disabled="!!P.s.busy || ro" data-act="pj-save" @click="P.save()"><el-icon><DocumentChecked /></el-icon>{{ $t('common.save') }}<b v-if="P.dirty" class="dot" /></button>
      <button class="plc-btn" :title="$t('plcProject.undo')" :disabled="!P.s.undo.length || ro" @click="P.undoOne()"><el-icon><RefreshLeft /></el-icon></button>
      <button class="plc-btn" :title="$t('plcProject.redo')" :disabled="!P.s.redo.length || ro" @click="P.redoOne()"><el-icon><RefreshRight /></el-icon></button>
      <button class="plc-btn" :title="$t('plcWorkbench.compileAndCheckWithoutDownloading')" :disabled="!!P.s.busy" data-act="pj-compile" @click="P.compile()"><el-icon><Finished /></el-icon>{{ $t('common.compile') }}</button>
      <button class="plc-btn pri" :disabled="!!P.s.busy || isExt || ro" data-act="pj-download" @click="dlOpen = true"><el-icon><Download /></el-icon>{{ $t('common.download') }}</button>
      <i class="plc-sep" />
      <button class="plc-btn go" :class="{ on: st === 'RUN' }" data-act="pj-run" :disabled="isExt || !hasProg || ro" @click="act('run')"><el-icon><VideoPlay /></el-icon>{{ $t('common.run') }}</button>
      <button class="plc-btn st" :title="$t('plcWorkbench.stopAllOutputsBecome0')" data-act="pj-stop" :disabled="isExt || !hasProg || ro" @click="act('stop')"><el-icon><VideoPause /></el-icon>{{ $t('common.stop') }}</button>
      <button v-if="P.dialect === 'siemens'" class="plc-btn" :title="$t('plcProject.mresTip')" data-act="pj-mres" :disabled="isExt || ro" @click="mres">MRES</button>
      <el-dropdown trigger="click" @command="more">
        <button class="plc-btn" :title="$t('plcWorkbench.moreBreakpointsForcingResetImport')"><el-icon><MoreFilled /></el-icon></button>
        <template #dropdown><el-dropdown-menu>
          <el-dropdown-item command="step">{{ $t('plcWorkbench.stepScanCycle') }}</el-dropdown-item>
          <template v-if="!ro">
            <el-dropdown-item command="clearbp" :disabled="!P.s.online?.bps_all?.length && !P.s.online?.bps?.length">{{ $t('plcWorkbench.clearAllBreakpoints') }}</el-dropdown-item>
            <el-dropdown-item command="unforce" :disabled="!Object.keys(P.s.online?.forced || {}).length">{{ $t('plcWorkbench.releaseAllForces') }}</el-dropdown-item>
            <el-dropdown-item command="warm" divided>{{ $t('plcWorkbench.warmResetRetainRetentiveVariables') }}</el-dropdown-item>
            <el-dropdown-item command="cold">{{ $t('plcWorkbench.coldResetResetAllValues') }}</el-dropdown-item>
            <el-dropdown-item command="reset_stats">{{ $t('plcWorkbench.resetScanTimeStatistics') }}</el-dropdown-item>
            <el-dropdown-item command="reload" divided>{{ $t('plcWorkbench.reloadProject') }}</el-dropdown-item>
          </template>
        </el-dropdown-menu></template>
      </el-dropdown>
      <span class="grow" />
      <el-switch v-model="P.s.monitor" size="small" :active-text="$t('common.onlineMonitor')" />
      <span class="plc-chip" :class="st" data-state>{{ STATE_CN[st] || st || '—' }}<i /></span>
      <span v-if="mismatch" class="plc-chip warn" data-k="pj-same" :title="$t('plcWorkbench.theEditorProgramDiffersFrom')">{{ $t('plcWorkbench.notDownloaded') }}</span>
      <span v-else-if="P.s.onlineHash" class="plc-chip ok" data-k="pj-same">{{ $t('plcProject.onlineSame') }}</span>
      <span v-if="ro" class="plc-chip">{{ $t('signals.readOnly2') }}</span>
      <button class="plc-btn" data-act="classic-view" :title="$t('plcProject.classicViewTip')" @click="emit('classic')">{{ $t('plcProject.classicView') }}</button>
      <slot name="tail" />
    </div>
    <div v-if="P.s.online?.error" class="pw-err" @click="gotoErr(P.s.online.error)">
      {{ $t('plcWorkbench.plcRuntimeError0', [P.s.online.error.msg]) }} <b v-if="P.s.online.error.block">{{ P.s.online.error.block }}</b>
      <template v-if="P.s.online.error.line">{{ $t('plcWorkbench.line0', [P.s.online.error.line]) }}</template>
    </div>
    <PlcHaltBar :pid="pid" />
    <div v-if="stack.length > 1" class="stk" data-k="pj-stack">
      <b>{{ $t('plcProject.callStack') }}</b>
      <template v-for="(f, i) in stack" :key="i">
        <span v-if="i" class="muted">→</span>
        <a :class="{ cur: i === stack.length - 1 }" @click="gotoFrame(f)">{{ f.block }}<template v-if="f.instance"> [{{ f.instance }}]</template>
          <span class="muted"> {{ f.line ? $t('plcProject.line0', [f.line]) : f.rung != null ? $t('common.rung0', [f.rung + 1]) : '' }}</span></a>
      </template>
    </div>

    <div v-if="!P.s.project" class="pad muted">{{ $t('plcWorkbench.loadingPlcProgram') }}</div>
    <div v-else class="pj-body">
      <ProjectTree class="pj-tree" :proj="P" :active="P.s.active" :ro="ro" @open="openKey" />
      <div class="pj-center">
        <div class="tabs">
          <button v-for="k in P.s.tabs" :key="k" class="tab" :class="{ on: P.s.active === k, err: errTab(k) }" :data-tab="k" @click="openKey(k)">
            <span>{{ tabLabel(k) }}</span><i class="x" @click.stop="P.close(k)">×</i>
          </button>
          <span class="grow" />
          <button v-if="kind === 'blk' && !ro" class="tab tgl" :class="{ on: instrOn }" data-act="toggle-instr" @click="instrOn = !instrOn">{{ $t('plcProject.instructions') }}</button>
        </div>
        <div class="pane">
          <!-- Block: interface over the code -->
          <div v-if="kind === 'blk' && curBlk && adapter" class="pj-bv">
            <div class="bv-h">
              <span class="kd" :class="curBlk.kind">{{ curBlk.kind }}{{ curBlk.number }}</span><b>{{ curBlk.name }}</b>
              <span class="muted">{{ curBlk.lang === 'LD' ? 'LAD' : 'SCL' }}</span>
              <span v-if="curBlk.kind === 'OB' && curBlk.cycle_ms" class="muted">· {{ $t('plcProject.everyMs0', [curBlk.cycle_ms]) }}</span>
              <span v-if="curBlk.kind === 'FC' && curBlk.ret" class="muted">· {{ $t('plcProject.returnType') }} {{ curBlk.ret }}</span>
              <template v-if="curBlk.kind === 'FB'">
                <span class="muted">{{ $t('plcProject.fbInstance') }}</span>
                <el-select v-model="instSel" size="small" class="inst" :placeholder="instances.length ? $t('plcProject.firstCall') : $t('plcProject.noInstanceYet')" clearable :disabled="!instances.length" data-k="fb-instance">
                  <el-option v-for="n in instances" :key="n" :value="n" :label="n" />
                </el-select>
              </template>
              <span class="grow" />
              <button class="plc-btn" data-act="toggle-iface" @click="ifaceOn = !ifaceOn">{{ ifaceOn ? '▾' : '▸' }} {{ $t('plcProject.blockInterface') }} <span class="muted">{{ curBlk.vars.length }}</span></button>
            </div>
            <div v-if="ifaceOn" class="bv-if">
              <VarRows :rows="curBlk.vars" mode="iface" :sections="sectionsFor(curBlk.kind, legacyOb1)" :ro="ro" :extra-types="extraTypes"
                :live="liveOn ? liveLocal : undefined" :errors="adapter.s.errors" :change="chg" />
            </div>
            <div class="bv-ed">
              <LadderEditor v-if="curBlk.lang === 'LD'" ref="ldRef" :key="'ld' + curBlk.name" :sess="adapter" :readonly="ro" @xref="onXref" />
              <StEditor v-else ref="stRef" :key="'st' + curBlk.name" :sess="adapter" :readonly="ro" />
            </div>
          </div>
          <!-- Data block -->
          <div v-else-if="kind === 'db' && curDb" class="pj-pv">
            <div class="bv-h">
              <span class="kd DB">DB{{ curDb.number }}</span><b>{{ curDb.name }}</b>
              <span v-if="curDb.kind === 'instance'" class="muted">{{ $t('plcProject.instanceDbOf0', [curDb.of]) }}</span>
              <el-checkbox v-else :model-value="curDb.optimized !== false" :disabled="ro" size="small" @update:model-value="(v: any) => P.change(() => { curDb.optimized = !!v; })">{{ $t('plcProject.optimizedAccess') }}</el-checkbox>
            </div>
            <VarRows v-if="curDb.kind !== 'instance'" :rows="curDb.vars" mode="db" :ro="ro" :extra-types="extraTypes" :live="liveOn ? liveDb : undefined" :change="chg" />
            <VarRows v-else :rows="instRows" mode="iface" :sections="['VAR_INPUT', 'VAR_OUTPUT', 'VAR_IN_OUT', 'VAR']" ro :live="liveOn ? liveDb : undefined" :change="chg" />
          </div>
          <!-- PLC data type -->
          <div v-else-if="kind === 'udt' && curUdt" class="pj-pv">
            <div class="bv-h">
              <span class="kd UDT">T</span><b>{{ curUdt.name }}</b>
              <input class="cmt" :value="curUdt.comment" :readonly="ro" :placeholder="$t('common.comment')" @change="(e: any) => P.change(() => { curUdt.comment = e.target.value; })" />
            </div>
            <VarRows :rows="curUdt.members" mode="udt" :ro="ro" :extra-types="udtNames.filter((n) => n !== curUdt.name)" :change="chg" />
          </div>
          <!-- PLC tags + the unit's wired I/O -->
          <div v-else-if="kind === 'tags'" class="pj-pv">
            <div class="bv-h"><b>{{ $t('plcProject.defaultTagTable') }}</b><span class="muted">{{ $t('plcProject.tagsHint') }}</span></div>
            <VarRows :rows="P.s.project.tags" mode="tags" :ro="ro" :extra-types="udtNames" :live="liveOn ? liveTag : undefined" :change="chg" />
            <div class="bv-h"><b>{{ $t('plcProject.unitIo') }}</b><span class="muted">{{ $t('plcProject.unitIoHint') }}</span></div>
            <table class="pj-t" data-k="pj-io">
              <thead><tr><th>{{ $t('common.name') }}</th><th>{{ $t('plcProject.address') }}</th><th>{{ $t('plcProject.dataType') }}</th><th>{{ $t('common.comment') }}</th><th v-if="liveOn">{{ $t('plcProject.monitorValue') }}</th></tr></thead>
              <tbody><tr v-for="e in ioRows" :key="e.name"><td class="mono">{{ e.name }}</td><td class="mono">{{ e.addr }}</td><td class="mono">{{ e.type || 'BOOL' }}</td><td>{{ e.comment }}</td>
                <td v-if="liveOn" class="mono">{{ fmt(e.value) }}</td></tr></tbody>
            </table>
          </div>
          <HwConfig v-else-if="kind === 'dev'" :proj="P" :ro="ro" />
          <WatchForce v-else-if="kind === 'watch'" :key="P.s.active" :proj="P" mode="watch" :index="Number(keyName)" :ro="ro" />
          <WatchForce v-else-if="kind === 'force'" :proj="P" mode="force" :ro="ro" />
          <DiagBuffer v-else-if="kind === 'diag'" :proj="P" @goto="gotoErr" />
          <div v-else class="pad muted">{{ $t('plcProject.openFromTree') }}</div>
        </div>
        <!-- Compiler messages of the whole project -->
        <div v-if="msgOn" class="pj-msgs" data-k="pj-msgs">
          <div v-if="!P.s.compile" class="muted pad">{{ $t('plcWorkbench.notCompiledYetClickCompile') }}</div>
          <div v-else-if="!P.s.errors.length && !P.s.warnings.length" class="ok pad">{{ $t('plcWorkbench.compilationSuccessfulWithNoErrors') }}</div>
          <div v-for="(e, i) in P.s.errors" :key="'e' + i" class="pj-msg err" @click="gotoErr(e)">✖ <b>{{ e.block || P.ob1Name() }}</b> <b>{{ where(e) }}</b>{{ e.msg }}</div>
          <div v-for="(e, i) in P.s.warnings" :key="'w' + i" class="pj-msg warn" @click="gotoErr(e)">⚠ <b>{{ e.block || P.ob1Name() }}</b> <b>{{ where(e) }}</b>{{ e.msg }}</div>
        </div>
        <div class="pw-foot" data-k="pj-foot" @click="msgOn = !msgOn">
          <template v-if="P.s.compile">
            <span :class="P.s.errors.length ? 'bad' : 'ok'">{{ P.s.errors.length ? $t('plcWorkbench.errors0', [P.s.errors.length]) : $t('plcWorkbench.compilationSuccessful') }}</span>
            <span v-if="P.s.warnings.length" class="warnc">{{ $t('plcWorkbench.warnings0', [P.s.warnings.length]) }}</span>
            <span v-if="P.s.errors[0]" class="first" @click.stop="gotoErr(P.s.errors[0])">{{ P.s.errors[0].block || P.ob1Name() }} {{ where(P.s.errors[0]) }}{{ P.s.errors[0].msg }}</span>
          </template>
          <span v-else class="muted">{{ $t('plcWorkbench.notCompiled') }}</span>
          <span class="grow" />
          <span class="muted mono">{{ scanTxt }}</span>
          <span class="muted">{{ msgOn ? '▾' : '▴' }} {{ $t('plcWorkbench.compilerMessages') }}</span>
        </div>
      </div>
      <InstrTree v-if="kind === 'blk' && curBlk && instrOn && !ro" class="pj-instr" :lang="curBlk.lang" :self="curBlk.name" @pick="pick" />
    </div>
    <DownloadDialog v-model="dlOpen" :proj="P" />
  </div>
</template>

<script setup lang="ts">
import { $t } from '../../i18n';
import { ElMessage, ElMessageBox } from 'element-plus';
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import LadderEditor from '../LadderEditor.vue';
import StEditor from '../StEditor.vue';
import PlcHaltBar from '../PlcHaltBar.vue';
import { STATE_CN } from '../plcApi';
import { sectionsFor, useProject } from '../project';
import DiagBuffer from './DiagBuffer.vue';
import DownloadDialog from './DownloadDialog.vue';
import HwConfig from './HwConfig.vue';
import InstrTree from './InstrTree.vue';
import ProjectTree from './ProjectTree.vue';
import VarRows from './VarRows.vue';
import WatchForce from './WatchForce.vue';

const props = defineProps<{ pid: string; bid: string; ro?: boolean }>();
const emit = defineEmits<{ (e: 'classic'): void }>();
const P = useProject(props.pid, props.bid);
const ldRef = ref<any>();
const stRef = ref<any>();
const dlOpen = ref(false);
const msgOn = ref(false);
const ifaceOn = ref(true);
const instrOn = ref(true);

let release: (() => void) | null = null;
onMounted(async () => {
  release = P.use();
  try { await P.load(); } catch { /* Already notified */ }
  if (P.s.active.startsWith('blk:')) P.monitorIn(P.s.active.slice(4), P.s.instance);
});
onBeforeUnmount(() => {
  release?.();
  if (P.dirty && !props.ro) P.save(true).then(() => ElMessage.info($t('plcWorkbench.plcProgramChangesSavedAutomatically'))).catch(() => undefined);
});

const kind = computed(() => P.s.active.split(':')[0]);
const keyName = computed(() => P.s.active.slice(P.s.active.indexOf(':') + 1));
const curBlk = computed<any>(() => (kind.value === 'blk' ? P.blockOf(keyName.value) : null));
const curDb = computed<any>(() => (kind.value === 'db' ? P.dbOf(keyName.value) : null));
const curUdt = computed<any>(() => (kind.value === 'udt' ? P.s.project?.udts.find((u: any) => u.name === keyName.value) : null));
const adapter = computed<any>(() => (curBlk.value ? P.block(curBlk.value.name) : null));
const udtNames = computed<string[]>(() => (P.s.project?.udts || []).map((u: any) => u.name));
const extraTypes = computed(() => [...udtNames.value, ...(P.s.project?.blocks || []).filter((b: any) => b.kind === 'FB').map((b: any) => b.name)]);
const legacyOb1 = computed(() => !!curBlk.value && curBlk.value.kind === 'OB' && Number(curBlk.value.number) === 1
  && (P.s.legacy || curBlk.value.vars.some((v: any) => (v.section || 'VAR') === 'VAR')));
const instRows = computed(() => {
  const fb = curDb.value ? P.blockOf(curDb.value.of) : null;
  return fb ? fb.vars.filter((v: any) => ['VAR_INPUT', 'VAR_OUTPUT', 'VAR_IN_OUT', 'VAR'].includes(v.section || 'VAR')) : [];
});
const instances = computed<string[]>(() => (P.s.online && (P.s.online.block || '') === P.s.monBlock && curBlk.value?.kind === 'FB' ? P.s.online.instances || [] : []));
const instSel = computed({
  get: () => P.s.instance || '',
  set: (v: string) => { if (curBlk.value) P.monitorIn(curBlk.value.name, v || ''); },
});
const st = computed(() => P.s.online?.state || '');
const isExt = computed(() => st.value === 'EXTERNAL');
const hasProg = computed(() => !!P.s.online?.hash || !!P.s.onlineHash);
const mismatch = computed(() => !isExt.value && !!P.s.onlineHash && (P.dirty || (!!P.s.projectHash && P.s.onlineHash !== P.s.projectHash)));
const liveOn = computed(() => P.s.monitor && !!P.s.online && !isExt.value);
const stack = computed<any[]>(() => P.s.online?.halt?.stack || []);
const ioRows = computed(() => { const live = new Map((P.s.online?.io || []).map((e: any) => [e.name, e])); return P.s.io.map((e: any) => ({ ...e, value: (live.get(e.name) as any)?.value })); });
const scanTxt = computed(() => {
  const sc = P.s.online?.scan;
  return sc && !isExt.value ? $t('plcWorkbench.scan0MsAverage1', [sc.last_ms.toFixed(2), Number(sc.avg_ms).toFixed(2), sc.max_ms.toFixed(2), sc.cycle_ms]) : '';
});

function fmt(v: any): string | null {
  if (v === undefined || v === null) return null;
  if (typeof v === 'boolean') return v ? 'TRUE' : 'FALSE';
  if (typeof v === 'number') return Number.isInteger(v) ? String(v) : v.toFixed(3).replace(/0+$/, '');
  if (typeof v === 'object') return '…';
  return String(v);
}
const liveLocal = (n: string) => fmt(adapter.value?.s.online?.vars?.[n]);
const liveTag = (n: string) => fmt(P.s.online?.vars?.[n]);
const liveDb = (n: string) => {
  const d = curDb.value; if (!d) return null;
  const v = P.s.online?.vars?.[d.name]?.[n];
  return fmt(v !== undefined ? v : P.s.online?.watch?.[`"${d.name}".${n}`]);
};
const chg = (fn: () => void) => P.change(() => fn());

function tabLabel(k: string) {
  const [t, n] = [k.split(':')[0], k.slice(k.indexOf(':') + 1)];
  if (t === 'dev') return $t('plcProject.deviceConfiguration');
  if (t === 'tags') return $t('plcProject.plcTags');
  if (t === 'force') return $t('plcProject.forceTable');
  if (t === 'diag') return $t('plcProject.diagnosticBuffer');
  if (t === 'watch') return P.s.project?.watch[Number(n)]?.name || n;
  if (t === 'blk') { const b = P.blockOf(n); return b ? `${n} [${b.kind}${b.number}]` : n; }
  return n;
}
const errTab = (k: string) => k.startsWith('blk:') && P.s.errors.some((e: any) => (e.block || P.ob1Name()) === k.slice(4));
function openKey(k: string) {
  P.open(k);
  if (k.startsWith('blk:')) { const b = P.blockOf(k.slice(4)); P.monitorIn(k.slice(4), b?.kind === 'FB' && (P.s.monBlock || P.ob1Name()) === k.slice(4) ? P.s.instance : ''); }
}
async function setDialect(d: 'iec' | 'siemens') {
  if (d === P.dialect) return;
  P.convertDialect(d);
  ElMessage.info(d === 'siemens' ? $t('plcProject.dialectNowSiemens') : $t('plcProject.dialectNowIec'));
}
async function act(action: string, extra: any = {}) {
  try { await P.act({ action, ...extra }); } catch { /* Already notified */ }
}
async function mres() {
  try { await ElMessageBox.confirm($t('plcProject.mresConfirm'), 'MRES', { type: 'warning' }); } catch { return; }
  await act('mres');
}
async function more(c: string) {
  if (c === 'step') await act('step', { kind: 'scan' });
  else if (c === 'clearbp') await act('breakpoint', { clear: true });
  else if (c === 'unforce') await act('unforce_all');
  else if (c === 'warm' || c === 'cold') await act('reset', { cold: c === 'cold' });
  else if (c === 'reset_stats') await act('reset_stats');
  else if (c === 'reload') {
    if (P.dirty) { try { await ElMessageBox.confirm($t('plcWorkbench.unsavedChangesInTheEditor'), $t('plcWorkbench.reload'), { type: 'warning' }); } catch { return; } }
    await P.load(true); P.clearCompile();
  }
}
function where(e: any) {
  if (e.line) return $t('plcWorkbench.line01', [e.line, e.col ? $t('plcWorkbench.column0', [e.col]) : '']);
  if (e.rung !== undefined && e.rung !== null) return $t('plcWorkbench.rung03', [e.rung + 1]);
  if (e.var) return $t('plcWorkbench.variable0', [e.var]);
  return '';
}
function gotoErr(e: any) {
  const name = e.block || P.ob1Name();
  if (!P.blockOf(name)) return;
  openKey('blk:' + name);
  if (e.var) ifaceOn.value = true;
  nextTick(() => nextTick(() => {
    if (e.line && stRef.value) stRef.value.gotoLine(e.line);
    if (e.rung !== undefined && e.rung !== null && adapter.value) {
      const s = adapter.value.s;
      if (e.elem) { s.sel = [e.elem]; s.selRung = -1; } else { s.sel = []; s.selRung = e.rung; }
      nextTick(() => document.querySelector(`.pj .lde [data-rung="${e.rung}"]`)?.scrollIntoView({ block: 'nearest' }));
    }
  }));
}
function gotoFrame(f: any) {
  P.open('blk:' + f.block);
  P.monitorIn(f.block, f.instance || '');
  gotoErr({ block: f.block, line: f.line, rung: f.rung });
}
/** Halting in another block opens it, in the halted call environment. */
watch(() => { const h = P.s.online?.halt; return h ? `${h.block || ''}|${h.line || ''}|${h.rung ?? ''}` : ''; }, (k) => {
  const h = P.s.online?.halt;
  if (!k || !h?.block || !P.blockOf(h.block)) return;
  const top = (h.stack || [])[h.stack?.length - 1] || {};
  if (P.s.active !== 'blk:' + h.block) { P.open('blk:' + h.block); P.monitorIn(h.block, top.instance || ''); }
});
/** Double-clicking a CALL box / DB operand: open the called block (FB instance DB → the FB, in that instance). */
function onXref(name: string) {
  const n = String(name || '').replace(/^"|"$/g, '').split(/[".]/)[0];
  if (P.blockOf(n)) { openKey('blk:' + n); return; }
  const d = P.dbOf(n);
  if (d?.kind === 'instance' && P.blockOf(d.of)) { P.open('blk:' + d.of); P.monitorIn(d.of, d.name); return; }
  if (d) openKey('db:' + d.name);
}
function pick(k: string) {
  if (curBlk.value?.lang === 'LD') ldRef.value?.tool(k);
  else if (k) stRef.value?.insertText(k);
}
function onKey(e: KeyboardEvent) {
  if (e.defaultPrevented || !(e.ctrlKey || e.metaKey) || e.key.toLowerCase() !== 's') return;
  e.preventDefault();
  if (!props.ro) P.save();
}
</script>

<style scoped>
.pj { display: flex; flex-direction: column; height: 100%; min-height: 0; background: var(--ld-bg); }
.pw-bar { display: flex; align-items: center; gap: 5px; padding: 6px 8px; border-bottom: 1px solid var(--ld-ln); background: var(--ld-card); flex-wrap: wrap; }
.dia { width: 120px; }
.dot { display: inline-block; width: 6px; height: 6px; border-radius: 50%; background: var(--ld-halt); margin-left: 2px; }
.plc-btn.pri { background: var(--ld-sel); color: #fff; border-color: var(--ld-sel); }
.plc-btn.pri:disabled { opacity: .5; }
.pw-err { padding: 5px 12px; background: var(--ld-bad-bg); color: var(--ld-bad); border-bottom: 1px solid var(--ld-bad); cursor: pointer; font-size: 12.5px; }
.stk { display: flex; align-items: center; gap: 6px; padding: 4px 12px; font-size: 12px; background: var(--ld-info-bg); border-bottom: 1px solid var(--ld-ln); flex-wrap: wrap; }
.stk a { cursor: pointer; color: var(--ld-sel); } .stk a.cur { font-weight: 700; }
.pj-body { flex: 1; min-height: 0; display: flex; }
.pj-tree { width: 230px; flex: none; }
.pj-instr { width: 200px; flex: none; }
.pj-center { flex: 1; min-width: 0; display: flex; flex-direction: column; }
.tabs { display: flex; align-items: center; gap: 2px; padding: 0 6px; background: var(--ld-bar); border-bottom: 1px solid var(--ld-ln); overflow-x: auto; overflow-y: hidden; scrollbar-width: none; flex: none; }
.tab { display: flex; align-items: center; gap: 6px; height: 30px; padding: 0 8px 0 12px; border: 0; border-bottom: 2px solid transparent; background: none; color: var(--hm-text-2, #44536a);
  cursor: pointer; font: inherit; font-size: 12.5px; white-space: nowrap; flex: none; }
.tab.on { color: var(--ld-sel); border-bottom-color: var(--ld-sel); font-weight: 600; }
.tab.err span { color: var(--ld-bad); }
.tab .x { font-style: normal; color: var(--ld-mu); padding: 0 2px; border-radius: 3px; } .tab .x:hover { background: var(--ld-hov); color: var(--ld-bad); }
.tab.tgl { padding: 0 10px; }
.pane { flex: 1; min-height: 0; overflow: hidden; }
.pj-bv { display: flex; flex-direction: column; height: 100%; min-height: 0; }
.bv-h { display: flex; align-items: center; gap: 8px; padding: 6px 10px; font-size: 12.5px; border-bottom: 1px solid var(--ld-ln); background: var(--ld-card); flex: none; flex-wrap: wrap; }
.bv-if { max-height: 38%; overflow: auto; border-bottom: 2px solid var(--ld-ln); flex: none; background: var(--ld-card); }
.bv-ed { flex: 1; min-height: 0; }
.pj-pv { height: 100%; overflow: auto; }
.inst { width: 180px; }
.cmt { flex: 1; max-width: 420px; height: 24px; border: 1px solid var(--ld-ln); border-radius: 4px; padding: 0 6px; font: inherit; font-size: 12px; background: var(--ld-card); color: var(--ld-tx); }
.kd { font-size: 10px; font-weight: 700; border-radius: 3px; padding: 1px 5px; color: #fff; background: #6b7a90; }
.kd.OB { background: #7c4dbd; } .kd.FB { background: #1463d6; } .kd.FC { background: #0f8a6a; } .kd.DB { background: #b06c12; } .kd.UDT { background: #8a8f99; }
.pj-t { width: 100%; border-collapse: collapse; font-size: 12px; background: var(--ld-card); }
.pj-t th { text-align: left; color: var(--ld-mu); font-weight: 600; padding: 4px 8px; border-bottom: 1px solid var(--ld-ln); background: var(--ld-bar); }
.pj-t td { padding: 3px 8px; border-bottom: 1px solid var(--ld-ln); }
.pj-msgs { height: 130px; flex: none; overflow: auto; padding: 4px 0; background: var(--ld-card); border-top: 1px solid var(--ld-ln); }
.pj-msg { padding: 4px 14px; cursor: pointer; border-bottom: 1px solid var(--ld-ln); font-size: 12.5px; }
.pj-msg:hover { background: var(--ld-hov); }
.pj-msg.err { color: var(--ld-bad); } .pj-msg.warn { color: var(--ld-warn); }
.pj-msg b { font-weight: 600; margin-right: 4px; }
.pw-foot { display: flex; align-items: center; gap: 12px; height: 24px; padding: 0 10px; border-top: 1px solid var(--ld-ln); background: var(--ld-card); font-size: 11.5px; cursor: pointer; flex: none; }
.pw-foot .ok { color: var(--ld-pow); } .pw-foot .bad { color: var(--ld-bad); } .warnc { color: var(--ld-warn); }
.first { color: var(--ld-mu); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; max-width: 45%; }
.pad { padding: 16px; } .ok { color: var(--ld-pow); } .grow { flex: 1; }
</style>
