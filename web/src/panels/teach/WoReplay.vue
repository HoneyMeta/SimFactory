<template>
  <el-dialog :model-value="true" :title="title" width="1020px" append-to-body draggable class="wo-replay" data-k="wo-replay-dlg" @close="emit('close')">
    <div v-if="!rp" class="vp-empty">{{ $t('workOrder.loading') }}</div>
    <div v-else class="rp">
      <div class="rp-left">
        <div class="vp-row sp rp-head">
          <span><b>{{ rp.run.username }}</b> · {{ $t('workOrder.attemptN', [rp.run.attempt]) }} · {{ rp.run.mode === 'exam' ? $t('workOrder.examMode') : $t('workOrder.practiceMode') }}</span>
          <span v-if="rp.run.score !== null && rp.run.score !== undefined" class="vp-score" :class="rp.run.score >= 60 ? 'vp-pass' : 'vp-fail'">{{ rp.run.score }}<small> / 100</small></span>
        </div>
        <div v-if="mapCell" class="rp-map"><TopView :cell="mapCell" :hl="hl" /></div>
        <div v-if="rp.answer" class="vp-small answer" data-k="wo-replay-answer">{{ $t('workOrder.answer', [rp.answer.target, cause(rp.answer.cause)]) }}<template v-if="rp.answer.title"> · {{ rp.answer.title }}</template></div>
        <div v-if="rp.result" class="vp-small res">
          <span v-for="d in rp.result.details || []" :key="d.key" class="chip" :class="d.got >= d.weight - 1e-6 ? 'good' : 'bad'">{{ d.label }} {{ fmtNum(d.got) }}/{{ fmtNum(d.weight) }}</span>
          <div v-for="v in rp.result.vetoes || []" :key="v" class="vp-fail">{{ v }}</div>
        </div>
      </div>
      <div class="rp-right">
        <div class="vp-row sp"><b>{{ $t('workOrder.timeline') }}</b>
          <span class="vp-row"><el-button size="small" :disabled="cur <= 0" @click="go(cur - 1)">‹</el-button>
            <el-button size="small" :type="playing ? 'warning' : 'primary'" plain data-k="wo-replay-play" @click="toggle">{{ playing ? $t('workOrder.pause') : $t('workOrder.play') }}</el-button>
            <el-button size="small" :disabled="cur >= rp.steps.length - 1" @click="go(cur + 1)">›</el-button></span></div>
        <div class="steps" data-k="wo-replay-steps">
          <div v-for="(s, i) in rp.steps" :key="i" class="rstep" :class="{ cur: i === cur, bad: s.ok === false || s.vetoes?.length }" :data-kind="s.kind" @click="go(Number(i))">
            <span class="mono vp-muted t">{{ fmtT(s.t) }}</span><span>{{ text(s) }}</span></div>
        </div>
        <template v-if="rp.path">
          <div class="lbl"><b>{{ $t('workOrder.standardPath') }}</b></div>
          <ol class="path" data-k="wo-replay-path"><li v-for="(p, i) in rp.path" :key="i" class="vp-small">{{ pathText(p, cause, action) }}</li></ol>
        </template>
      </div>
    </div>
  </el-dialog>
</template>

<script setup lang="ts">
import { $t } from '../../i18n';
import { computed, onBeforeUnmount, ref } from 'vue';
import { get } from '../../api';
import TopView from '../cell/TopView.vue';
import { fmtNum } from './util';
import { compOf, evText, pathText } from './wo';

/** Path replay of one work-order run: the event timeline next to the cell's top view; the target of the selected step is highlighted. */
const props = defineProps<{ rid: number }>();
const emit = defineEmits<{ (e: 'close'): void }>();
const rp = ref<any>(null);
const cur = ref(0);
const playing = ref(false);
let timer: any = null;

const title = computed(() => (rp.value ? $t('workOrder.replayTitle', [rp.value.wo?.title || '']) : $t('workOrder.replay')));
const cause = (id: string) => rp.value?.causes?.[id] || id;
const action = (id: string) => rp.value?.actions?.[id] || id;
const text = (s: any) => evText(s, cause, action);
/** The cell's top view without the circuit block (a circuit work order's cell is only that grey block: then no map). */
const mapCell = computed(() => {
  const c = rp.value?.cell;
  const comps = (c?.components || []).filter((x: any) => x.type !== 'circuit');
  return comps.length ? { ...c, components: comps } : null;
});
const hl = computed(() => {
  const s = rp.value?.steps?.[cur.value];
  const c = s ? compOf(s.target || '', rp.value.io || []) : '';
  return c ? [c] : [];
});
const fmtT = (t: number) => `${String(Math.floor((t || 0) / 60)).padStart(2, '0')}:${String(Math.floor((t || 0) % 60)).padStart(2, '0')}`;
function go(i: number) { cur.value = Math.max(0, Math.min((rp.value?.steps?.length || 1) - 1, i)); }
function toggle() {
  playing.value = !playing.value;
  clearInterval(timer);
  if (!playing.value) return;
  if (cur.value >= rp.value.steps.length - 1) cur.value = 0;
  timer = setInterval(() => { if (cur.value >= rp.value.steps.length - 1) { playing.value = false; clearInterval(timer); } else cur.value++; }, 1200);
}
onBeforeUnmount(() => clearInterval(timer));
get(`/api/teach/wo/runs/${props.rid}/replay`).then((r: any) => { rp.value = r; }).catch(() => emit('close'));
</script>

<style scoped>
.rp { display: flex; gap: 14px; min-height: 420px; }
.rp-left { flex: 1.3; min-width: 0; display: flex; flex-direction: column; gap: 8px; }
.rp-right { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 6px; }
.rp-map { height: 300px; }
.steps { max-height: 260px; overflow: auto; border: 1px solid var(--el-border-color-lighter); border-radius: 6px; }
.rstep { display: flex; gap: 8px; padding: 4px 8px; font-size: 12px; cursor: pointer; border-bottom: 1px solid var(--el-border-color-extra-light); }
.rstep.cur { background: color-mix(in srgb, var(--el-color-primary) 12%, transparent); }
.rstep.bad span:last-child { color: var(--el-color-danger); }
.rstep .t { flex: none; width: 42px; }
.path { margin: 0; padding-left: 20px; max-height: 160px; overflow: auto; }
.answer { padding: 6px 8px; background: var(--el-fill-color-light); border-radius: 4px; }
.res .chip { display: inline-block; margin: 2px 4px 2px 0; padding: 1px 6px; border-radius: 8px; border: 1px solid var(--el-border-color); }
.res .chip.good { border-color: var(--el-color-success); color: var(--el-color-success); } .res .chip.bad { border-color: var(--el-color-danger); color: var(--el-color-danger); }
.mono { font-family: Consolas, monospace; }
.lbl { margin-top: 6px; }
</style>
