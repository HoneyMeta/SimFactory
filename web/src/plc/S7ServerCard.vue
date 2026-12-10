<template>
  <!-- 6.0 mode E: the soft PLC as an S7 server for HMI / SCADA software. Bound to the PLC block parameter s7_server (vfactory/plc/s7server.py). -->
  <div class="plc-root s7c" :class="{ emb: embedded }">
    <div class="s7-h">
      <b>{{ $t('plcDevio.s7Title') }}</b><span class="grow" />
      <el-switch v-model="f.on" size="small" :disabled="!editable" data-act="s7-switch" @change="save" />
    </div>
    <div class="note muted">{{ $t('plcDevio.s7Note') }}</div>
    <div v-if="info && !info.internal" class="note warn">{{ $t('plcDevio.s7OnlySoftPlc') }}</div>
    <div v-if="f.on" class="grid2">
      <label>{{ $t('plcDevio.s7Port') }}</label>
      <el-input-number v-model="f.port" size="small" :min="1" :max="65535" controls-position="right" :disabled="!editable" @change="save" />
      <label>{{ $t('externalPanel.rackSlot') }}</label>
      <div class="row">
        <el-input-number v-model="f.rack" size="small" :min="0" :max="7" controls-position="right" :disabled="!editable" @change="save" />
        <el-input-number v-model="f.slot" size="small" :min="0" :max="31" controls-position="right" :disabled="!editable" @change="save" />
      </div>
    </div>
    <div v-if="f.on && f.port < 1024" class="note muted">{{ $t('plcDevio.s7PortLow') }}</div>
    <div v-if="lockNote" class="note muted">{{ lockNote }}</div>
    <div v-if="pending" class="note warn">{{ $t('plcDevio.s7Pending') }}</div>
    <div v-if="stt" class="stat">
      <div><span class="led" :class="{ on: stt.started }" /> {{ stt.started ? $t('plcDevio.s7Listening', [stt.host, stt.port, stt.rack, stt.slot]) : $t('plcDevio.s7NotListening') }}</div>
      <div class="muted small mono">{{ $t('plcDevio.s7Counts', [stt.clients, stt.reads, stt.writes, stt.entries]) }}</div>
      <div v-if="stt.error" class="bad small">{{ stt.error }}</div>
    </div>
    <div v-else-if="f.on && info?.internal && !pending" class="muted small">{{ $t('plcDevio.s7NotRunning') }}</div>
    <div class="s7-dl">
      <button class="plc-btn" :disabled="!layout.length" data-act="s7-csv" @click="download(plcApi.s7CsvUrl(pid, bid))"><el-icon><Download /></el-icon>{{ $t('plcDevio.s7Csv') }}</button>
      <span v-if="!layout.length" class="muted small">{{ $t('plcDevio.s7NoLayout') }}</span>
    </div>
    <details v-if="layout.length" class="s7-lay">
      <summary class="small">{{ $t('plcDevio.s7LayoutN', [layout.length]) }}</summary>
      <table class="tbl">
        <thead><tr><th>{{ $t('common.name') }}</th><th>{{ $t('common.type') }}</th><th>DB1</th><th>I/Q/M</th></tr></thead>
        <tbody><tr v-for="e in layout" :key="e.name"><td class="mono" :title="e.comment">{{ e.name }}</td><td class="mono muted">{{ e.type }}</td><td class="mono">{{ e.db }}</td><td class="mono">{{ e.s7 }}</td></tr></tbody>
      </table>
    </details>
  </div>
</template>

<script setup lang="ts">
import { $t } from '../i18n';
import './plc.css';
import { computed, onBeforeUnmount, reactive, ref, watch } from 'vue';
import { canEdit, download } from '../api';
import { blocksById, ed, exec } from '../editor/store';
import { plcApi } from './plcApi';

const props = defineProps<{ pid: string; bid: string; embedded?: boolean }>();
const info = ref<any>(null);
const f = reactive({ on: false, port: 102, rack: 0, slot: 1, host: '' });
const savedAt = ref(0);
/** The PLC block in the editor's model (draft); writes go through exec() like any block parameter. */
const blk = computed<any>(() => (ed.model && ed.pid === props.pid ? blocksById.value[props.bid] : null));
const editable = computed(() => !!blk.value && canEdit() && info.value?.internal !== false);
const lockNote = computed(() => (!canEdit() ? $t('plcDevio.s7ReadOnly') : !blk.value ? $t('plcDevio.s7OpenEditor') : ''));
const stt = computed(() => info.value?.status || null);
const layout = computed<any[]>(() => info.value?.layout || []);
/** Same rules as s7server.config_of: off when empty, enabled false or port 0. */
function norm(c: any) {
  if (!c || typeof c !== 'object' || c.enabled === false || !(Number(c.port) > 0)) return null;
  return { port: Number(c.port), rack: Number(c.rack) || 0, slot: c.slot === undefined || c.slot === null || c.slot === '' ? 1 : Number(c.slot) };
}
function fill(c: any) {
  f.on = !!norm(c);
  f.port = Number(c?.port) || 102;
  f.rack = Number(c?.rack) || 0;
  f.slot = c?.slot === undefined || c?.slot === null || c?.slot === '' ? 1 : Number(c.slot);
  f.host = c?.host || '';
}
/** Draft value differs from what the running PLC uses (shown after a short grace period for the hot apply). */
const pending = computed(() => {
  if (!blk.value || !info.value?.internal || Date.now() - savedAt.value < 4000) return false;
  return JSON.stringify(norm(blk.value.params?.s7_server)) !== JSON.stringify(norm(info.value.config));
});
function save() {
  if (!editable.value) return;
  // Turning off writes enabled: false (a deleted key would survive the hot apply's cfg.update)
  const v: any = { enabled: f.on, port: f.port || 102, rack: f.rack || 0, slot: f.slot ?? 1 };
  if (f.host) v.host = f.host;
  savedAt.value = Date.now();
  exec([{ op: 'update_block', id: props.bid, set: { 'params.s7_server': v } }], $t('plcDevio.s7Title'));
}
async function poll() { try { info.value = await plcApi.s7server(props.pid, props.bid); } catch { /* Factory not running */ } }
watch(() => props.bid, async () => {
  info.value = null;
  await poll();
  fill(blk.value ? blk.value.params?.s7_server : info.value?.config);
}, { immediate: true });
watch(() => JSON.stringify(blk.value?.params?.s7_server ?? null), () => { if (blk.value) fill(blk.value.params?.s7_server); });
const timer = setInterval(poll, 2000);
onBeforeUnmount(() => clearInterval(timer));
</script>

<style scoped>
.s7c { display: flex; flex-direction: column; gap: 6px; height: 100%; overflow: auto; padding: 10px; box-sizing: border-box; background: var(--ld-card); }
.s7c.emb { height: auto; overflow: visible; margin-top: 8px; border: 1px solid var(--ld-ln); border-radius: 6px; }
.s7-h { display: flex; align-items: center; gap: 8px; }
.grid2 { display: grid; grid-template-columns: 92px 1fr; gap: 6px 8px; align-items: center; }
.grid2 label { color: var(--ld-mu); font-size: 12px; }
.note { font-size: 11.5px; line-height: 1.6; } .note.warn { color: var(--ld-warn); }
.stat { padding: 8px; border: 1px solid var(--ld-ln); border-radius: 6px; background: var(--ld-bg); display: flex; flex-direction: column; gap: 3px; }
.led { display: inline-block; width: 10px; height: 10px; border-radius: 50%; background: var(--ld-ln); vertical-align: -1px; }
.led.on { background: var(--ld-on-led); box-shadow: 0 0 6px var(--ld-on-led); }
.s7-dl { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.s7-lay summary { cursor: pointer; color: var(--ld-mu); }
.tbl { width: 100%; border-collapse: collapse; font-size: 12px; margin-top: 4px; }
.tbl th { text-align: left; color: var(--ld-mu); font-weight: 500; padding: 3px 4px; border-bottom: 1px solid var(--ld-ln); }
.tbl td { padding: 2px 4px; border-bottom: 1px solid var(--ld-ln); }
.row { display: flex; gap: 4px; } .bad { color: var(--ld-bad); } .small { font-size: 11.5px; } .grow { flex: 1; }
</style>
