<template>
  <!-- Live panel tab for real-type blocks (F3 / F8): real or twin, connections, points; real station / handoff handshake with confirm / abandon. -->
  <div class="dp">
    <div class="dp-head">
      <span class="mode" :style="{ background: MODE_COLOR[dv.mode] || '#999' }" data-k="dev-mode">{{ modeText(dv.mode) }}</span>
      <span v-if="dv.template" class="small muted">{{ $t('devio.deviceTemplate') }} <span class="mono">{{ dv.template }}</span></span>
      <span v-if="dv.twin" class="small muted">· {{ $t('devio.twinScene') }} <span class="mono">{{ dv.twin }}</span></span>
      <span v-if="dv.switches" class="small muted">· {{ $t('devio.switches0', [dv.switches]) }}</span>
    </div>
    <p v-if="dv.error" class="bad small">{{ dv.error }}</p>
    <p v-if="dv.why" class="small warn">{{ dv.why }}</p>
    <p v-if="d.hint" class="small hint">{{ d.hint }}</p>
    <div class="sub-t">{{ $t('devio.connections') }}</div>
    <div v-for="(c, ch) in dv.conns || {}" :key="ch" class="small row"><span class="muted">{{ ch }}</span> <span class="mono">{{ c.id }}</span>
      <span class="dot" :style="{ background: STATE_COLOR[c.state] || '#999' }" />{{ stateText(c.state) }}<span v-if="c.access" class="muted"> · {{ c.access === 'rw' ? $t('devio.readWrite') : $t('devio.readOnly') }}</span>
      <span v-if="c.error" class="bad"> · {{ c.error }}</span></div>
    <p v-if="!Object.keys(dv.conns || {}).length" class="small muted">{{ $t('devio.noConnAssigned') }}</p>

    <!-- real station / handoff: handshake phase, timeout, manual confirm / abandon -->
    <template v-if="d.kind === 'real_station' || d.kind === 'handoff'">
      <div class="sub-t">{{ $t('devio.handshake') }}</div>
      <div class="hs">
        <div><small>{{ $t('devio.phase') }}</small><b class="mono" data-k="dev-phase">{{ phaseText(dv.phase) }}</b></div>
        <div v-if="dv.dir"><small>{{ $t('devio.direction') }}</small><b>{{ dv.dir === 'v2r' ? $t('devio.v2r') : $t('devio.r2v') }}</b></div>
        <div><small>{{ $t('devio.part') }}</small><b class="mono">{{ dv.part || '—' }}</b></div>
        <div v-if="dv.part_no !== undefined && dv.part_no !== null"><small>{{ $t('devio.partNo') }}</small><b class="mono">{{ dv.part_no }}</b></div>
        <div v-if="dv.left_s !== undefined && dv.left_s !== null"><small>{{ $t('devio.timeoutIn') }}</small><b class="mono">{{ dv.left_s }} s</b></div>
        <div v-if="dv.queue !== undefined"><small>{{ $t('devio.inTransit') }}</small><b class="mono">{{ dv.queue }}</b></div>
        <div v-if="dv.rfid !== undefined"><small>RFID</small><b class="mono">{{ dv.rfid ?? '—' }}</b></div>
        <div v-if="dv.rfid_mismatch"><small>{{ $t('devio.rfidMismatch') }}</small><b class="mono bad">{{ dv.rfid_mismatch }}</b></div>
      </div>
      <el-alert v-if="dv.timeout" type="error" :closable="false" show-icon :title="dv.timeout" data-k="dev-timeout" />
      <div class="btns">
        <el-popconfirm :title="$t('devio.confirmHandshakeQ')" @confirm="cmd('Handshake/Confirm')"><template #reference>
          <el-button size="small" type="primary" :disabled="!edit || !dv.can_confirm" data-k="dev-confirm">{{ $t('devio.manualConfirm') }}</el-button></template></el-popconfirm>
        <el-popconfirm :title="$t('devio.abandonQ')" @confirm="cmd('Handshake/Abandon')"><template #reference>
          <el-button size="small" type="danger" plain :disabled="!edit || !dv.can_confirm" data-k="dev-abandon">{{ $t('devio.abandonPart') }}</el-button></template></el-popconfirm>
      </div>
      <p class="small muted">{{ $t('devio.confirmAbandonHelp') }}</p>
      <template v-if="dv.signals && Object.keys(dv.signals).length">
        <div class="sub-t">{{ $t('devio.signals') }}</div>
        <div class="sig"><span v-for="(p, k) in dv.signals" :key="k" class="small"><span class="muted">{{ k }}</span> <span class="mono">{{ p }}</span></span></div>
      </template>
    </template>

    <!-- device block: points with value / quality / direction, wired to PLC -->
    <template v-if="dv.points">
      <div class="sub-t">{{ $t('devio.points') }} <small class="muted">{{ Object.keys(dv.points).length }}</small></div>
      <table class="pts">
        <tr v-for="(p, n) in dv.points" :key="n"><td class="mono">{{ n }}</td><td class="mono" :class="'q-' + p.q">{{ fmtVal(p.v) }}</td>
          <td class="muted small">{{ p.dir === 'out' ? $t('common.output') : $t('common.input') }}</td><td class="small" :class="'q-' + p.q">{{ qualityText(p.q) }}</td>
          <td class="small">{{ p.wired ? $t('devio.wiredToPlc') : '' }}</td></tr>
      </table>
    </template>
    <div class="btns">
      <AddonSlot name="device.actions" :pid="pid" :block="d.id" :kind="d.kind" :enabled="dv.mode === 'real'" variant="button" />
      <el-button size="small" @click="router.push(`/p/${pid}/devices`)">{{ $t('devio.openPlantDevices') }}</el-button>
    </div>
  </div>
</template>

<script setup lang="ts">
import { $t } from '../i18n';
import { ElMessage } from 'element-plus';
import { computed } from 'vue';
import { useRouter } from 'vue-router';
import { canEdit, P, post } from '../api';
import { fmtVal, MODE_COLOR, modeText, qualityText, STATE_COLOR, stateText } from '../devio/devio';
import AddonSlot from '../addons/AddonSlot.vue';

const props = defineProps<{ pid: string; d: any }>();
const emit = defineEmits<{ (e: 'changed'): void }>();
const router = useRouter();
const edit = canEdit();
const dv = computed(() => props.d?.device || {});
const PHASES = ['idle', 'arrive', 'arrive2', 'wait_ready', 'wait_done', 'wait_clear', 'out', 'reset', 'request'];
function phaseText(p: string) { return PHASES.includes(p) ? $t(`devio.ph_${p}`) : p || '—'; }
async function cmd(tag: string) {
  await post(`${P(props.pid)}/station/${encodeURIComponent(props.d.id)}/write`, { tag, value: true });
  ElMessage.success($t('devio.done')); emit('changed');
}
</script>

<style scoped>
.dp-head { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; margin-bottom: 6px; }
.mode { color: #fff; border-radius: 3px; padding: 1px 8px; font-size: 12px; }
.dot { display: inline-block; width: 8px; height: 8px; border-radius: 50%; margin: 0 4px; vertical-align: middle; }
.sub-t { font-weight: 600; font-size: 12px; margin: 10px 0 4px; }
.row { line-height: 1.7; }
.hs { display: grid; grid-template-columns: repeat(3, 1fr); gap: 6px; margin-bottom: 6px; }
.hs div { display: flex; flex-direction: column; } .hs small { color: var(--hm-text-2, #888); font-size: 11px; }
.btns { display: flex; gap: 6px; margin: 8px 0 4px; flex-wrap: wrap; }
.sig { display: flex; flex-wrap: wrap; gap: 4px 12px; }
.pts { width: 100%; border-collapse: collapse; font-size: 12px; } .pts td { padding: 2px 4px; border-bottom: 1px solid var(--hm-border); }
.bad { color: var(--el-color-danger); } .warn { color: var(--el-color-warning); } .hint { color: var(--el-color-primary); }
.q-bad, .q-stale { color: var(--el-color-danger); } .q-uncertain { color: var(--el-color-warning); } .q-sim { color: var(--el-color-info); }
</style>
