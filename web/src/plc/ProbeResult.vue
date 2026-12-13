<template>
  <!-- 7.0 B1: result of POST .../plc/external/test (S7 / PLCSIM connection test, read-only). -->
  <div class="pr" :class="{ ok: r.ok, bad: !r.ok }" data-k="probe-result">
    <div v-if="r.error" class="pr-err">{{ r.error }}</div>
    <template v-else>
      <div>
        <span class="led" :class="{ on: r.ok }" />
        {{ r.ok ? $t('externalPanel.probeOk') : $t('externalPanel.probeConnectedWithProblems') }}
        <span class="muted">{{ r.peer }}</span>
      </div>
      <div class="mono small">
        <span v-if="r.order">{{ $t('externalPanel.probeCpu', [r.order + (r.firmware ? ' ' + r.firmware : '')]) }}</span>
        <span v-if="r.state" class="st" :class="r.state">{{ stateText(r.state) }}</span>
        <span v-if="r.pdu">PDU {{ r.pdu }}</span>
        <span v-if="r.connect_ms != null">{{ $t('externalPanel.probeMs', [r.connect_ms]) }}</span>
      </div>
      <div v-if="r.state && r.state !== 'RUN'" class="warn small">{{ $t('externalPanel.probeNotRunning') }}</div>
      <div v-for="(p, i) in r.problems || []" :key="i" class="bad small">{{ p }}</div>
    </template>
  </div>
</template>

<script setup lang="ts">
import { $t } from '../i18n';

defineProps<{ r: any }>();
const stateText = (s: string) => (s === 'RUN' ? $t('externalPanel.stateRun') : s === 'STOP' ? $t('externalPanel.stateStop') : s === 'STARTUP' ? $t('externalPanel.stateStartup') : s);
</script>

<style scoped>
.pr { margin-top: 6px; padding: 8px; border: 1px solid var(--ld-ln); border-radius: 6px; background: var(--ld-card); display: flex; flex-direction: column; gap: 3px; font-size: 12px; }
.pr.ok { border-color: color-mix(in srgb, var(--hm-run, #15a34a) 45%, transparent); }
.pr.bad { border-color: color-mix(in srgb, var(--ld-bad) 40%, transparent); }
.pr-err { color: var(--ld-bad); line-height: 1.6; }
.mono span + span { margin-left: 10px; }
.st { font-weight: 600; } .st.RUN { color: var(--hm-run-ink, #11713a); } .st.STOP { color: var(--ld-bad); }
.led { display: inline-block; width: 10px; height: 10px; border-radius: 50%; background: var(--ld-ln); vertical-align: -1px; }
.led.on { background: var(--ld-on-led); box-shadow: 0 0 6px var(--ld-on-led); }
.warn { color: var(--ld-warn); } .bad { color: var(--ld-bad); } .small { font-size: 11.5px; } .muted { color: var(--ld-mu); }
</style>
