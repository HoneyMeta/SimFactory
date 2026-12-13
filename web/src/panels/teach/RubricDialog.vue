<template>
  <el-dialog :model-value="modelValue" :title="$t('rubric.title', [title || ''])" width="640px" append-to-body destroy-on-close data-k="rub-dialog"
             @update:model-value="emit('update:modelValue', $event)" @open="load">
    <el-tabs v-model="tab">
      <el-tab-pane :label="$t('rubric.weights')" name="w">
        <div v-if="loading" class="vp-empty">…</div>
        <div v-else-if="!rows.length" class="vp-empty" data-k="rub-empty">{{ $t('rubric.none') }}</div>
        <template v-else>
          <div class="vp-small vp-muted trb-hint">{{ $t('rubric.hint') }}</div>
          <table class="trb-t" data-k="rub-table">
            <thead><tr><th>{{ $t('rubric.item') }}</th><th class="n">{{ $t('rubric.default') }}</th><th class="n">{{ $t('rubric.weight') }}</th><th class="n">{{ $t('rubric.share') }}</th></tr></thead>
            <tbody>
              <tr v-for="r in rows" :key="r.key" :data-key="r.key" :class="{ trbChanged: changed(r) }">
                <td>{{ r.label }}</td>
                <td class="n mono vp-muted">{{ fmtNum(r.weight0) }}</td>
                <td class="n"><el-input-number v-model="r.weight" size="small" :min="0" :max="1000" :step="5" :precision="1" controls-position="right" style="width: 110px" /></td>
                <td class="n mono">{{ total > 0 ? Math.round((r.weight || 0) / total * 100) + '%' : '—' }}</td>
              </tr>
            </tbody>
            <tfoot><tr><td>{{ $t('rubric.total') }}</td><td class="n mono vp-muted">{{ fmtNum(info?.total0) }}</td><td class="n mono" data-k="rub-total"><b>{{ fmtNum(total) }}</b></td><td class="n mono">100%</td></tr></tfoot>
          </table>
          <div class="vp-small trb-note">{{ $t('rubric.note', [info?.submissions ?? 0]) }}</div>
          <el-input v-model="reason" size="small" :placeholder="$t('rubric.reasonPh')" maxlength="200" data-k="rub-reason" class="trb-reason" />
        </template>
      </el-tab-pane>
      <el-tab-pane :label="$t('rubric.audit', [audit.length])" name="a">
        <div v-if="!audit.length" class="vp-empty">{{ $t('rubric.noAudit') }}</div>
        <div v-else class="trb-audit" data-k="rub-audit">
          <div v-for="e in audit" :key="e.id" class="trb-a" :data-kind="e.kind">
            <div class="vp-row sp"><span><b>{{ kindText(e.kind) }}</b> <span v-if="e.username">· {{ e.name }}</span></span>
              <span class="vp-small vp-muted mono">{{ e.at }} · {{ e.by_name }}</span></div>
            <div class="vp-small">
              <span v-if="e.kind === 'rubric'">{{ weightsText(e.data) }}</span>
              <span v-else class="mono">{{ e.old === null || e.old === undefined ? '—' : fmtNum(e.old) }} → {{ e.new === null || e.new === undefined ? '—' : fmtNum(e.new) }}</span>
              <span v-if="e.kind === 'regrade' && e.data && e.data.final_new !== e.new" class="vp-muted"> {{ $t('rubric.keptOverride') }}</span>
              <span v-if="e.reason" class="vp-muted"> · {{ e.reason }}</span></div>
          </div>
        </div>
      </el-tab-pane>
    </el-tabs>
    <template #footer>
      <template v-if="tab === 'w' && rows.length">
        <el-button size="small" :disabled="!rows.some(changed)" data-k="rub-defaults" @click="defaults">{{ $t('rubric.defaults') }}</el-button>
        <el-button size="small" @click="emit('update:modelValue', false)">{{ $t('common.cancel') }}</el-button>
        <el-button size="small" type="primary" :loading="saving" :disabled="!dirty" data-k="rub-save" @click="save">{{ $t('rubric.save') }}</el-button>
      </template>
      <el-button v-else size="small" @click="emit('update:modelValue', false)">{{ $t('common.close') }}</el-button>
    </template>
  </el-dialog>
</template>

<script setup lang="ts">
/** 7.0 T3: adjust the scoring weights of one task (already-scored submissions are regraded) and see the score-change log. */
import { $t } from '../../i18n';
import { ElMessage } from 'element-plus';
import { computed, ref } from 'vue';
import { get, put } from '../../api';
import { fmtNum } from './util';

const props = defineProps<{ modelValue: boolean; aid: number | null; title?: string }>();
const emit = defineEmits<{ (e: 'update:modelValue', v: boolean): void; (e: 'saved'): void }>();

const tab = ref('w');
const loading = ref(false);
const saving = ref(false);
const info = ref<any>(null);
const rows = ref<any[]>([]);
const saved = ref<Record<string, number>>({});
const audit = ref<any[]>([]);
const reason = ref('');

const total = computed(() => rows.value.reduce((s, r) => s + (Number(r.weight) || 0), 0));
const dirty = computed(() => rows.value.some((r) => Math.abs((Number(r.weight) || 0) - saved.value[r.key]) > 1e-9));
const changed = (r: any) => Math.abs((Number(r.weight) || 0) - r.weight0) > 1e-9;

async function load() {
  if (!props.aid) return;
  loading.value = true;
  tab.value = 'w';
  reason.value = '';
  try {
    const [r, a] = await Promise.all([get(`/api/teach/assignments/${props.aid}/rubric`), get(`/api/teach/assignments/${props.aid}/audit`)]);
    info.value = r;
    rows.value = (r.rules || []).map((x: any) => ({ ...x }));
    saved.value = Object.fromEntries(rows.value.map((x) => [x.key, x.weight]));
    audit.value = a || [];
  } finally { loading.value = false; }
}
function defaults() { for (const r of rows.value) r.weight = r.weight0; }
async function save() {
  if (total.value <= 0) { ElMessage.warning($t('rubric.zero')); return; }
  if (!reason.value.trim()) { ElMessage.warning($t('rubric.needReason')); return; }
  const custom = rows.value.some(changed);
  saving.value = true;
  try {
    const w = custom ? Object.fromEntries(rows.value.map((r) => [r.key, Number(r.weight) || 0])) : null;
    const r = await put(`/api/teach/assignments/${props.aid}/rubric`, { weights: w, reason: reason.value.trim() });
    ElMessage.success($t('rubric.saved', [r.regraded, r.changed, r.students]));
    emit('saved');
    await load();
    tab.value = 'a';
  } finally { saving.value = false; }
}
const KIND: Record<string, string> = { override: 'kOverride', restore: 'kRestore', grade: 'kGrade', regrade: 'kRegrade', rubric: 'kRubric' };
function kindText(k: string) { return KIND[k] ? $t('rubric.' + KIND[k]) : k; }
function weightsText(d: any) {
  const nw = d?.new;
  if (!nw) return $t('rubric.backToDefault');
  const lab = Object.fromEntries(rows.value.map((r) => [r.key, r.label]));
  return Object.entries(nw).map(([k, v]) => `${lab[k] || d.labels?.[k] || k} ${fmtNum(v as number)}`).join($t('common.k360'));
}
</script>

<style scoped>
.trb-hint { margin-bottom: 6px; }
.trb-t { width: 100%; border-collapse: collapse; font-size: 13px; }
.trb-t th, .trb-t td { padding: 4px 6px; border-bottom: 1px solid var(--vp-border, #e5e7eb); text-align: left; }
.trb-t th { font-weight: 600; color: var(--vp-muted, #6b7280); font-size: 12px; }
.trb-t .n { text-align: right; }
.trb-t tfoot td { border-bottom: none; font-weight: 600; }
.trb-t tr.trbChanged td:first-child { color: var(--el-color-primary); font-weight: 600; }
.trb-note { margin: 8px 0 6px; color: var(--el-color-warning-dark-2, #b45309); }
.trb-reason { margin-top: 2px; }
.trb-audit { max-height: 360px; overflow: auto; }
.trb-a { padding: 6px 2px; border-bottom: 1px dashed var(--vp-border, #e5e7eb); }
</style>
