<template>
  <div class="tcc" data-k="class-ctl">
    <el-tag v-if="st?.paused" type="warning" effect="dark" size="small" data-k="cc-paused-tag">{{ $t('classCtl.pausedSince', [st.since]) }}</el-tag>
    <el-tag v-if="st?.broadcast" type="success" effect="dark" size="small" data-k="cc-bc-tag" :title="st.broadcast.title">{{ $t('classCtl.broadcasting', [st.broadcast.title]) }}</el-tag>
    <el-button v-if="!st?.paused" size="small" data-k="cc-pause" :loading="busy === 'pause'" :disabled="!classId" :title="$t('classCtl.pauseTip')" @click="act('pause')">
      <el-icon><VideoPause /></el-icon>{{ $t('classCtl.pause') }}</el-button>
    <el-button v-else size="small" type="warning" data-k="cc-resume" :loading="busy === 'resume'" @click="act('resume')">
      <el-icon><VideoPlay /></el-icon>{{ $t('classCtl.resume') }}</el-button>
    <el-button v-if="!st?.broadcast" size="small" data-k="cc-broadcast" :loading="busy === 'broadcast'" :disabled="!aid" :title="aid ? $t('classCtl.broadcastTip') : $t('classCtl.pickTask')" @click="broadcast">
      <el-icon><Monitor /></el-icon>{{ $t('classCtl.broadcast') }}</el-button>
    <template v-else>
      <el-button size="small" data-k="cc-open-bc" @click="openMine(st.broadcast)"><el-icon><View /></el-icon>{{ $t('classCtl.openMine') }}</el-button>
      <el-button size="small" type="success" data-k="cc-stop-bc" :loading="busy === 'stop_broadcast'" @click="act('stop_broadcast')">{{ $t('classCtl.stopBroadcast') }}</el-button>
    </template>
    <el-button size="small" data-k="cc-reset" :loading="busy === 'reset'" :disabled="!aid" :title="aid ? $t('classCtl.resetTip') : $t('classCtl.pickTask')" @click="reset">
      <el-icon><RefreshLeft /></el-icon>{{ $t('classCtl.reset') }}</el-button>
    <el-button v-if="faults" size="small" type="danger" plain data-k="cc-faults" :disabled="!aid" :title="aid ? $t('classCtl.sendFaultsTip') : $t('classCtl.pickTask')" @click="emit('faults')">
      <el-icon><Lightning /></el-icon>{{ $t('classCtl.sendFaults') }}</el-button>
  </div>
</template>

<script setup lang="ts">
import { $t } from '../../i18n';
import { ElMessage, ElMessageBox } from 'element-plus';
import { onBeforeUnmount, ref, watch } from 'vue';
import { get, post } from '../../api';
import { ed } from '../../editor/store';
import { poll } from './util';

/** 7.0 T6 class control: pause the whole class, broadcast the teacher's sandbox (students watch it read-only), reset everybody's sandbox.
 *  Server: POST /api/teach/classes/{cid}/control (vfactory/teach/classctl.py). Students see it within one live poll (2 s). */
const props = defineProps<{ classId: number | null; aid?: number | null; title?: string; faults?: boolean }>();
const emit = defineEmits<{ (e: 'faults'): void; (e: 'changed'): void }>();
const st = ref<any>(null);
const busy = ref('');

async function load() {
  if (!props.classId) { st.value = null; return; }
  try { st.value = await get(`/api/teach/classes/${props.classId}/control`, true); } catch { /* keep the last state */ }
}
watch(() => props.classId, () => { st.value = null; load(); });
const stop = poll(load, 4000);
onBeforeUnmount(() => stop?.());

async function act(action: string, extra: any = {}) {
  if (!props.classId) return null;
  busy.value = action;
  try {
    const r = await post(`/api/teach/classes/${props.classId}/control`, { action, ...extra });
    st.value = { ...(st.value || {}), ...r.ctl };
    if (action === 'pause') ElMessage.success($t('classCtl.pausedN', [r.n]));
    else if (action === 'resume') ElMessage.success($t('classCtl.resumedN', [r.n]));
    else if (action === 'stop_broadcast') ElMessage.success($t('classCtl.broadcastStopped'));
    emit('changed');
    return r;
  } finally { busy.value = ''; }
}
/** Open the teacher's own sandbox of the broadcast (editable for the teacher). */
function openMine(b: any) {
  ed.teach = { ...(ed.teach || {}), assignment: b.aid, pid: b.pid, bid: b.bid, role: 'teacher', readonly: false, open: { pid: b.pid, bid: b.bid, n: Date.now() } };
}
async function broadcast() {
  const r = await act('broadcast', { aid: props.aid });
  if (!r?.broadcast) return;
  ElMessage.success($t('classCtl.broadcastStarted'));
  openMine(r.broadcast);
}
async function reset() {
  const ok = await ElMessageBox.confirm($t('classCtl.resetConfirm', [props.title || '']), $t('classCtl.reset'), { type: 'warning' }).then(() => true).catch(() => false);
  if (!ok) return;
  const r = await act('reset', { aid: props.aid });
  if (!r) return;
  const later = (r.skipped || []).filter((s: any) => s.why === 'not_started').length;
  const wo = (r.skipped || []).filter((s: any) => s.why === 'wo_active').length;
  ElMessage.success($t('classCtl.resetDone', [r.reset.length + r.reset_cold.length]) + (later ? ' · ' + $t('classCtl.resetNotStarted', [later]) : '') + (wo ? ' · ' + $t('classCtl.resetWoSkipped', [wo]) : ''));
}
</script>

<style scoped>
.tcc { display: inline-flex; flex-wrap: wrap; align-items: center; gap: 6px; }
.tcc :deep(.el-button + .el-button) { margin-left: 0; }
</style>
