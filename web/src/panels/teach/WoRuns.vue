<template>
  <div class="vp-card wo-runs" data-k="wo-runs">
    <div class="vp-row sp"><b>{{ $t('workOrder.classRuns', [data?.wo?.title || '']) }}</b>
      <span class="vp-small vp-muted">{{ $t('workOrder.classRunsHint') }}</span></div>
    <div v-if="!data" class="vp-small vp-muted">{{ $t('workOrder.loading') }}</div>
    <table v-else class="vp-tbl" style="margin-top: 6px">
      <tr><th>{{ $t('workOrder.colStudent') }}</th><th>{{ $t('workOrder.colStep') }}</th><th>{{ $t('workOrder.colDiagnosis') }}</th><th>{{ $t('workOrder.colFixed') }}</th>
        <th>{{ $t('workOrder.colSafety') }}</th><th>{{ $t('workOrder.colMinutes') }}</th><th>{{ $t('workOrder.colScore') }}</th><th></th></tr>
      <tr v-for="r in data.rows" :key="r.username" :data-user="r.username" :class="{ none: r.status === 'none' }">
        <td>{{ nameOf ? nameOf(r.username) : r.username }} <span class="vp-muted">{{ r.username }}</span></td>
        <td><el-tag v-if="r.status !== 'none'" size="small" :type="r.status === 'submitted' ? 'success' : r.status === 'abandoned' ? 'info' : 'warning'" effect="plain">{{ stepLabel(r) }}</el-tag>
          <span v-else class="vp-muted">{{ $t('workOrder.notStarted') }}</span></td>
        <td>{{ r.status === 'none' ? '' : r.diagnosed ? '✓' : r.diagnoses ? $t('workOrder.triesN', [r.diagnoses]) : '—' }}</td>
        <td>{{ r.status === 'none' ? '' : r.fixed ? '✓' : '—' }}</td>
        <td :class="{ 'vp-fail': r.vetoes?.length }">{{ r.vetoes?.length ? '★ ' + r.vetoes.length : r.status === 'none' ? '' : '✓' }}</td>
        <td class="mono">{{ r.minutes ?? '' }}</td>
        <td class="mono"><b>{{ r.score ?? '' }}</b></td>
        <td><el-button v-if="r.run" size="small" text type="primary" data-k="wo-runs-replay" @click="rid = r.run">{{ $t('workOrder.replay') }}</el-button></td>
      </tr>
    </table>
    <WoReplay v-if="rid" :rid="rid" @close="rid = 0" />
  </div>
</template>

<script setup lang="ts">
import { $t } from '../../i18n';
import { onBeforeUnmount, ref, watch } from 'vue';
import { get } from '../../api';
import { poll } from './util';
import WoReplay from './WoReplay.vue';

/** Teacher console: the latest work-order run of every student (step reached, diagnosis tries, fix, safety vetoes, time, score) + replay. */
const props = defineProps<{ aid: number; nameOf?: (u: string) => string }>();
const data = ref<any>(null);
const rid = ref(0);
const STEP: Record<string, string> = { investigate: $t('workOrder.stInvestigate'), diagnose: $t('workOrder.stDiagnose'), loto: $t('workOrder.stLoto'),
  fix: $t('workOrder.stRepair'), test: $t('workOrder.stTest'), record: $t('workOrder.stRecord'), submitted: $t('workOrder.stSubmitted') };
const stepLabel = (r: any) => (r.status === 'abandoned' ? $t('workOrder.abandoned') : STEP[r.step] || r.step);
async function load() { data.value = await get(`/api/teach/assignments/${props.aid}/wo/runs`, true).catch(() => data.value); }
watch(() => props.aid, () => { data.value = null; load(); }, { immediate: true });
const stop = poll(load, 5000);
onBeforeUnmount(() => stop?.());
</script>

<style scoped>
.wo-runs { margin-bottom: 10px; }
tr.none td { opacity: .6; }
.mono { font-family: Consolas, monospace; }
</style>
