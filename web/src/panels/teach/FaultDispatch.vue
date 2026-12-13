<template>
  <div class="tfd" data-k="fault-dispatch">
    <el-radio-group v-if="user" v-model="scope" size="small" class="tfd-scope" data-k="fd-scope">
      <el-radio-button value="one">{{ $t('classCtl.toOne', [userName || user]) }}</el-radio-button>
      <el-radio-button value="all">{{ $t('classCtl.toAll', [menu?.students ?? '…']) }}</el-radio-button>
    </el-radio-group>
    <div class="vp-small vp-muted tfd-hint">{{ scope === 'one' ? $t('classCtl.oneHint') : $t('classCtl.allHint') }}</div>
    <div v-if="err" class="vp-small vp-fail">{{ err }}</div>
    <div v-else-if="!menu" class="vp-small vp-muted">{{ $t('common.loading') }}</div>
    <template v-else>
      <div v-if="scope === 'one' && menu.sandbox === 'none'" class="vp-small tfd-warn" data-k="fd-no-sandbox">{{ $t('classCtl.noSandbox') }}</div>
      <!-- Numbered fault switches (netlist fault points), used like the numbered switches on a wiring test bench -->
      <div v-if="menu.points.length" class="tfd-sec">
        <div class="vp-row sp"><b>{{ $t('classCtl.switches') }}</b><span class="vp-small vp-muted">{{ scope === 'one' ? $t('classCtl.switchesOne') : $t('classCtl.switchesAll') }}</span></div>
        <div class="tfd-sw" data-k="fd-switches">
          <button v-for="p in menu.points" :key="key(p)" type="button" class="tfd-k" :class="{ on: scope === 'one' && isOn(p), part: scope === 'all' && cnt(p) > 0 }"
                  :title="p.label" :data-no="p.no" :disabled="!!busy" @click="toggle(p)">
            <span class="tfd-no">{{ p.no }}</span>
            <span v-if="scope === 'all' && cnt(p)" class="tfd-n">{{ cnt(p) }}</span>
          </button>
        </div>
        <div class="tfd-legend vp-small">
          <div v-for="p in menu.points" :key="'l' + key(p)" class="tfd-li" :class="{ on: scope === 'one' && isOn(p) }"><b>{{ p.no }}</b><span>{{ p.symptom }}</span></div>
        </div>
      </div>
      <!-- Scene fault list -->
      <div v-if="menu.faults.length" class="tfd-sec">
        <b>{{ menu.points.length ? $t('classCtl.otherFaults') : $t('classCtl.faults') }}</b>
        <div v-for="f in menu.faults" :key="key(f)" class="vp-row sp vp-card tfd-f" :data-kind="f.kind" :data-comp="f.comp || ''">
          <span>{{ f.label }}<span v-if="scope === 'all' && cnt(f)" class="vp-muted vp-small"> · {{ $t('classCtl.haveN', [cnt(f)]) }}</span>
            <el-tag v-if="scope === 'one' && isOn(f)" size="small" type="danger" effect="plain" style="margin-left: 4px">{{ $t('classCtl.active') }}</el-tag></span>
          <el-button v-if="scope === 'one' && isOn(f)" size="small" :loading="busy === key(f)" @click="clear(f)">{{ $t('classCtl.clearOne') }}</el-button>
          <el-button v-else size="small" type="danger" plain :loading="busy === key(f)" @click="send(f)">{{ scope === 'one' ? $t('common.inject') : $t('classCtl.sendAll') }}</el-button>
        </div>
      </div>
      <div v-if="!menu.points.length && !menu.faults.length" class="vp-small vp-muted">{{ $t('teacherConsole.noInjectableFailuresConfiguredFor') }}</div>
      <div class="vp-row tfd-act">
        <el-button v-if="scope === 'all' && pool.length > 1" size="small" type="warning" plain :loading="busy === 'vary'" data-k="fd-vary" :title="$t('classCtl.varyTip')" @click="vary">
          <el-icon><Share /></el-icon>{{ $t('classCtl.vary') }}</el-button>
        <el-button size="small" :loading="busy === 'clear'" data-k="fd-clear" @click="clear(null)">{{ scope === 'one' ? $t('classCtl.clearStudent') : $t('classCtl.clearAll') }}</el-button>
        <span v-if="scope === 'one' && menu.queued?.length" class="vp-small vp-muted">{{ $t('classCtl.queuedN', [menu.queued.length]) }}</span>
        <span v-if="scope === 'all' && menu.queued" class="vp-small vp-muted">{{ $t('classCtl.queuedAll', [menu.queued]) }}</span>
      </div>
      <div v-if="result" class="tfd-res vp-small" data-k="fd-result">
        <div>
          <b>{{ $t('classCtl.resApplied', [result.applied.length]) }}</b>
          <template v-if="result.queued.length"> · {{ $t('classCtl.resQueued', [result.queued.length]) }}</template>
          <template v-if="result.already.length"> · {{ $t('classCtl.resAlready', [result.already.length]) }}</template>
          <template v-if="result.failed.length"> · <span class="vp-fail">{{ $t('classCtl.resFailed', [result.failed.length]) }}</span></template>
        </div>
        <div v-for="f in result.failed.slice(0, 3)" :key="'e' + f.username" class="vp-fail">{{ nameOf(f.username) }}: {{ f.error }}</div>
        <template v-if="result.vary">
          <div class="vp-muted" style="margin-top: 4px">{{ $t('classCtl.varyPlan') }}</div>
          <div class="tfd-plan" data-k="fd-plan">
            <div v-for="x in planRows" :key="x.username" class="ell"><span class="tfd-who">{{ nameOf(x.username) }}</span>{{ x.label }}<span v-if="x.q" class="vp-muted"> · {{ $t('classCtl.queuedShort') }}</span></div>
          </div>
        </template>
      </div>
    </template>
  </div>
</template>

<script setup lang="ts">
import { $t } from '../../i18n';
import { ElMessage, ElMessageBox } from 'element-plus';
import { computed, onBeforeUnmount, ref, watch } from 'vue';
import { get, post } from '../../api';
import { poll } from './util';

/** 7.0 T5 remote faults: give one student or the whole class a fault, or a different one each (seeded by assignment + round + student).
 *  Numbered fault switches come from the circuit netlist's fault points (like the switch panel of a wiring test bench).
 *  Server: vfactory/teach/classctl.py. Faults reach running sandboxes at once; students who have not opened theirs get them on entry. */
const props = defineProps<{ aid: number; user?: string; userName?: string; nameOf?: (u: string) => string }>();
const emit = defineEmits<{ (e: 'changed'): void }>();
const scope = ref<'one' | 'all'>(props.user ? 'one' : 'all');
const menu = ref<any>(null);
const err = ref('');
const busy = ref('');
const result = ref<any>(null);
const key = (f: any) => `${f.comp || ''}|${f.kind}`;
const nameOf = (u: string) => props.nameOf?.(u) || u;
const isOn = (f: any) => Array.isArray(menu.value?.active) && menu.value.active.some((a: any) => a.kind === f.kind && (a.comp || '') === (f.comp || ''));
const cnt = (f: any) => (Array.isArray(menu.value?.active) ? 0 : Number(menu.value?.active?.[key(f)] || 0));
const pool = computed(() => (menu.value?.points?.length ? menu.value.points : menu.value?.faults || []));
const planRows = computed(() => [...(result.value?.applied || []), ...(result.value?.already || []), ...(result.value?.queued || []).map((x: any) => ({ ...x, q: true }))]
  .sort((a: any, b: any) => nameOf(a.username).localeCompare(nameOf(b.username))));
const target = () => (scope.value === 'one' && props.user ? [props.user] : undefined);

async function load() {
  try {
    menu.value = await get(`/api/teach/assignments/${props.aid}/faults/menu${scope.value === 'one' && props.user ? '?user=' + encodeURIComponent(props.user) : ''}`, true);
    err.value = '';
  } catch (e: any) { err.value = e?.message || String(e); }
}
watch(() => [props.aid, props.user, scope.value], () => { menu.value = null; result.value = null; load(); });
watch(() => props.user, (v) => { if (!v) scope.value = 'all'; });
const stop = poll(load, 4000);
onBeforeUnmount(() => stop?.());

async function confirmAll(msg: string) {
  if (scope.value !== 'all') return true;
  return ElMessageBox.confirm(msg, $t('classCtl.sendFaults'), { type: 'warning' }).then(() => true).catch(() => false);
}
async function run(tag: string, body: any, vary = false) {
  busy.value = tag;
  try {
    const r = await post(`/api/teach/assignments/${props.aid}/faults/dispatch`, { ...body, users: target() });
    result.value = { ...r, vary };
    if (scope.value === 'one') ElMessage.success(r.applied.length ? $t('classCtl.injectedOne', [nameOf(props.user || '')]) : r.queued.length ? $t('classCtl.queuedOne') : $t('classCtl.alreadyOne'));
    emit('changed');
    await load();
  } finally { busy.value = ''; }
}
async function send(f: any) {
  if (!(await confirmAll($t('classCtl.confirmAll', [f.label, menu.value?.students ?? 0])))) return;
  await run(key(f), f.no !== undefined ? { point: f.no, comp: f.comp } : { comp: f.comp, kind: f.kind });
}
async function vary() {
  if (!(await confirmAll($t('classCtl.confirmVary', [menu.value?.students ?? 0, pool.value.length])))) return;
  await run('vary', { vary: true, pool: pool.value.map((f: any) => ({ comp: f.comp, kind: f.kind })) }, true);
}
async function clear(f: any | null) {
  if (scope.value === 'all' && !(await ElMessageBox.confirm(f ? $t('classCtl.confirmClearOne', [f.label]) : $t('classCtl.confirmClearAll'), $t('classCtl.clearAll'), { type: 'warning' }).then(() => true).catch(() => false))) return;
  busy.value = f ? key(f) : 'clear';
  try {
    await post(`/api/teach/assignments/${props.aid}/faults/clear`, { users: target(), ...(f ? { comp: f.comp, kind: f.kind } : {}) });
    ElMessage.success($t('teacherConsole.cleared'));
    result.value = null;
    emit('changed');
    await load();
  } finally { busy.value = ''; }
}
/** Switch button: one student = toggle on / off; whole class = send this one to everybody. */
async function toggle(p: any) {
  if (scope.value === 'one' && isOn(p)) await clear(p);
  else await send(p);
}
</script>

<style scoped>
.tfd-scope { margin-bottom: 6px; }
.tfd-hint { margin-bottom: 8px; }
.tfd-warn { color: #92400e; background: #fef3c7; border-radius: 4px; padding: 4px 8px; margin-bottom: 8px; }
.tfd-sec { margin-bottom: 10px; }
.tfd-sw { display: flex; flex-wrap: wrap; gap: 6px; margin: 6px 0; }
.tfd-k { position: relative; width: 40px; height: 40px; border-radius: 6px; border: 2px solid #94a3b8; background: #f8fafc; cursor: pointer; font: 600 15px Consolas, monospace; color: #334155; }
.tfd-k:hover:not(:disabled) { border-color: #2563eb; }
.tfd-k.on { background: #dc2626; border-color: #991b1b; color: #fff; box-shadow: inset 0 -3px 0 rgba(0, 0, 0, .25); }
.tfd-k.part { border-color: #f59e0b; background: #fffbeb; }
.tfd-k:disabled { opacity: .6; cursor: wait; }
.tfd-n { position: absolute; top: -7px; right: -7px; min-width: 16px; height: 16px; border-radius: 8px; background: #f59e0b; color: #fff; font-size: 10px; line-height: 16px; padding: 0 3px; }
.tfd-legend { max-height: 180px; overflow: auto; border: 1px solid #e2e8f0; border-radius: 4px; padding: 4px 6px; }
.tfd-li { display: flex; gap: 6px; padding: 1px 0; }
.tfd-li b { min-width: 18px; text-align: right; font-family: Consolas, monospace; }
.tfd-li.on { color: #b91c1c; }
.tfd-f { margin-top: 4px; }
.tfd-act { margin-top: 10px; flex-wrap: wrap; gap: 6px; }
.tfd-res { margin-top: 8px; border-top: 1px dashed #cbd5e1; padding-top: 6px; }
.tfd-plan { max-height: 200px; overflow: auto; columns: 2; column-gap: 16px; }
.tfd-who { display: inline-block; min-width: 64px; color: #475569; margin-right: 6px; }
.ell { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
</style>
