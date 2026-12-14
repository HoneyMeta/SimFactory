<template>
  <!-- Device access for one running factory (6.0): which blocks use which connections, live values, write permits, stop all writes, audit, traces. -->
  <div class="page pdev">
    <div class="page-head"><h2>{{ $t('devio.plantDeviceAccess') }}</h2><span class="sub">{{ $t('devio.plantSub') }}</span><span class="grow" />
      <span v-if="st?.locked?.locked" class="tag-st st-run" :title="$t('devio.lockedTip')" data-k="lock-chip">{{ $t('devio.realtimeLocked') }}</span>
      <span v-if="st && st.locked?.slip_s" class="small muted">{{ $t('devio.slip0', [st.locked.slip_s]) }}</span>
      <el-button v-if="manage" @click="permitOpen = true" :disabled="!connRows.length" data-k="permit-open"><el-icon><Key /></el-icon>{{ $t('devio.grantPermit') }}</el-button>
      <el-button type="danger" :disabled="!st" :title="$t('devio.stopWritesTip')" data-k="stop-all" @click="stopAll"><el-icon><SwitchButton /></el-icon>{{ $t('devio.stopAllWrites') }}</el-button>
    </div>
    <el-alert v-if="err" type="info" :closable="false" :title="err" show-icon style="margin-bottom:10px" />
    <el-tabs v-if="st" v-model="tab">
      <el-tab-pane :label="$t('devio.overview')" name="ov">
        <div class="card">
          <div class="sub-t">{{ $t('devio.realBlocks') }}</div>
          <el-table :data="st.blocks" size="small" :empty-text="$t('devio.noRealBlocks')">
            <el-table-column :label="$t('devio.block')" width="130"><template #default="{ row }"><b class="mono">{{ row.id }}</b><div class="small muted">{{ kindText(row.kind) }}</div></template></el-table-column>
            <el-table-column :label="$t('devio.mode')" width="110"><template #default="{ row }"><span class="mode" :style="{ background: MODE_COLOR[row.mode] || '#999' }">{{ modeText(row.mode) }}</span></template></el-table-column>
            <el-table-column :label="$t('devio.connections')" min-width="200"><template #default="{ row }">
              <div v-for="(c, ch) in row.conns" :key="ch" class="small"><span class="muted">{{ ch }}:</span> <span class="mono">{{ c.id }}</span>
                <span class="dot" :style="{ background: STATE_COLOR[c.state] || '#999' }" />{{ stateText(c.state) }}<span v-if="c.error" class="bad"> · {{ c.error }}</span></div>
              <span v-if="!Object.keys(row.conns || {}).length" class="muted small">—</span></template></el-table-column>
            <el-table-column :label="$t('devio.why')" min-width="200"><template #default="{ row }"><span class="small">{{ row.why }}</span></template></el-table-column>
            <el-table-column v-if="hasSlot('device.actions')" width="120"><template #default="{ row }">
              <AddonSlot name="device.actions" :pid="pid" :block="row.id" :kind="row.kind" :enabled="!!Object.keys(row.conns || {}).length" variant="link" /></template></el-table-column>
          </el-table>
        </div>
        <div class="card" style="margin-top:12px">
          <div class="sub-t">{{ $t('devio.usedConnections') }}</div>
          <el-table :data="connRows" size="small" row-key="id" :empty-text="$t('devio.noUsedConnections')">
            <el-table-column type="expand"><template #default="{ row }">
              <el-table :data="row.tags" size="small" class="inner">
                <el-table-column :label="$t('devio.pointName')" width="140"><template #default="{ row: t }"><span class="mono">{{ t.name }}</span></template></el-table-column>
                <el-table-column prop="label" :label="$t('devio.pointLabel')" min-width="120" />
                <el-table-column prop="access" :label="$t('devio.rw')" width="56" />
                <el-table-column :label="$t('devio.value')" width="100"><template #default="{ row: t }"><b class="mono">{{ fmtVal(row.values?.[t.name]?.v) }}</b> <small class="muted">{{ t.unit }}</small></template></el-table-column>
                <el-table-column :label="$t('devio.quality')" width="80"><template #default="{ row: t }"><span :class="'q-' + row.values?.[t.name]?.q">{{ qualityText(row.values?.[t.name]?.q) }}</span></template></el-table-column>
                <el-table-column :label="$t('devio.updated')" width="110"><template #default="{ row: t }"><span class="mono small">{{ fmtTime(row.values?.[t.name]?.ts) }}</span></template></el-table-column>
              </el-table></template></el-table-column>
            <el-table-column :label="$t('devio.connection')" min-width="130"><template #default="{ row }"><b class="mono">{{ row.id }}</b> <span class="small muted">{{ row.driver }}</span></template></el-table-column>
            <el-table-column :label="$t('devio.block')" width="100"><template #default="{ row }"><span class="mono">{{ row.block }}</span></template></el-table-column>
            <el-table-column :label="$t('common.status')" width="110"><template #default="{ row }"><span class="dot" :style="{ background: STATE_COLOR[row.state] || '#999' }" />{{ stateText(row.state) }}</template></el-table-column>
            <el-table-column :label="$t('devio.access')" width="70"><template #default="{ row }">{{ row.access === 'rw' ? $t('devio.readWrite') : $t('devio.readOnly') }}</template></el-table-column>
            <el-table-column :label="$t('devio.permit')" min-width="150"><template #default="{ row }">
              <template v-if="permits[row.id]"><span class="ok">{{ $t('devio.permitLeft0', [fmtLeft(permits[row.id].left_s)]) }}</span>
                <div class="small muted">{{ permits[row.id].points ? permits[row.id].points.join(', ') : $t('devio.allWritablePoints') }}</div></template>
              <span v-else-if="stopped[row.id]" class="bad small">{{ $t('devio.stoppedReason0', [stopped[row.id]]) }}</span>
              <span v-else-if="st.gate?.estop?.[row.id]" class="bad small">{{ $t('devio.estopOn') }}</span>
              <span v-else class="muted small">{{ $t('devio.noPermit') }}</span></template></el-table-column>
            <el-table-column :label="$t('devio.latency')" width="100"><template #default="{ row }"><span class="mono small">{{ row.stats?.last_ms }} / {{ row.stats?.p95_ms }} ms</span></template></el-table-column>
            <el-table-column width="150"><template #default="{ row }">
              <el-button v-if="manage && row.access === 'rw' && !permits[row.id]" link type="primary" @click="permitFor(row.id)">{{ $t('devio.grant') }}</el-button>
              <el-button v-if="manage && permits[row.id]" link type="warning" @click="revoke(row.id)">{{ $t('devio.revoke') }}</el-button>
              <el-button link @click="traceOf(row.id)">{{ $t('devio.trace') }}</el-button></template></el-table-column>
          </el-table>
        </div>
        <div v-if="Object.keys(st.s7 || {}).length" class="card" style="margin-top:12px">
          <div class="sub-t">{{ $t('devio.s7Servers') }}</div>
          <div v-for="(s, bid) in st.s7" :key="bid" class="small"><b class="mono">{{ bid }}</b> · {{ $t('devio.s7Line', [s.port ?? '', s.clients ?? 0, s.reads ?? 0, s.writes ?? 0]) }}<span v-if="s.error" class="bad"> · {{ s.error }}</span></div>
        </div>
      </el-tab-pane>
      <el-tab-pane :label="$t('devio.safety')" name="safety">
        <div class="card">
          <div class="sub-t">{{ $t('devio.shadowWrites') }} <small class="muted">{{ $t('devio.shadowWritesHelp') }}</small></div>
          <el-table :data="shadow" size="small" height="300" :empty-text="$t('devio.noShadowWrites')">
            <el-table-column :label="$t('devio.time')" width="100"><template #default="{ row }"><span class="mono small">{{ fmtTime(row.t) }}</span></template></el-table-column>
            <el-table-column :label="$t('devio.connection')" width="110" prop="conn" />
            <el-table-column :label="$t('devio.pointName')" width="120"><template #default="{ row }"><span class="mono">{{ row.tag }}</span></template></el-table-column>
            <el-table-column :label="$t('devio.value')" width="80"><template #default="{ row }"><span class="mono">{{ fmtVal(row.value) }}</span></template></el-table-column>
            <el-table-column :label="$t('devio.source')" width="80" prop="source" />
            <el-table-column :label="$t('devio.whyNotWritten')" min-width="200" prop="why" />
          </el-table>
        </div>
      </el-tab-pane>
      <el-tab-pane :label="$t('devio.audit')" name="audit">
        <div class="card">
          <div class="bar"><el-select v-model="auditDays" size="small" style="width:110px" @change="loadAudit"><el-option v-for="d in [1, 7, 30]" :key="d" :value="d" :label="$t('devio.lastNDays', [d])" /></el-select>
            <el-select v-model="auditEv" size="small" clearable :placeholder="$t('devio.allEvents')" style="width:140px"><el-option v-for="e in EVENTS" :key="e" :value="e" :label="eventText(e)" /></el-select>
            <el-button size="small" @click="loadAudit"><el-icon><Refresh /></el-icon></el-button></div>
          <el-table :data="auditShown" size="small" height="460" :empty-text="$t('devio.noAudit')">
            <el-table-column :label="$t('devio.time')" width="160"><template #default="{ row }"><span class="mono small">{{ fmtDate(row.t) }}</span></template></el-table-column>
            <el-table-column :label="$t('devio.event')" width="100"><template #default="{ row }"><span :class="'ev-' + row.event">{{ eventText(row.event) }}</span></template></el-table-column>
            <el-table-column :label="$t('devio.connection')" width="110" prop="conn" />
            <el-table-column :label="$t('devio.pointName')" width="110"><template #default="{ row }"><span class="mono">{{ row.tag || '' }}</span></template></el-table-column>
            <el-table-column :label="$t('devio.value')" width="110"><template #default="{ row }"><span class="mono small">{{ row.old !== undefined ? fmtVal(row.old) + ' → ' : '' }}{{ row.new !== undefined ? fmtVal(row.new) : '' }}</span></template></el-table-column>
            <el-table-column :label="$t('devio.who')" width="110"><template #default="{ row }">{{ row.user || row.by || row.source || '' }}</template></el-table-column>
            <el-table-column :label="$t('devio.detail')" min-width="180"><template #default="{ row }"><span class="small">{{ row.reason || (row.minutes ? $t('devio.nMin', [row.minutes]) : '') }}{{ row.points ? ' · ' + row.points.join(', ') : '' }}</span></template></el-table-column>
          </el-table>
        </div>
      </el-tab-pane>
      <el-tab-pane :label="$t('devio.diagnostics')" name="diag">
        <div class="card"><TraceView :conns="connRows" :pid="pid" :initial="traceConn" /></div>
        <div class="card" style="margin-top:12px">
          <div class="sub-t">{{ $t('devio.faultRules') }} <small class="muted">{{ $t('devio.faultRulesHelp') }}</small><span class="grow" />
            <el-button size="small" @click="router.push(`/p/${pid}/signals`)">{{ $t('devio.openSignals') }}</el-button></div>
          <div v-for="r in st.faults" :key="r.id" class="small">{{ r.desc }}</div>
          <p v-if="!st.faults?.length" class="muted small">{{ $t('devio.noFaultRules') }}</p>
        </div>
      </el-tab-pane>
    </el-tabs>
    <PermitDialog v-model="permitOpen" :pid="pid" :conns="connRows" :initial="permitConn" @granted="load" />
  </div>
</template>

<script setup lang="ts">
import { $t } from '../i18n';
import { ElMessage } from 'element-plus';
import { computed, onMounted, onUnmounted, ref } from 'vue';
import { useRouter } from 'vue-router';
import { get, post } from '../api';
import PermitDialog from '../devio/PermitDialog.vue';
import TraceView from '../devio/TraceView.vue';
import AddonSlot from '../addons/AddonSlot.vue';
import { hasSlot } from '../addons';
import { canManage, DP, fmtDate, fmtLeft, fmtTime, fmtVal, MODE_COLOR, modeText, qualityText, STATE_COLOR, stateText } from '../devio/devio';

const props = defineProps<{ pid: string }>();
const router = useRouter();
const manage = canManage();
const tab = ref('ov'), st = ref<any>(null), err = ref(''), traceConn = ref(''), permitOpen = ref(false), permitConn = ref('');
const audit = ref<any[]>([]), auditDays = ref(7), auditEv = ref('');
const EVENTS = ['write', 'deny', 'permit', 'revoke', 'stop_all', 'estop'];
const connRows = computed(() => Object.entries(st.value?.conns || {}).map(([id, c]: any) => ({ ...c, id })));
const permits = computed<Record<string, any>>(() => st.value?.gate?.permits || {});
const stopped = computed<Record<string, string>>(() => st.value?.gate?.stopped || {});
const shadow = computed(() => [...(st.value?.gate?.shadow || [])].reverse());
const auditShown = computed(() => (auditEv.value ? audit.value.filter((r) => r.event === auditEv.value) : audit.value));
const kindText = (k: string) => ({ device: $t('devio.kDevice'), real_station: $t('devio.kRealStation'), shadow: $t('devio.kShadow'), handoff: $t('devio.kHandoff') } as any)[k] || k;
const eventText = (e: string) => ({ write: $t('devio.evWrite'), deny: $t('devio.evDeny'), permit: $t('devio.evPermit'), revoke: $t('devio.evRevoke'), stop_all: $t('devio.evStopAll'), estop: $t('devio.evEstop') } as any)[e] || e;

async function load() {
  try { st.value = await get(`${DP(props.pid)}/status`, true); err.value = ''; } catch (e: any) { err.value = e.message; st.value = null; }
}
async function loadAudit() { audit.value = (await get(`${DP(props.pid)}/audit?days=${auditDays.value}&limit=1000`, true).catch(() => ({ items: [] }))).items || []; }
async function stopAll() {
  const r = await post(`${DP(props.pid)}/stop`, { reason: $t('devio.stopAllReason') });
  ElMessage.warning($t('devio.stoppedN', [(r.stopped || []).length])); load();
}
async function revoke(cid: string) { await post(`${DP(props.pid)}/permit`, { conn: cid, revoke: true }); load(); }
function permitFor(cid: string) { permitConn.value = cid; permitOpen.value = true; }
function traceOf(cid: string) { traceConn.value = cid; tab.value = 'diag'; }
let timer: any = null;
onMounted(() => { load(); loadAudit(); timer = setInterval(() => { if (tab.value !== 'diag') load(); if (tab.value === 'audit') loadAudit(); }, 2000); });
onUnmounted(() => clearInterval(timer));
</script>

<style scoped>
.dot { display: inline-block; width: 8px; height: 8px; border-radius: 50%; margin: 0 4px; vertical-align: middle; }
.mode { color: #fff; border-radius: 3px; padding: 1px 6px; font-size: 12px; }
.sub-t { display: flex; align-items: center; gap: 8px; font-weight: 600; font-size: 13px; margin: 0 0 6px; }
.sub-t .grow { flex: 1; }
.bar { display: flex; gap: 6px; margin-bottom: 8px; }
.ok { color: var(--el-color-success); } .bad { color: var(--el-color-danger); }
.q-bad, .q-stale { color: var(--el-color-danger); } .q-uncertain { color: var(--el-color-warning); } .q-sim { color: var(--el-color-info); }
.ev-deny, .ev-stop_all, .ev-estop { color: var(--el-color-danger); } .ev-permit { color: var(--el-color-success); } .ev-revoke { color: var(--el-color-warning); }
.inner { margin: 0 20px; width: auto; }
</style>
