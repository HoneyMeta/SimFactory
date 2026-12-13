<template>
  <!-- Download preview: compile, compare online / offline per block, hardware checks; then download (warm or cold start, run afterwards). -->
  <el-dialog :model-value="modelValue" :title="$t('plcProject.downloadPreview')" width="720px" append-to-body data-k="dl-dialog" @update:model-value="(v: boolean) => emit('update:modelValue', v)" @open="load">
    <div v-if="busy" class="muted">{{ $t('plcProject.checking') }}</div>
    <template v-else-if="pv">
      <div class="st" :class="pv.ok ? 'ok' : 'bad'" data-k="dl-status">
        {{ pv.ok ? $t('plcProject.readyToDownload') : $t('plcProject.cannotDownload0', [pv.errors?.length || 0]) }}
        <span class="muted small">{{ $t('plcProject.cpuIs0', [STATE_CN[pv.state] || pv.state || '—']) }} · {{ pv.dialect === 'siemens' ? $t('plcProject.dialectSiemens') : $t('plcProject.dialectIec') }}</span>
      </div>
      <div v-for="(e, i) in pv.errors || []" :key="'e' + i" class="ln err">✖ <b v-if="e.block">{{ e.block }}</b> {{ where(e) }}{{ e.msg }}</div>
      <div v-for="(c, i) in pv.hw || []" :key="'h' + i" class="ln" :class="c.level === 'warning' ? 'warn' : 'err'" data-k="dl-hw">{{ c.level === 'warning' ? '⚠' : '✖' }} {{ c.msg }}</div>
      <div v-for="(e, i) in (pv.warnings || []).slice(0, 8)" :key="'w' + i" class="ln warn">⚠ <b v-if="e.block">{{ e.block }}</b> {{ e.msg }}</div>
      <h4>{{ $t('plcProject.compareOnlineOffline') }}</h4>
      <table class="pj-t" data-k="dl-compare">
        <thead><tr><th>{{ $t('common.name') }}</th><th>{{ $t('common.type') }}</th><th>{{ $t('plcProject.status') }}</th></tr></thead>
        <tbody>
          <tr v-for="r in pv.compare || []" :key="r.kind + r.name" :data-status="r.status">
            <td class="mono">{{ r.name }}</td><td>{{ r.kind }}{{ r.number ? ' ' + r.number : '' }}</td>
            <td><span class="cmp" :class="r.status">{{ CMP[r.status] || r.status }}</span></td>
          </tr>
          <tr v-if="pv.hw_same === false"><td>{{ $t('plcProject.deviceConfiguration') }}</td><td>HW</td><td><span class="cmp different">{{ CMP.different }}</span></td></tr>
        </tbody>
      </table>
      <div class="opts">
        <el-radio-group v-model="cold" size="small">
          <el-radio-button :value="false">{{ $t('plcProject.warmDownload') }}</el-radio-button>
          <el-radio-button :value="true">{{ $t('plcProject.coldDownload') }}</el-radio-button>
        </el-radio-group>
        <el-checkbox v-model="run" data-k="dl-run">{{ $t('plcProject.startCpuAfterDownload') }}</el-checkbox>
      </div>
      <p class="muted small">{{ pv.dialect === 'siemens' ? $t('plcProject.warmRestartNoteSiemens') : $t('plcProject.warmRestartNoteIec') }}</p>
    </template>
    <template #footer>
      <el-button @click="emit('update:modelValue', false)">{{ $t('common.cancel') }}</el-button>
      <el-button type="primary" :disabled="busy || !pv?.ok" :loading="P.s.busy === 'download'" data-act="dl-go" @click="go">{{ $t('common.download') }}</el-button>
    </template>
  </el-dialog>
</template>

<script setup lang="ts">
import { $t } from '../../i18n';
import { ref } from 'vue';
import { STATE_CN } from '../plcApi';
import type { Proj } from '../project';

const props = defineProps<{ proj: Proj; modelValue: boolean }>();
const emit = defineEmits<{ (e: 'update:modelValue', v: boolean): void }>();
const P = props.proj;
const busy = ref(false);
const pv = ref<any>(null);
const cold = ref(false);
const run = ref(true);
const CMP: Record<string, string> = { same: $t('plcProject.same'), different: $t('plcProject.different'), offline_only: $t('plcProject.offlineOnly'), online_only: $t('plcProject.onlineOnly') };
const where = (e: any) => (e.line ? $t('plcProject.line0', [e.line]) + ' ' : e.rung !== undefined && e.rung !== null ? $t('common.rung0', [e.rung + 1]) + ' ' : '');
async function load() {
  busy.value = true; pv.value = null;
  try { pv.value = await P.preview(); if (pv.value?.state === 'RUN') run.value = true; } catch (e: any) { pv.value = { ok: false, errors: [{ msg: e?.message || String(e) }] }; } finally { busy.value = false; }
}
async function go() {
  const r = await P.download({ cold: cold.value, run: run.value });
  if (r?.ok) emit('update:modelValue', false);
  else load();
}
</script>

<style scoped>
.st { font-weight: 600; margin-bottom: 6px; display: flex; gap: 10px; align-items: baseline; flex-wrap: wrap; }
.st.ok { color: var(--el-color-success); } .st.bad { color: var(--el-color-danger); }
.ln { font-size: 12px; padding: 2px 0; } .ln.err { color: var(--el-color-danger); } .ln.warn { color: var(--el-color-warning-dark-2, #b88230); }
h4 { margin: 12px 0 4px; font-size: 13px; }
.pj-t { width: 100%; border-collapse: collapse; font-size: 12px; }
.pj-t th { text-align: left; color: var(--el-text-color-secondary); font-weight: 600; padding: 4px 6px; border-bottom: 1px solid var(--el-border-color-lighter); }
.pj-t td { padding: 3px 6px; border-bottom: 1px solid var(--el-border-color-extra-light); }
.cmp { font-size: 11.5px; padding: 0 7px; border-radius: 9px; border: 1px solid var(--el-border-color); }
.cmp.same { color: var(--el-color-success); border-color: var(--el-color-success-light-5); }
.cmp.different, .cmp.offline_only { color: var(--el-color-warning-dark-2, #b88230); border-color: var(--el-color-warning-light-5); }
.cmp.online_only { color: var(--el-color-danger); border-color: var(--el-color-danger-light-5); }
.opts { display: flex; align-items: center; gap: 16px; margin-top: 12px; }
.small { font-size: 12px; } .muted { color: var(--el-text-color-secondary); }
</style>
