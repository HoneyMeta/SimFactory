<template>
  <div class="drv" :class="{ wide }">
    <div class="bar">
      <el-select v-if="cells.length > 1" v-model="bid" size="small" style="width: 150px" :placeholder="$t('drive.cell')">
        <el-option v-for="b in cells" :key="b.id" :value="b.id" :label="b.name || b.id" />
      </el-select>
      <el-select v-if="(d?.comps || []).length > 1" v-model="comp" size="small" style="width: 130px">
        <el-option v-for="c in d.comps" :key="c.id" :value="c.id" :label="c.label" />
      </el-select>
      <span v-else-if="d" class="dname">{{ d.label }}</span>
      <span class="grow" />
      <el-radio-group v-if="d" :model-value="d.dialect" size="small" :disabled="ro" data-act="dialect" @change="switchDialect">
        <el-radio-button v-for="x in dialects" :key="x.id" :value="x.id">{{ x.label }}</el-radio-button>
      </el-radio-group>
    </div>
    <EmptyState v-if="!cells.length" kind="data" class="dock-empty" :title="$t('drive.noDrive')" />
    <div v-else-if="err && !d" class="pad muted">{{ err }}</div>
    <div v-else-if="d" class="body">
      <div class="col left">
        <Keypad :v="d.keypad" :dialect="d.dialect" :title="d.label" :busy="busy" :ro="ro" @key="key" />
        <div class="msg" :class="{ on: !!d.keypad?.msg_text }" data-msg>{{ d.keypad?.msg_text || hint }}</div>
        <div v-if="d.fault" class="flt" data-fault><el-icon><WarningFilled /></el-icon>{{ $t('drive.activeFault01', [d.fault.code, d.fault_name]) }}</div>
        <div class="sec">{{ $t('drive.monitor') }}</div>
        <div class="mon">
          <div><small>{{ $t('drive.outputFrequency') }}</small><b class="mono">{{ f2(st.hz) }}</b><i>Hz</i></div>
          <div><small>{{ $t('drive.setFrequency') }}</small><b class="mono">{{ f2(st.hz_set) }}</b><i>Hz</i></div>
          <div><small>{{ $t('drive.current') }}</small><b class="mono">{{ f2(st.amps) }}</b><i>A</i></div>
          <div><small>{{ $t('drive.dcLink') }}</small><b class="mono">{{ st.vdc ?? '—' }}</b><i>V</i></div>
          <div><small>{{ $t('drive.speed') }}</small><b class="mono">{{ st.rpm !== undefined ? Math.round(st.rpm) : '—' }}</b><i>r/min</i></div>
          <div><small>{{ $t('drive.commandSource') }}</small><b class="s">{{ d.src_text?.[0] || st.cmd || '—' }} / {{ d.src_text?.[1] || st.ref || '—' }}</b></div>
        </div>
        <div class="sec">{{ $t('drive.terminals') }}</div>
        <div class="trm">
          <span v-for="(on, i) in d.terminals?.di || []" :key="i" class="t" :class="{ on }" :title="diLabel(i)"><i />DI{{ i + 1 }}<small>{{ diLabel(i) }}</small></span>
          <span class="t" :class="{ on: d.terminals?.ro }"><i />RO</span>
          <span v-if="d.terminals?.do !== undefined" class="t" :class="{ on: d.terminals?.do }"><i />DO</span>
          <span class="t v"><small>AI</small><b class="mono">{{ aiText }}</b></span>
          <span class="t v"><small>AO</small><b class="mono">{{ typeof d.terminals?.ao === 'number' ? Math.round(d.terminals.ao * 100) + ' %' : '—' }}</b></span>
        </div>
      </div>
      <div class="col right">
        <el-tabs v-model="tab" class="tabs">
          <el-tab-pane :label="$t('drive.parameters')" name="params">
            <div class="pbar">
              <el-checkbox v-model="onlyVisible" size="small">{{ $t('drive.onlyVisible') }}</el-checkbox>
              <el-input v-model="q" size="small" clearable :placeholder="$t('drive.search')" style="width: 150px" />
            </div>
            <div class="plist">
              <table>
                <thead><tr><th>{{ $t('drive.no') }}</th><th>{{ $t('drive.name') }}</th><th>{{ $t('drive.value') }}</th><th>{{ $t('drive.range') }}</th></tr></thead>
                <tbody>
                  <tr v-for="p in rows" :key="p.id" :class="{ dim: !p.visible, ed: editId === p.id }" :data-param="p.id">
                    <td class="mono">{{ p.id }}</td>
                    <td>{{ p.name }}<el-tooltip v-if="p.run" :content="$t('drive.changeableWhileRunning')"><i class="rn">&#9679;</i></el-tooltip></td>
                    <td class="val">
                      <template v-if="editId === p.id">
                        <el-select v-if="p.opts" v-model="editVal" size="small" style="width: 150px" @change="commit(p)">
                          <el-option v-for="o in p.opts" :key="o.v" :value="o.v" :label="o.v + ' ' + o.label" />
                        </el-select>
                        <el-input-number v-else v-model="editVal" size="small" :min="p.lo" :max="p.hi" :step="p.step" controls-position="right" style="width: 120px" @keydown.enter="commit(p)" />
                        <button v-if="!p.opts" class="ib" @click="commit(p)"><el-icon><Check /></el-icon></button>
                        <button class="ib" @click="editId = ''"><el-icon><Close /></el-icon></button>
                      </template>
                      <span v-else class="mono vv" :class="{ ch: p.value !== p.default }" @click="startEdit(p)">{{ show(p) }}<i>{{ p.unit }}</i></span>
                    </td>
                    <td class="mono small">{{ p.opts ? '' : `${p.lo} – ${p.hi}` }}</td>
                  </tr>
                </tbody>
              </table>
            </div>
            <div class="tip muted">{{ $t('drive.clickAValueToChange') }}</div>
          </el-tab-pane>
          <el-tab-pane :label="$t('drive.faults')" name="faults">
            <div v-if="!d.history?.length" class="pad muted">{{ $t('drive.noFaultsRecorded') }}</div>
            <table v-else class="ftab">
              <thead><tr><th>{{ $t('drive.time') }}</th><th>{{ $t('drive.code') }}</th><th>{{ $t('drive.name') }}</th><th>{{ $t('drive.atTrip') }}</th></tr></thead>
              <tbody><tr v-for="(h, i) in d.history" :key="i"><td class="mono">{{ f2(h.t) }} s</td><td class="mono">{{ h.code }}</td><td>{{ h.name }}</td>
                <td class="mono small">{{ f2(h.f) }} Hz · {{ f2(h.i) }} A</td></tr></tbody>
            </table>
            <div class="tip muted">{{ $t('drive.faultResetTip') }}</div>
          </el-tab-pane>
          <el-tab-pane :label="$t('drive.crossReference')" name="xref">
            <div class="pbar"><span class="muted small">{{ $t('drive.theSameFunctionInThe') }}</span><span class="grow" />
              <button class="plc-btn" data-act="xref-csv" @click="download('/api/drive/xref?format=csv')"><el-icon><Download /></el-icon>{{ $t('drive.downloadCsv') }}</button></div>
            <div class="plist">
              <table>
                <thead><tr><th>{{ $t('drive.function') }}</th><th v-for="x in dialects" :key="x.id" :class="{ cur: x.id === d.dialect }">{{ x.label }}</th></tr></thead>
                <tbody><tr v-for="r in xref" :key="r.key"><td>{{ r.label }}</td><td v-for="x in dialects" :key="x.id" class="mono small" :class="{ cur: x.id === d.dialect }">{{ r[x.id] }}</td></tr></tbody>
              </table>
            </div>
          </el-tab-pane>
        </el-tabs>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { $t } from '../../i18n';
import '../../plc/plc.css';
import { ElMessageBox } from 'element-plus';
import { computed, onBeforeUnmount, ref, watch } from 'vue';
import { canEdit, download, get, P, post } from '../../api';
import { ed } from '../../editor/store';
import { cellBlocks, cs } from '../cell/state';
import EmptyState from '../../components/EmptyState.vue';
import Keypad from './Keypad.vue';

const props = defineProps<{ pid: string; wide?: boolean }>();
const ro = computed(() => !canEdit());
const cells = computed(() => cellBlocks.value.filter((b: any) => (b.params?.cell?.components || []).some((c: any) => c.type === 'vfd')));
const bid = ref('');
const comp = ref('');
const d = ref<any>(null);
const err = ref('');
const busy = ref(false);
const tab = ref('params');
const onlyVisible = ref(true);
const q = ref('');
const editId = ref('');
const editVal = ref<any>(null);
const dialects = ref<any[]>([]);
const xref = ref<any[]>([]);
const st = computed(() => d.value?.stats || {});
const f2 = (v: any) => (typeof v === 'number' ? v.toFixed(2) : '—');
const HINTS: Record<string, string> = { generic: 'drive.keypadHint_generic', siemens: 'drive.keypadHint_siemens', mitsubishi: 'drive.keypadHint_mitsubishi' };
const hint = computed(() => $t(HINTS[d.value?.dialect] || HINTS.generic));
const diLabel = (i: number) => d.value?.terminals?.di_label?.[i] || d.value?.terminals?.di_fn?.[i] || '—';
/** What is wired to the analog input: ['V' | 'mA', value]. */
const aiText = computed(() => { const a = d.value?.terminals?.ai; return Array.isArray(a) && typeof a[1] === 'number' ? `${f2(a[1])} ${a[0]}` : '—'; });

/** Follow the cell selected in the Workbench / cell editor; else the first cell with a drive. */
function follow() {
  const has = (id: string) => cells.value.some((b: any) => b.id === id);
  const hit = [...(ed.sel || []), cs.bid].find((id: string) => id && has(id));
  if (hit && hit !== bid.value) bid.value = hit;
  if (bid.value && !has(bid.value)) bid.value = '';
  if (!bid.value && cells.value.length) bid.value = cells.value[0].id;
}
watch(() => [cells.value.map((b: any) => b.id).join(), (ed.sel || []).join(), cs.bid], follow, { immediate: true });
watch(bid, () => { comp.value = ''; d.value = null; editId.value = ''; load(); });
watch(comp, (c, o) => { if (o !== undefined && c && c !== d.value?.comp) load(); });

const base = () => P(props.pid) + `/cells/${encodeURIComponent(bid.value)}/drive`;
async function load() {
  if (!bid.value) return;
  try {
    const r = await get(base() + (comp.value ? `?comp=${encodeURIComponent(comp.value)}` : ''), true);
    d.value = r; err.value = '';
    if (!comp.value) comp.value = r.comp;
  } catch (e: any) { err.value = e?.message || String(e); }
}
let timer: any = null;
async function tick() {
  if (!document.hidden && !busy.value) await load();
  timer = setTimeout(tick, 400);
}
timer = setTimeout(tick, 400);
onBeforeUnmount(() => clearTimeout(timer));
(async () => {
  try { dialects.value = (await get('/api/drive/dialects', true)).dialects; } catch { /* panel still works with ids */ }
  try { xref.value = await get('/api/drive/xref', true); } catch { xref.value = []; }
})();

async function key(k: string) {
  if (!d.value) return;
  busy.value = true;
  try { const r = await post(base() + '/key', { comp: d.value.comp, key: k, full: true }); d.value = { ...d.value, ...r }; } catch { /* already notified */ } finally { busy.value = false; }
}
async function switchDialect(x: any) {
  if (!d.value || x === d.value.dialect) return;
  const label = dialects.value.find((y) => y.id === x)?.label || x;
  const ok = await ElMessageBox.confirm(d.value.has_starts ? $t('drive.switchToTheStyle0Task', [label]) : $t('drive.switchToTheStyle0', [label]), $t('drive.parameterStyle'), { type: 'warning' }).catch(() => null);
  if (!ok) return;
  busy.value = true;
  try { const r = await post(base() + '/dialect', { comp: d.value.comp, dialect: x }); d.value = { ...d.value, ...r }; editId.value = ''; } catch { /* already notified */ } finally { busy.value = false; }
}
const rows = computed(() => {
  const s = q.value.trim().toUpperCase();
  return (d.value?.params || []).filter((p: any) => (!onlyVisible.value || p.visible) && (!s || p.id.toUpperCase().includes(s) || String(p.name).toUpperCase().includes(s)));
});
function show(p: any) {
  if (p.opts) { const o = p.opts.find((x: any) => String(x.v) === String(p.value)); return o ? `${p.value} ${o.label}` : String(p.value); }
  return typeof p.value === 'number' ? (p.step >= 1 ? String(Math.round(p.value)) : p.value.toFixed(p.step >= 0.1 ? 1 : 2)) : String(p.value ?? '—');
}
function startEdit(p: any) {
  if (ro.value) return;
  editId.value = p.id;
  editVal.value = p.opts ? (p.opts.find((o: any) => String(o.v) === String(p.value))?.v ?? p.value) : p.value;
}
async function commit(p: any) {
  busy.value = true;
  try {
    const r = await post(base() + '/param', { comp: d.value.comp, id: p.id, value: editVal.value });
    d.value = { ...d.value, ...r }; editId.value = '';
  } catch { /* already notified (range, running, quick commissioning) */ } finally { busy.value = false; }
}
</script>

<style scoped>
.drv { display: flex; flex-direction: column; height: 100%; min-height: 0; background: var(--ld-bg); }
.bar { display: flex; align-items: center; gap: 6px; padding: 6px 8px; border-bottom: 1px solid var(--ld-ln); background: var(--ld-card); flex-wrap: wrap; }
.dname { font-weight: 600; }  /* not .lbl: that global class is for 3D labels */
.body { flex: 1; min-height: 0; overflow: auto; display: flex; flex-direction: column; gap: 6px; padding: 10px; }
.wide .body { flex-direction: row; overflow: hidden; }
.col.left { display: flex; flex-direction: column; gap: 6px; }
.wide .col.left { width: 330px; flex: none; overflow: auto; }
.wide .col.right { flex: 1; min-width: 0; display: flex; flex-direction: column; }
.msg { min-height: 18px; font-size: 12px; color: var(--ld-mu); text-align: center; }
.msg.on { color: #b45309; font-weight: 600; }
.flt { display: flex; align-items: center; gap: 6px; padding: 6px 8px; border-radius: 6px; background: #fde2e2; color: #9b1c1c; font-weight: 600; font-size: 12.5px; }
.sec { margin-top: 4px; font-weight: 600; font-size: 12px; color: var(--ld-mu); }
.mon { display: grid; grid-template-columns: repeat(3, 1fr); gap: 4px; }
.mon > div { position: relative; padding: 4px 8px; border-radius: 6px; background: var(--hmi-lcd); color: var(--hmi-lcd-tx); }
.mon small { display: block; font-size: 10.5px; color: var(--hmi-lcd-mu); word-break: keep-all; } .mon b { font-size: 16px; } .mon b.s { display: block; font-size: 12px; line-height: 1.35; word-break: keep-all; }
.mon i { margin-left: 3px; font-style: normal; font-size: 10px; color: var(--hmi-lcd-mu); }
.trm { display: flex; flex-wrap: wrap; gap: 4px; }
.t { display: inline-flex; align-items: center; gap: 4px; padding: 2px 6px; border: 1px solid var(--ld-ln); border-radius: 5px; background: var(--ld-card); font-size: 11.5px; }
.t i { width: 8px; height: 8px; border-radius: 50%; background: #c3cdd9; }
.t.on i { background: #22c55e; box-shadow: 0 0 5px #22c55e; }
.t small { color: var(--ld-mu); font-size: 10.5px; }
.tabs { flex: 1; min-height: 0; }
.pbar { display: flex; align-items: center; gap: 8px; margin-bottom: 6px; }
.plist { max-height: 420px; overflow: auto; border: 1px solid var(--ld-ln); border-radius: 6px; }
.wide .plist { max-height: calc(100vh - 330px); }
table { width: 100%; border-collapse: collapse; font-size: 12px; }
th { position: sticky; top: 0; background: var(--ld-card); text-align: left; padding: 4px 6px; white-space: nowrap; border-bottom: 1px solid var(--ld-ln); font-weight: 600; z-index: 1; }
td { padding: 3px 6px; border-bottom: 1px solid var(--ld-ln); vertical-align: middle; }
tr.dim td { opacity: .5; }
tr.ed td { background: var(--ld-info-bg); }
th.cur, td.cur { background: var(--ld-info-bg); }
.val { white-space: nowrap; }
.vv { cursor: pointer; padding: 1px 4px; border-radius: 3px; }
.vv:hover { background: var(--ld-info-bg); }
.vv.ch { color: var(--hm-primary, #1463d6); font-weight: 600; }
.vv i { font-style: normal; margin-left: 3px; color: var(--ld-mu); font-size: 11px; }
.rn { font-style: normal; color: #22c55e; font-size: 8px; margin-left: 4px; vertical-align: middle; }
.ib { border: 0; background: none; cursor: pointer; color: var(--ld-tx); padding: 0 2px; }
.ftab { border: 1px solid var(--ld-ln); }
.tip { font-size: 11px; line-height: 1.6; margin-top: 6px; }
.pad { padding: 16px; } .grow { flex: 1; } .small { font-size: 11px; }
</style>
