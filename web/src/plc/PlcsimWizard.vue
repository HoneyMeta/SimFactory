<template>
  <!-- 7.0 B1: step-by-step guide for controlling a cell from a PLCSIM Advanced S7-1500 instance (protocol "plcsim").
       Steps: simulator instance -> CPU settings in the Siemens programming software -> tag table / sample program -> download, test, apply. -->
  <el-dialog :model-value="modelValue" :title="$t('plcsimWizard.title')" width="760px" append-to-body class="plc-root" data-k="plcsim-wizard"
             @update:model-value="(v: boolean) => emit('update:modelValue', v)">
    <div class="pw">
      <el-steps :active="step" finish-status="success" simple class="pw-steps">
        <el-step v-for="(t, i) in TITLES" :key="i" :title="t" @click="step = i" />
      </el-steps>
      <div class="pw-body">
        <template v-if="step === 0">
          <p>{{ $t('plcsimWizard.intro') }}</p>
          <div class="pw-note">{{ $t('plcsimWizard.needAdvanced') }}</div>
          <ol class="pw-list">
            <li v-for="k in ['s1a', 's1b', 's1c', 's1d']" :key="k">{{ $t('plcsimWizard.' + k) }}</li>
          </ol>
          <div class="pw-hint">{{ $t('plcsimWizard.s1Hint') }}</div>
        </template>
        <template v-else-if="step === 1">
          <ol class="pw-list">
            <li v-for="k in ['s2a', 's2b', 's2c', 's2d', 's2e', 's2f']" :key="k">{{ $t('plcsimWizard.' + k) }}</li>
          </ol>
          <div class="pw-hint">{{ $t('plcsimWizard.s2Hint') }}</div>
        </template>
        <template v-else-if="step === 2">
          <p>{{ $t('plcsimWizard.s3Intro') }}</p>
          <div class="pw-row">
            <button class="plc-btn" data-act="pw-tags" @click="tags"><el-icon><Download /></el-icon>{{ $t('plcsimWizard.tagTable') }}</button>
            <span class="muted small">{{ $t('plcsimWizard.tagTableNote') }}</span>
          </div>
          <div class="pw-row">
            <button class="plc-btn" data-act="pw-scl" @click="scl"><el-icon><Download /></el-icon>{{ $t('plcsimWizard.sampleProgram') }}</button>
            <span class="muted small">{{ $t('plcsimWizard.sampleProgramNote') }}</span>
          </div>
          <div class="pw-row">
            <button class="plc-btn" data-act="pw-lad" @click="lad"><el-icon><Download /></el-icon>{{ $t('plcsimWizard.sampleProgramLad') }}</button>
            <span class="muted small">{{ $t('plcsimWizard.sampleProgramLadNote') }}</span>
          </div>
          <table class="tbl">
            <thead><tr><th>I/O</th><th>{{ $t('common.direction') }}</th><th>{{ $t('common.type') }}</th><th>{{ $t('plcsimWizard.plcAddress') }}</th></tr></thead>
            <tbody>
              <tr v-for="m in mapping" :key="m.name">
                <td class="mono">{{ m.name }}</td>
                <td>{{ m.dir === 'in' ? $t('externalPanel.sensorPlc') : $t('externalPanel.plcActuator') }}</td>
                <td class="mono muted">{{ m.type }}</td>
                <td class="mono">{{ addrOf(m) }}</td>
              </tr>
            </tbody>
          </table>
        </template>
        <template v-else>
          <ol class="pw-list">
            <li v-for="k in ['s4a', 's4b', 's4c', 's4d']" :key="k">{{ $t('plcsimWizard.' + k) }}</li>
          </ol>
          <div class="pw-row">
            <label class="muted small">{{ $t('externalPanel.instanceIp') }}</label>
            <el-input v-model="cfg.endpoint" size="small" placeholder="192.168.0.50" style="width: 200px" data-act="pw-ip" />
            <button class="plc-btn" :disabled="busy || !cfg.endpoint" data-act="pw-test" @click="test"><el-icon><Connection /></el-icon>{{ $t('externalPanel.testConnection') }}</button>
          </div>
          <ProbeResult v-if="result" :r="result" />
          <div class="pw-hint">{{ $t('plcsimWizard.s4Hint') }}</div>
        </template>
      </div>
    </div>
    <template #footer>
      <el-button :disabled="step === 0" data-act="pw-back" @click="step--">{{ $t('plcsimWizard.back') }}</el-button>
      <el-button v-if="step < 3" type="primary" data-act="pw-next" @click="step++">{{ $t('plcsimWizard.next') }}</el-button>
      <el-button v-else type="primary" :disabled="!cfg.endpoint" data-act="pw-apply" @click="emit('apply')">{{ $t('plcsimWizard.applyAndClose') }}</el-button>
    </template>
  </el-dialog>
</template>

<script setup lang="ts">
import { $t } from '../i18n';
import './plc.css';
import { ref } from 'vue';
import { downloadFile, plcApi } from './plcApi';
import ProbeResult from './ProbeResult.vue';

const props = defineProps<{ modelValue: boolean; pid: string; bid: string; cfg: any; mapping: any[]; userAddr: Record<string, string> }>();
const emit = defineEmits<{ (e: 'update:modelValue', v: boolean): void; (e: 'apply'): void }>();
const TITLES = [$t('plcsimWizard.step1'), $t('plcsimWizard.step2'), $t('plcsimWizard.step3'), $t('plcsimWizard.step4')];
const step = ref(0);
const busy = ref(false);
const result = ref<any>(null);
const addrOf = (m: any) => props.userAddr[m.name] || m.addr;

/** Mapping as currently edited in the panel (unsaved address changes included). */
function body() {
  const mapping = Object.entries(props.userAddr).filter(([, a]) => a).map(([name, addr]) => ({ name, addr }));
  return { ...props.cfg, protocol: 'plcsim', mapping };
}
async function test() {
  busy.value = true;
  try { result.value = await plcApi.testExternal(props.pid, props.bid, body()); } catch (e: any) { result.value = { ok: false, error: e?.message || String(e) }; } finally { busy.value = false; }
}
async function tags() {
  await downloadFile(plcApi.extTagsUrl(props.pid, props.bid, 'plcsim'), `${props.pid}-${props.bid}-PLC_Tags.xlsx`);
}
async function scl() {
  await downloadFile(plcApi.projectExportUrl(props.pid, props.bid), `${props.pid}-${props.bid}-scl.zip`);
}
/** 7.1: the same package with ladder blocks as SimaticML block files (.xml). */
async function lad() {
  await downloadFile(plcApi.projectExportUrl(props.pid, props.bid, true), `${props.pid}-${props.bid}-lad.zip`);
}
</script>

<style scoped>
.pw { display: flex; flex-direction: column; gap: 10px; }
.pw-steps { cursor: pointer; }
.pw-steps :deep(.el-step__title) { max-width: none !important; white-space: nowrap; font-size: 14px; }   /* simple steps cap titles at 50% and wrap 5-character titles */
.pw-body { min-height: 300px; max-height: 60vh; overflow: auto; font-size: 13px; line-height: 1.7; color: var(--ld-tx); }
.pw-list { margin: 6px 0; padding-left: 22px; } .pw-list li { margin: 3px 0; }
.pw-note { padding: 6px 10px; border-radius: 6px; background: var(--ld-halt-bg); color: var(--ld-warn); font-size: 12.5px; }
.pw-hint { padding: 6px 10px; border-radius: 6px; background: var(--ld-info-bg); color: var(--ld-tx); font-size: 12.5px; }
.pw-row { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; margin: 6px 0; }
.tbl { width: 100%; border-collapse: collapse; font-size: 12px; margin-top: 6px; }
.tbl th { text-align: left; color: var(--ld-mu); font-weight: 500; padding: 3px 4px; border-bottom: 1px solid var(--ld-ln); }
.tbl td { padding: 2px 4px; border-bottom: 1px solid var(--ld-ln); }
.small { font-size: 11.5px; }
</style>
