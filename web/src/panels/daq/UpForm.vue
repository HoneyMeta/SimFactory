<template>
  <div class="form" data-form="UP">
    <div v-if="s?.err" class="ferr">{{ s.err }}</div>
    <label class="w2"><span>{{ $t('daq.host') }}</span><el-input v-model.trim="u.host" size="small" class="mono" :disabled="readOnly" data-f="host" @input="go" /></label>
    <label><span>{{ $t('daq.port') }}</span><el-input-number v-model="u.port" size="small" :min="1" :max="65535" :controls="false" :disabled="readOnly" data-f="port" @change="go" /></label>
    <label class="w2"><span>{{ $t('daq.client') }}</span><el-input v-model.trim="u.client" size="small" class="mono" maxlength="40" :disabled="readOnly" data-f="client" @input="go" /></label>
    <label class="w2"><span>{{ $t('daq.user') }}</span><el-input v-model.trim="u.user" size="small" maxlength="40" autocomplete="off" :disabled="readOnly" data-f="user" @input="go" /></label>
    <label class="w2"><span>{{ $t('daq.password') }}</span><el-input v-model.trim="u.password" size="small" maxlength="60" autocomplete="off" :disabled="readOnly" data-f="password" @input="go" /></label>
    <label class="w3"><span>{{ $t('daq.topic') }}</span><el-input v-model.trim="u.topic" size="small" class="mono" maxlength="160" :disabled="readOnly" data-f="topic" @input="go" /></label>
    <label><span>{{ $t('daq.upEvery') }}</span><el-input-number v-model="u.every_s" size="small" :min="1" :max="3600" :controls="false" :disabled="readOnly" data-f="every" @change="go" /></label>
    <label class="w2"><span>QoS</span><el-select v-model="u.qos" size="small" :disabled="readOnly" data-f="qos" @change="go"><el-option :value="0" :label="$t('daq.qos0')" /><el-option :value="1" :label="$t('daq.qos1')" /></el-select></label>
    <label class="w2"><span>{{ $t('daq.upTs') }}</span><el-select v-model="u.ts" size="small" :disabled="readOnly" data-f="ts" @change="go"><el-option v-for="x in ['none', 's', 'ms']" :key="x" :value="x" :label="$t(`daq.ts_${x}`)" /></el-select></label>
    <label><span>{{ $t('daq.upCache') }}</span><el-input-number v-model="u.cache" size="small" :min="0" :max="10000" :controls="false" :disabled="readOnly" data-f="cache" @change="go" /></label>
    <div class="fend muted" data-k="daq-up-stat">{{ $t('daq.upStat', [s?.sent ?? 0, s?.kept ?? 0, s?.dropped ?? 0]) }}</div>
  </div>
</template>

<script setup lang="ts">
// Upload settings of the gateway: where the platform is, how to log in, and how messages are sent and kept.
import { $t } from '../../i18n';
import { computed } from 'vue';
import { dq, readOnly, touch, UP } from './state';

const u = computed(() => dq.work.up);
const s = computed(() => dq.st?.up);
const go = () => touch({ id: UP });
</script>

<style scoped>
.form { display: grid; grid-template-columns: repeat(auto-fill, minmax(104px, 1fr)); gap: 9px 10px; margin-top: 8px; padding: 11px 12px; border: 1px solid var(--ld-ln); border-radius: 8px; background: var(--ld-card); }
.form label { display: flex; flex-direction: column; gap: 3px; min-width: 0; } .form label > span { font-size: 11.5px; color: var(--hm-text-2); } .w2 { grid-column: span 2; } .w3 { grid-column: span 3; }
.form :deep(.el-input-number) { width: 100%; } .form :deep(.el-input-number .el-input__inner) { text-align: left; }
.ferr { grid-column: 1 / -1; font-size: 12px; color: var(--hm-fault-ink); background: var(--hm-fault-soft); border-radius: 6px; padding: 5px 9px; }
.fend { grid-column: 1 / -1; font-size: 11.5px; }
.dq:not(.wide) .form { grid-template-columns: repeat(auto-fill, minmax(72px, 1fr)); padding: 10px; }
</style>
