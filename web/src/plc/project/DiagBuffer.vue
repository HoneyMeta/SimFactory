<template>
  <!-- Diagnostic buffer: CPU events newest first (runtime errors with block / line, mode changes, memory reset…). -->
  <div class="db" data-k="diag-buffer">
    <div class="db-bar">
      <span class="muted small">{{ $t('plcProject.diagHint') }}</span>
      <span class="grow" />
      <button class="plc-btn" @click="P.loadDiag()">{{ $t('common.refresh') }}</button>
    </div>
    <table class="pj-t">
      <thead><tr><th style="width: 46px">#</th><th style="width: 150px">{{ $t('plcProject.time') }}</th><th style="width: 70px">{{ $t('common.type') }}</th><th>{{ $t('plcProject.event') }}</th><th style="width: 150px">{{ $t('plcProject.where') }}</th></tr></thead>
      <tbody>
        <tr v-for="e in list" :key="e.id" :class="e.kind" :data-kind="e.kind">
          <td class="mono">{{ e.id }}</td>
          <td class="mono small">{{ when(e) }}</td>
          <td><span class="kind" :class="e.kind">{{ KIND[e.kind] || e.kind }}</span></td>
          <td>{{ e.text }}</td>
          <td><a v-if="e.block" class="go" @click="emit('goto', e)">{{ e.block }}<template v-if="e.line"> · {{ $t('plcProject.line0', [e.line]) }}</template></a></td>
        </tr>
        <tr v-if="!list.length"><td colspan="5" class="muted pad">{{ $t('plcProject.diagEmpty') }}</td></tr>
      </tbody>
    </table>
  </div>
</template>

<script setup lang="ts">
import { $t } from '../../i18n';
import { computed, onMounted } from 'vue';
import type { Proj } from '../project';

const props = defineProps<{ proj: Proj }>();
const emit = defineEmits<{ (e: 'goto', ev: any): void }>();
const P = props.proj;
const KIND: Record<string, string> = { error: $t('common.error'), mode: $t('plcProject.modeChange'), info: $t('common.hint') };
const list = computed(() => [...P.s.diag].reverse());
function when(e: any) {
  if (e.at) return String(e.at).replace('T', ' ').slice(0, 19);
  const ms = Number(e.t_ms) || 0;
  return `${Math.floor(ms / 60000)}:${String(Math.floor(ms / 1000) % 60).padStart(2, '0')}.${String(ms % 1000).padStart(3, '0')}`;
}
onMounted(() => P.loadDiag());
</script>

<style scoped>
.db { padding: 8px 12px; height: 100%; overflow: auto; box-sizing: border-box; }
.db-bar { display: flex; align-items: center; gap: 6px; margin-bottom: 6px; }
.grow { flex: 1; }
.pj-t { width: 100%; border-collapse: collapse; font-size: 12px; background: var(--ld-card); }
.pj-t th { text-align: left; color: var(--ld-mu); font-weight: 600; padding: 4px 6px; border-bottom: 1px solid var(--ld-ln); background: var(--ld-bar); }
.pj-t td { padding: 4px 6px; border-bottom: 1px solid var(--ld-ln); vertical-align: top; }
tr.error td { background: var(--ld-bad-bg); }
.kind { font-size: 11px; padding: 0 6px; border-radius: 8px; border: 1px solid var(--ld-ln); }
.kind.error { color: var(--ld-bad); border-color: var(--ld-bad); }
.kind.mode { color: var(--ld-sel); border-color: var(--ld-sel); }
.go { color: var(--ld-sel); cursor: pointer; }
.pad { padding: 14px 8px !important; }
.small { font-size: 11.5px; }
</style>
