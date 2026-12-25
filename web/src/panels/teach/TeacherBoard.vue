<template>
  <div class="vp-card tb" data-k="class-board">
    <div class="vp-row tb-head">
      <b>{{ $t('classBoard.title') }}</b>
      <el-select v-if="classes.length > 1" v-model="cid" size="small" style="width: 200px" data-k="cb-class">
        <el-option v-for="c in classes" :key="c.id" :value="c.id" :label="c.name" />
      </el-select>
      <span v-else class="vp-muted">{{ data?.class?.name || '' }}</span>
      <span v-if="data" class="tb-cnt" data-k="cb-counts">
        <span><span class="vp-dot" style="background: #16a34a" /> {{ $t('classBoard.online') }} {{ data.counts.online }}</span>
        <span class="tb-bad"><span class="vp-dot" style="background: #dc2626" /> {{ $t('classBoard.stuck') }} {{ data.counts.stuck }}</span>
        <span><span class="vp-dot" style="background: #2563eb" /> {{ $t('classBoard.done') }} {{ data.counts.done }}</span>
        <span class="vp-muted">{{ $t('classBoard.offline') }} {{ data.counts.idle }}</span>
      </span>
      <span class="vp-grow" />
      <el-radio-group v-model="filter" size="small" data-k="cb-filter">
        <el-radio-button value="all">{{ $t('classBoard.all') }}</el-radio-button>
        <el-radio-button value="stuck">{{ $t('classBoard.stuck') }}</el-radio-button>
        <el-radio-button value="online">{{ $t('classBoard.online') }}</el-radio-button>
        <el-radio-button value="idle">{{ $t('classBoard.offline') }}</el-radio-button>
      </el-radio-group>
      <span class="vp-small vp-muted">{{ $t('classBoard.stuckAfter') }}</span>
      <el-select v-model="stuckMin" size="small" style="width: 92px" data-k="cb-stuck-min">
        <el-option v-for="m in [5, 10, 15, 20, 30]" :key="m" :value="m" :label="$t('classBoard.minutesN', [m])" />
      </el-select>
      <span class="vp-small vp-muted" data-k="cb-time">{{ at ? $t('classBoard.refreshed', [at]) : '' }}</span>
    </div>
    <div class="vp-small vp-muted" style="margin: 2px 0 8px">{{ $t('classBoard.hint') }}</div>
    <div v-if="err" class="vp-small vp-fail">{{ err }}</div>
    <div v-else-if="!data" class="vp-small vp-muted">{{ $t('classBoard.loading') }}</div>
    <div v-else-if="!data.rows.length" class="vp-empty">{{ $t('classBoard.empty') }}</div>
    <div v-else class="tb-grid">
      <div v-for="r in shown" :key="r.username" class="tb-card" :class="{ stuck: r.stuck, off: !r.online, done: DONE.has(r.step), click: !!r.cur }"
           :data-user="r.username" :data-stuck="r.stuck ? 1 : 0" @click="r.cur && emit('open', { aid: r.cur.aid, username: r.username })">
        <div class="vp-row sp">
          <span class="ell"><span class="vp-dot" :style="{ background: r.online ? '#16a34a' : '#cbd5e1' }" /> <b>{{ r.name }}</b></span>
          <span class="vp-small vp-muted" :title="$t('classBoard.doneOfTip', [r.done, r.total])">{{ $t('classBoard.doneOf', [r.done, r.total]) }}</span>
        </div>
        <div class="vp-small ell tb-task" :title="r.cur?.title || ''">
          <template v-if="r.cur"><span class="tb-kind">{{ kindLabel(r.cur.kind) }}</span>{{ r.cur.title }}</template>
          <span v-else class="vp-muted">{{ $t('classBoard.notStarted') }}</span>
        </div>
        <div v-if="r.cur" class="vp-row tb-step">
          <el-tag size="small" effect="plain" :type="r.stuck ? 'danger' : DONE.has(r.step) ? 'success' : 'info'" data-k="cb-step">{{ r.step_label || stepLabel(r.step) }}</el-tag>
          <span v-if="r.step_min != null && !DONE.has(r.step)" class="vp-small mono" data-k="cb-step-min">{{ $t('classBoard.stepMin', [fmtMin(r.step_min)]) }}</span>
          <span v-if="r.total_min != null" class="vp-small vp-muted mono">{{ $t('classBoard.totalMin', [fmtMin(r.total_min)]) }}</span>
          <span class="vp-grow" />
          <span v-if="r.score != null" class="vp-small mono"><b>{{ Math.round(r.score) }}</b></span>
        </div>
        <div v-if="r.stuck || r.faults || r.circuit" class="vp-small tb-why">
          <span v-for="w in r.why" :key="w" class="tb-reason" data-k="cb-why">{{ whyLabel(w) }}</span>
          <span v-if="r.faults && !r.why.includes('fault')" class="tb-flt">{{ $t('classBoard.faultsN', [r.faults]) }}</span>
          <span v-if="r.circuit" class="tb-ckt">{{ r.circuit.on ? $t('classBoard.circuitOn') : $t('classBoard.circuitOff') }}{{ r.circuit.locked ? ' · ' + $t('classBoard.locked') : '' }}</span>
          <div v-if="r.detail" class="vp-muted ell" :title="r.detail">{{ r.detail }}</div>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { $t } from '../../i18n';
import { computed, onBeforeUnmount, ref, watch } from 'vue';
import { get } from '../../api';
import { poll, stuStateLabel } from './util';

/** 7.0 T1 class board: every student of a class on one screen, what they are on, which step, how long, and who is stuck (why).
 *  Refreshes every 3 s (acceptance: 40 students, < 5 s). Click a card to open that student in the task view (screen, faults, review). */
const props = defineProps<{ classId: number | null; classes: { id: number; name: string }[] }>();
const emit = defineEmits<{ (e: 'open', v: { aid: number; username: string }): void; (e: 'cls', v: number | null): void }>();
const cid = ref<number | null>(props.classId);
watch(() => props.classId, (v) => { if (v) cid.value = v; });
const data = ref<any>(null);
const err = ref('');
const at = ref('');
const filter = ref<'all' | 'stuck' | 'online' | 'idle'>('all');
const stuckMin = ref(Number(localStorage.getItem('vf_board_stuck_min')) || 10);
const DONE = new Set(['full_score', 'submitted', 'graded', 'wo_submitted', 'exam_submitted']);
const WO: Record<string, string> = { wo_investigate: 'workOrder.stInvestigate', wo_diagnose: 'workOrder.stDiagnose', wo_loto: 'workOrder.stLoto',
  wo_fix: 'workOrder.stRepair', wo_test: 'workOrder.stTest', wo_record: 'workOrder.stRecord', wo_submitted: 'workOrder.stSubmitted' };
const WHY: Record<string, string> = { alarm: 'classBoard.whyAlarm', fault: 'classBoard.whyFault', veto: 'classBoard.whyVeto',
  retries: 'classBoard.whyRetries', slow: 'classBoard.whySlow' };
const KIND: Record<string, string> = { cell: 'classBoard.kindCell', workorder: 'classBoard.kindWo', exam: 'classBoard.kindExam' };
const stepLabel = (s: string) => (WO[s] ? $t(WO[s]) : s === 'abandoned' ? $t('workOrder.abandoned') : stuStateLabel(s));
const whyLabel = (w: string) => (WHY[w] ? $t(WHY[w]) : w);
const kindLabel = (k: string) => $t(KIND[k] || 'classBoard.kindOther');
const fmtMin = (m: number) => (m < 10 ? m.toFixed(1) : String(Math.round(m)));
const rank = (r: any) => (r.stuck ? 0 : r.online ? 1 : r.cur ? 2 : 3);
const shown = computed(() => (data.value?.rows || [])
  .filter((r: any) => filter.value === 'all' || (filter.value === 'stuck' ? r.stuck : filter.value === 'online' ? r.online : !r.online))
  .slice().sort((a: any, b: any) => rank(a) - rank(b) || (b.step_min || 0) - (a.step_min || 0) || String(a.name).localeCompare(String(b.name))));

async function load() {
  if (!cid.value) return;
  try {
    data.value = await get(`/api/teach/classes/${cid.value}/board?stuck_min=${stuckMin.value}`, true);
    err.value = '';
    at.value = new Date().toTimeString().slice(0, 8);
  } catch (e: any) { err.value = e?.message || String(e); }
}
watch(cid, (v) => { data.value = null; emit('cls', v); load(); });
watch(stuckMin, (v) => { localStorage.setItem('vf_board_stuck_min', String(v)); load(); });
const stop = poll(load, 3000);
onBeforeUnmount(() => stop?.());
</script>

<style scoped>
.tb-head { gap: 10px; flex-wrap: wrap; }
.tb-cnt { display: inline-flex; gap: 12px; font-size: 13px; }
.tb-bad { color: #b91c1c; font-weight: 600; }
.tb-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(200px, 1fr)); gap: 8px; }
.tb-card { border: 1px solid var(--hm-border); border-radius: 10px; padding: 11px 12px; background: var(--hm-surface); box-shadow: var(--hm-e1); transition: border-color var(--hm-dur-1), box-shadow var(--hm-dur-2); min-height: 74px; }
.tb-card.click { cursor: pointer; }
.tb-card.click:hover { border-color: #b9cfee; box-shadow: var(--hm-e2); }
.tb-card.stuck { border-color: #f87171; background: #fef2f2; }
.tb-card.off { background: transparent; box-shadow: none; border-style: dashed; }
.tb-card.done { border-color: #bbf7d0; }
.tb-task { margin: 4px 0; }
.tb-kind { display: inline-block; font-size: 11px; color: #475569; background: #f1f5f9; border-radius: 3px; padding: 0 4px; margin-right: 4px; }
.tb-step { gap: 6px; }
.tb-why { margin-top: 4px; display: flex; flex-wrap: wrap; gap: 4px; }
.tb-why > div { flex-basis: 100%; }
.tb-reason { color: #b91c1c; background: #fee2e2; border-radius: 3px; padding: 0 4px; }
.tb-flt { color: #92400e; background: #fef3c7; border-radius: 3px; padding: 0 4px; }
.tb-ckt { color: #334155; background: #e2e8f0; border-radius: 3px; padding: 0 4px; }
.ell { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.mono { font-family: var(--hm-font-mono); }
</style>
