<template>
  <!-- Rows editor for a block interface (grouped by section), a global DB, a PLC data type (UDT) or the PLC tag table. -->
  <div class="pj-rows" :data-mode="mode">
    <table class="pj-t">
      <thead>
        <tr>
          <th class="c-name">{{ $t('common.name') }}</th>
          <th class="c-type">{{ $t('plcProject.dataType') }}</th>
          <th v-if="mode === 'tags'" class="c-addr">{{ $t('plcProject.address') }}</th>
          <th v-if="mode !== 'tags'" class="c-init">{{ mode === 'db' ? $t('plcProject.startValue') : $t('plcProject.defaultValue') }}</th>
          <th v-if="mode === 'db' || mode === 'tags'" class="c-ret" :title="$t('plcProject.retainTip')">{{ $t('plcProject.retain') }}</th>
          <th v-if="live" class="c-live">{{ $t('plcProject.monitorValue') }}</th>
          <th>{{ $t('common.comment') }}</th>
          <th class="c-x" />
        </tr>
      </thead>
      <tbody>
        <template v-for="g in groups" :key="g.sec">
          <tr v-if="g.sec" class="sec" :data-sec="g.sec">
            <td :colspan="cols"><b>{{ sectionLabel(g.sec) }}</b><span class="muted small tip">{{ SEC_TIP[g.sec] }}</span>
              <button v-if="!ro" class="lnk" :data-act="'add-' + g.sec" @click="add(g.sec)">+ {{ $t('plcProject.addRow') }}</button></td>
          </tr>
          <tr v-for="r in g.rows" :key="r.i" :class="{ err: errOf(r.v) }" :data-row="r.v.name">
            <td class="c-name"><input class="pj-in mono" :value="r.v.name" :readonly="ro" spellcheck="false" @change="set(r.i, 'name', $event)" /></td>
            <td class="c-type"><input class="pj-in mono" :value="r.v.type" :readonly="ro" list="pj-types" spellcheck="false" @change="set(r.i, 'type', $event)" /></td>
            <td v-if="mode === 'tags'" class="c-addr"><input class="pj-in mono" :value="r.v.addr" :readonly="ro" placeholder="%M10.0" spellcheck="false" @change="set(r.i, 'addr', $event)" /></td>
            <td v-if="mode !== 'tags'" class="c-init"><input class="pj-in mono" :value="r.v.init ?? ''" :readonly="ro || r.v.section === 'VAR_TEMP'" spellcheck="false" @change="set(r.i, 'init', $event)" /></td>
            <td v-if="mode === 'db' || mode === 'tags'" class="c-ret"><input type="checkbox" :checked="!!r.v.retain" :disabled="ro" @change="setBool(r.i, 'retain', $event)" /></td>
            <td v-if="live" class="c-live mono" :class="{ on: live(r.v.name) === 'TRUE' }">{{ live(r.v.name) ?? '' }}</td>
            <td><input class="pj-in" :value="r.v.comment" :readonly="ro" @change="set(r.i, 'comment', $event)" /></td>
            <td class="c-x"><button v-if="!ro" class="x" :title="$t('common.delete')" @click="remove(r.i)">×</button></td>
          </tr>
          <tr v-if="!g.rows.length && g.sec" class="empty"><td :colspan="cols" class="muted small">{{ $t('plcProject.none') }}</td></tr>
        </template>
        <tr v-if="!sections && !rows.length" class="empty"><td :colspan="cols" class="muted small">{{ $t('plcProject.noRowsYet') }}</td></tr>
      </tbody>
    </table>
    <button v-if="!sections && !ro" class="plc-btn add" data-act="add-row" @click="add()">+ {{ $t('plcProject.addRow') }}</button>
    <datalist id="pj-types"><option v-for="t in types" :key="t" :value="t" /></datalist>
    <div v-for="e in errs" :key="e.msg" class="pj-err small">✖ {{ e.msg }}</div>
  </div>
</template>

<script setup lang="ts">
import { $t } from '../../i18n';
import { computed } from 'vue';
import { TYPES7 } from '../plcApi';
import { sectionLabel } from '../project';

const props = defineProps<{
  rows: any[]; mode: 'iface' | 'db' | 'udt' | 'tags'; sections?: string[]; ro?: boolean; extraTypes?: string[];
  live?: (name: string) => string | null; errors?: any[]; change: (fn: () => void) => void;
}>();
const SEC_TIP: Record<string, string> = { VAR_INPUT: $t('plcProject.secInputTip'), VAR_OUTPUT: $t('plcProject.secOutputTip'), VAR_IN_OUT: $t('plcProject.secInOutTip'),
  VAR: $t('plcProject.secStaticTip'), VAR_TEMP: $t('plcProject.secTempTip'), VAR_CONSTANT: $t('plcProject.secConstantTip') };
const cols = computed(() => 4 + (props.mode === 'tags' ? 1 : 1) + (props.mode === 'db' || props.mode === 'tags' ? 1 : 0) + (props.live ? 1 : 0));
const types = computed(() => [...TYPES7, ...(props.extraTypes || [])]);
const groups = computed(() => {
  const all = props.rows.map((v, i) => ({ v, i }));
  if (!props.sections) return [{ sec: '', rows: all }];
  return props.sections.map((sec) => ({ sec, rows: all.filter((r) => (r.v.section || 'VAR') === sec) }));
});
const errs = computed(() => (props.errors || []).filter((e) => !e.var || !props.rows.some((r) => r.name === e.var)));
const errOf = (v: any) => (props.errors || []).some((e) => e.var && e.var === v.name);

function val(e: Event) { return (e.target as HTMLInputElement).value.trim(); }
function set(i: number, k: string, e: Event) {
  const v = val(e);
  props.change(() => {
    const r = props.rows[i]; if (!r) return;
    if (k === 'init') { if (v === '') delete r.init; else r.init = /^-?\d+(\.\d+)?$/.test(v) ? Number(v) : /^(true|false)$/i.test(v) ? v.toLowerCase() === 'true' : v; }
    else r[k] = v;
  });
}
function setBool(i: number, k: string, e: Event) { const v = (e.target as HTMLInputElement).checked; props.change(() => { props.rows[i][k] = v; }); }
function add(sec?: string) {
  props.change(() => {
    const taken = new Set(props.rows.map((r) => String(r.name).toUpperCase()));
    let n = 1; while (taken.has(('Tag_' + n).toUpperCase())) n++;
    const row: any = { name: 'Tag_' + n, type: 'Bool', comment: '' };
    if (sec) row.section = sec;
    if (props.mode === 'tags') { row.table = $t('plcProject.defaultTagTable'); row.addr = ''; row.retain = false; }
    if (props.mode === 'db') row.retain = false;
    props.rows.push(row);
  });
}
function remove(i: number) { props.change(() => { props.rows.splice(i, 1); }); }
</script>

<style scoped>
.pj-rows { padding: 6px 10px 10px; }
.pj-t { width: 100%; border-collapse: collapse; font-size: 12px; background: var(--ld-card); }
.pj-t th { text-align: left; font-weight: 600; color: var(--ld-mu); padding: 4px 6px; border-bottom: 1px solid var(--ld-ln); white-space: nowrap; background: var(--ld-bar); position: sticky; top: 0; z-index: 1; }
.pj-t td { padding: 1px 4px; border-bottom: 1px solid var(--ld-ln); }
.pj-t tr.sec td { background: var(--ld-bar); padding: 4px 6px; }
.pj-t tr.err td { background: var(--ld-bad-bg); }
.pj-t tr.empty td { padding: 4px 8px; }
.c-name { width: 18%; } .c-type { width: 14%; } .c-addr { width: 11%; } .c-init { width: 12%; } .c-ret { width: 54px; text-align: center; } .c-live { width: 11%; color: var(--ld-live); }
.c-live.on { font-weight: 600; } .c-x { width: 24px; text-align: center; }
.pj-in { width: 100%; box-sizing: border-box; height: 24px; border: 1px solid transparent; border-radius: 3px; background: transparent; color: var(--ld-tx); padding: 0 5px; font: inherit; font-size: 12px; outline: none; }
.pj-in:hover:not([readonly]) { border-color: var(--ld-ln); }
.pj-in:focus { border-color: var(--ld-sel); background: var(--ld-card); }
.x { border: 0; background: none; color: var(--ld-mu); cursor: pointer; font-size: 14px; }
.x:hover { color: var(--ld-bad); }
.lnk { border: 0; background: none; color: var(--ld-sel); cursor: pointer; font: inherit; font-size: 11.5px; margin-left: 10px; }
.add { margin-top: 6px; }
.pj-err { color: var(--ld-bad); padding: 3px 2px; }
.small { font-size: 11.5px; }
.tip { margin-left: 8px; }
</style>
