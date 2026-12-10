<template>
  <!-- 6.0 mode A2: real-vs-virtual deviation per input point (ExternalPlc.online().external.deviation, built by the devio driver in monitor mode). -->
  <div class="dvt">
    <div class="dvt-h"><b>{{ $t('plcDevio.devTitle') }}</b><span class="muted">{{ $t('plcDevio.devSign') }}</span></div>
    <div class="dvt-s">
      <table class="dvt-t">
        <thead><tr>
          <th>{{ $t('plcDevio.devPoint') }}</th><th>{{ $t('plcDevio.devVirtual') }}</th><th>{{ $t('plcDevio.devReal') }}</th>
          <th :title="$t('plcDevio.devEdgesTip')">{{ $t('plcDevio.devEdges') }}</th><th>{{ $t('plcDevio.devMatched') }}</th>
          <th>{{ $t('plcDevio.devMean') }}</th><th>{{ $t('plcDevio.devMax') }}</th><th :title="$t('plcDevio.devLastTip')">{{ $t('plcDevio.devLast') }}</th>
          <th :title="$t('plcDevio.devUnmatchedTip')">{{ $t('plcDevio.devUnmatched') }}</th><th :title="$t('plcDevio.devDiffTip')">{{ $t('plcDevio.devDiff') }}</th>
        </tr></thead>
        <tbody>
          <tr v-for="d in rows" :key="d.name" :class="{ ne: differs(d) }">
            <td class="mono nm">{{ d.name }}</td>
            <td class="mono">{{ fmtVal(d.virtual) }}</td><td class="mono rv">{{ fmtVal(d.real) }}</td>
            <td class="mono r">{{ d.edges_virtual }} / {{ d.edges_real }}</td><td class="mono r">{{ d.matched }}</td>
            <td class="mono r">{{ ms(d.mean_ms) }}</td><td class="mono r">{{ ms(d.max_ms) }}</td><td class="mono r">{{ signed(d.last_ms) }}</td>
            <td class="mono r" :class="{ un: d.unmatched > 0 }">{{ d.unmatched }}</td><td class="mono r">{{ d.diff_s }}</td>
          </tr>
          <tr v-if="!rows.length"><td colspan="10" class="muted">{{ $t('plcDevio.devEmpty') }}</td></tr>
        </tbody>
      </table>
    </div>
  </div>
</template>

<script setup lang="ts">
import { fmtVal } from './plcApi';

defineProps<{ rows: any[] }>();
const ms = (v: any) => (v === null || v === undefined ? '—' : String(v));
// Only last_ms is signed (mean / max are absolute): + = the real side is later
const signed = (v: any) => (v === null || v === undefined ? '—' : v > 0 ? '+' + v : String(v));
const differs = (d: any) => d.real !== null && d.real !== undefined && d.virtual !== d.real;
</script>

<style scoped>
.dvt { display: flex; flex-direction: column; gap: 4px; margin-top: 8px; }
.dvt-h { display: flex; flex-wrap: wrap; align-items: baseline; gap: 4px 10px; font-size: 12px; }
.dvt-h .muted { font-size: 11.5px; line-height: 1.5; }
.dvt-s { overflow-x: auto; border: 1px solid var(--ld-ln); border-radius: 6px; background: var(--ld-card); }
.dvt-t { width: 100%; border-collapse: collapse; font-size: 12px; }
.dvt-t th { text-align: left; color: var(--ld-mu); font-weight: 500; padding: 3px 6px; border-bottom: 1px solid var(--ld-ln); background: var(--ld-bar); white-space: nowrap; }
.dvt-t td { padding: 2px 6px; border-bottom: 1px solid var(--ld-ln); white-space: nowrap; }
.dvt-t tr:last-child td { border-bottom: 0; }
.nm { font-weight: 600; } .r { text-align: right; }
.ne .rv { color: var(--ld-warn); font-weight: 600; }
.un { color: var(--ld-bad); font-weight: 600; }
.mono { font-family: var(--hm-font-mono, Consolas, monospace); } .muted { color: var(--ld-mu); }
</style>
