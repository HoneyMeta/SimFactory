<template>
  <!-- Watch table (monitor + modify any tag, address, "DB".member) or force table (peripheral I/Q only in the Siemens dialect). -->
  <div class="wf" :data-k="mode === 'watch' ? 'watch-table' : 'force-table'">
    <div class="wf-bar">
      <template v-if="mode === 'watch'">
        <span class="muted small">{{ $t('plcProject.watchHint') }}</span>
      </template>
      <template v-else>
        <span class="muted small">{{ siemens ? $t('plcProject.forceHintSiemens') : $t('plcProject.forceHintIec') }}</span>
        <span class="grow" />
        <button class="plc-btn" :disabled="ro || !online" data-act="force-apply" @click="applyForce">{{ $t('plcProject.startForcing') }}</button>
        <button class="plc-btn st" :disabled="ro || !online" data-act="force-stop" @click="stopForce">{{ $t('plcProject.stopForcing') }}</button>
      </template>
    </div>
    <table class="pj-t">
      <thead>
        <tr>
          <th style="width: 32%">{{ mode === 'watch' ? $t('plcProject.nameOrAddress') : $t('plcProject.peripheralAddress') }}</th>
          <th v-if="mode === 'watch'" style="width: 10%">{{ $t('plcProject.displayFormat') }}</th>
          <th style="width: 16%">{{ $t('plcProject.monitorValue') }}</th>
          <th style="width: 18%">{{ mode === 'watch' ? $t('plcProject.modifyValue') : $t('plcProject.forceValue') }}</th>
          <th v-if="mode === 'force'" style="width: 8%">{{ $t('plcProject.enabled') }}</th>
          <th />
        </tr>
      </thead>
      <tbody>
        <tr v-for="(r, i) in rows" :key="i" :data-row="r.name">
          <td><input class="pj-in mono" :value="r.name" :readonly="ro" spellcheck="false" :placeholder="mode === 'force' ? '%I0.0:P' : '&quot;Data&quot;.count'" @change="set(i, 'name', $event)" /></td>
          <td v-if="mode === 'watch'">
            <select class="pj-in" :value="r.fmt || 'DEC'" :disabled="ro" @change="set(i, 'fmt', $event)"><option v-for="f in FMTS" :key="f" :value="f">{{ f }}</option></select>
          </td>
          <td class="mono live" :class="{ on: liveOf(r) === 'TRUE', forced: isForced(r.name) }">{{ liveOf(r) }}</td>
          <td>
            <div class="mv">
              <input v-if="mode === 'watch'" v-model="mods[i]" class="pj-in mono" :disabled="ro || !online" :placeholder="'TRUE / 10 / 1.5'" @keydown.enter="modify(i)" />
              <input v-else class="pj-in mono" :value="r.value ?? ''" :readonly="ro" placeholder="TRUE" @change="set(i, 'value', $event)" />
              <button v-if="mode === 'watch'" class="plc-btn sm" :disabled="ro || !online || !mods[i]" :data-act="'modify-' + i" @click="modify(i)">{{ $t('plcProject.modify') }}</button>
            </div>
          </td>
          <td v-if="mode === 'force'" style="text-align: center"><input type="checkbox" :checked="r.enabled !== false" :disabled="ro" @change="setBool(i, $event)" /></td>
          <td class="c-x"><button v-if="!ro" class="x" :title="$t('common.delete')" @click="remove(i)">×</button></td>
        </tr>
      </tbody>
    </table>
    <button v-if="!ro" class="plc-btn add" data-act="wf-add" @click="add">+ {{ $t('plcProject.addRow') }}</button>
  </div>
</template>

<script setup lang="ts">
import { $t } from '../../i18n';
import { ElMessage } from 'element-plus';
import { computed, reactive } from 'vue';
import { fmtVal } from '../plcApi';
import type { Proj } from '../project';

const props = defineProps<{ proj: Proj; mode: 'watch' | 'force'; index?: number; ro?: boolean }>();
const P = props.proj;
const FMTS = ['DEC', 'HEX', 'BIN', 'BOOL', 'TIME', 'REAL'];
const mods = reactive<Record<number, string>>({});
const siemens = computed(() => P.dialect === 'siemens');
const online = computed(() => !!P.s.online && ['RUN', 'HALT', 'STOP'].includes(P.s.online.state));
const table = computed(() => (props.mode === 'watch' ? P.s.project?.watch?.[props.index || 0] : null));
const rows = computed<any[]>(() => (props.mode === 'watch' ? table.value?.rows || [] : P.s.project?.force || []));

function findCI(o: any, k: string) { if (!o) return undefined; const kk = Object.keys(o).find((x) => x.toUpperCase() === k.toUpperCase()); return kk === undefined ? undefined : o[kk]; }
function fmt(v: any, f?: string) {
  if (v === undefined || v === null) return '';
  if (typeof v === 'number' && Number.isInteger(v)) {
    if (f === 'HEX') return '16#' + (v >>> 0).toString(16).toUpperCase();
    if (f === 'BIN') return '2#' + (v >>> 0).toString(2);
    if (f === 'TIME') return fmtVal(v, 'TIME');
  }
  return fmtVal(v);
}
function liveOf(r: any) {
  const o = P.s.online;
  if (!o || !r.name) return '';
  const name = String(r.name).replace(/:P$/i, '');
  let v = findCI(o.watch, r.name);
  if (v === undefined) v = findCI(o.vars, name);
  if (v === undefined) { const io = (o.io || []).find((x: any) => [String(x.name).toUpperCase(), String(x.addr || '').toUpperCase()].includes(name.toUpperCase())); v = io?.value; }
  return fmt(v, r.fmt);
}
function isForced(name: string) { return !!name && !!P.s.online?.forced && Object.keys(P.s.online.forced).some((k) => k.toUpperCase() === String(name).replace(/:P$/i, '').toUpperCase() || k.toUpperCase() === String(name).toUpperCase()); }
const parse = (v: string) => (/^(true|false)$/i.test(v.trim()) ? v.trim().toLowerCase() === 'true' : /^-?\d+(\.\d+)?$/.test(v.trim()) ? Number(v) : v.trim());

function set(i: number, k: string, e: Event) { const v = (e.target as HTMLInputElement).value.trim(); P.change(() => { rows.value[i][k] = k === 'value' ? parse(v) : v; }); }
function setBool(i: number, e: Event) { const v = (e.target as HTMLInputElement).checked; P.change(() => { rows.value[i].enabled = v; }); }
function add() { P.change(() => { rows.value.push(props.mode === 'watch' ? { name: '', fmt: 'DEC' } : { name: '', value: true, enabled: true }); }); }
function remove(i: number) { P.change(() => { rows.value.splice(i, 1); }); }
async function modify(i: number) {
  const r = rows.value[i];
  if (!r?.name || mods[i] === undefined || mods[i] === '') return;
  try { await P.act({ action: 'write', name: r.name, value: parse(mods[i]) }); ElMessage.success($t('plcProject.modifiedTo', [r.name, mods[i]])); } catch { /* the API already showed the error */ }
}
async function applyForce() {
  let n = 0;
  for (const r of rows.value) {
    if (!r.name || r.enabled === false) continue;
    try { await P.act({ action: 'force', name: r.name, value: r.value }); n++; } catch { /* refused (e.g. M or DB in the Siemens dialect): the API showed why */ }
  }
  if (n) ElMessage.success($t('plcProject.forcedN', [n]));
}
async function stopForce() { try { await P.act({ action: 'unforce_all' }); ElMessage.success($t('plcWorkbench.releaseAllForces')); } catch { /* shown */ } }
</script>

<style scoped>
.wf { padding: 8px 12px; height: 100%; overflow: auto; box-sizing: border-box; }
.wf-bar { display: flex; align-items: center; gap: 6px; margin-bottom: 6px; }
.grow { flex: 1; }
.pj-t { width: 100%; border-collapse: collapse; font-size: 12px; background: var(--ld-card); }
.pj-t th { text-align: left; color: var(--ld-mu); font-weight: 600; padding: 4px 6px; border-bottom: 1px solid var(--ld-ln); background: var(--ld-bar); }
.pj-t td { padding: 1px 4px; border-bottom: 1px solid var(--ld-ln); }
.pj-in { width: 100%; box-sizing: border-box; height: 24px; border: 1px solid transparent; border-radius: 3px; background: transparent; color: var(--ld-tx); padding: 0 5px; font: inherit; font-size: 12px; outline: none; }
.pj-in:hover:not([readonly]):not(:disabled) { border-color: var(--ld-ln); }
.pj-in:focus { border-color: var(--ld-sel); background: var(--ld-card); }
.live { color: var(--ld-live); padding-left: 8px !important; }
.live.on { font-weight: 600; }
.live.forced { color: var(--ld-force); }
.mv { display: flex; gap: 4px; align-items: center; }
.plc-btn.sm { height: 22px; padding: 0 6px; font-size: 11.5px; }
.x { border: 0; background: none; color: var(--ld-mu); cursor: pointer; font-size: 14px; }
.c-x { width: 24px; text-align: center; }
.add { margin-top: 6px; }
.small { font-size: 11.5px; }
</style>
