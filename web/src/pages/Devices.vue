<template>
  <!-- Device access (site level, 6.0): connections to real equipment and training benches, adapters, packet traces. -->
  <div class="page devices">
    <div class="page-head"><h2>{{ $t('devio.deviceAccess') }}</h2><span class="sub">{{ $t('devio.deviceAccessSub') }}</span><span class="grow" />
      <el-button @click="load"><el-icon><Refresh /></el-icon>{{ $t('common.refresh') }}</el-button>
      <el-button v-if="manage" type="primary" data-k="conn-new" @click="edit(null)"><el-icon><Plus /></el-icon>{{ $t('devio.newConnection') }}</el-button></div>
    <el-tabs v-model="tab">
      <el-tab-pane :label="$t('devio.connections')" name="conns">
        <div class="card">
          <el-table :data="conns" size="small" row-key="id" :expand-row-keys="expanded" @expand-change="onExpand" data-k="conn-table">
            <el-table-column type="expand"><template #default="{ row }">
              <div class="vals">
                <div v-for="t in row.tags" :key="t.name" class="val"><span class="mono">{{ t.name }}</span>
                  <b class="mono" :class="'q-' + (vals[row.id]?.[t.name]?.q || '')" :title="qualityText(vals[row.id]?.[t.name]?.q)">{{ fmtVal(vals[row.id]?.[t.name]?.v) }}</b>
                  <small class="muted">{{ t.access }}{{ t.unit ? ' · ' + t.unit : '' }}</small></div>
                <p v-if="!row.tags?.length" class="muted small">{{ $t('devio.noPointsYet') }}</p>
              </div></template></el-table-column>
            <el-table-column :label="$t('devio.connection')" min-width="160"><template #default="{ row }">
              <b class="mono">{{ row.id }}</b><div v-if="row.label && row.label !== row.id" class="small muted">{{ row.label }}</div></template></el-table-column>
            <el-table-column :label="$t('devio.driver')" width="130"><template #default="{ row }">{{ row.driver }}<div v-if="row.adapter" class="small muted">{{ $t('devio.viaAdapter0', [row.adapter.id || '']) }}</div></template></el-table-column>
            <el-table-column :label="$t('devio.deviceTemplate')" min-width="130"><template #default="{ row }"><span v-if="row.template">{{ row.template }} / {{ row.channel }}</span><span v-else class="muted">—</span></template></el-table-column>
            <el-table-column :label="$t('devio.endpoint')" min-width="140"><template #default="{ row }"><span class="mono small">{{ endpoint(row) }}</span></template></el-table-column>
            <el-table-column :label="$t('devio.access')" width="70"><template #default="{ row }">{{ row.access === 'rw' ? $t('devio.readWrite') : $t('devio.readOnly') }}</template></el-table-column>
            <el-table-column :label="$t('common.status')" width="120"><template #default="{ row }">
              <span class="dot" :style="{ background: STATE_COLOR[row.state] || '#999' }" /> {{ stateText(row.state) }}
              <div v-if="row.error" class="small bad ellip" :title="row.error">{{ row.error }}</div></template></el-table-column>
            <el-table-column :label="$t('devio.latency')" width="110"><template #default="{ row }"><span class="mono small">{{ row.stats?.last_ms ?? '—' }} / {{ row.stats?.p95_ms ?? '—' }} ms</span></template></el-table-column>
            <el-table-column :label="$t('devio.pollsErrors')" width="100"><template #default="{ row }"><span class="mono small">{{ row.stats?.polls ?? 0 }} / <span :class="{ bad: row.stats?.errors }">{{ row.stats?.errors ?? 0 }}</span></span></template></el-table-column>
            <el-table-column :label="$t('devio.usedBy')" width="110"><template #default="{ row }"><span v-if="row.owner" class="mono small">{{ row.owner }}</span><span v-else class="muted">—</span></template></el-table-column>
            <el-table-column width="210"><template #default="{ row }">
              <el-button v-if="manage" link type="primary" @click="edit(row)">{{ $t('common.edit') }}</el-button>
              <el-button v-if="manage" link @click="testRow(row)">{{ $t('devio.test') }}</el-button>
              <el-button link @click="traceOf(row)">{{ $t('devio.trace') }}</el-button>
              <el-popconfirm v-if="manage" :title="$t('devio.deleteConnConfirm')" @confirm="remove(row)"><template #reference><el-button link type="danger">{{ $t('common.delete') }}</el-button></template></el-popconfirm>
            </template></el-table-column>
          </el-table>
          <EmptyHint v-if="!conns.length" />
        </div>
      </el-tab-pane>
      <el-tab-pane :label="$t('devio.adapters')" name="adapters">
        <div class="card">
          <p class="small muted">{{ $t('devio.adaptersHelp') }}</p>
          <el-table :data="sessions" size="small" :empty-text="$t('devio.noAdapters')">
            <el-table-column :label="$t('devio.adapter')" min-width="150"><template #default="{ row }"><b class="mono">{{ row.id }}</b><div class="small muted">{{ row.name || row.vendor || '' }} {{ row.version || '' }}</div></template></el-table-column>
            <el-table-column :label="$t('devio.kind')" width="90" prop="kind" />
            <el-table-column :label="$t('common.status')" width="90"><template #default="{ row }"><span class="dot" :style="{ background: row.alive ? STATE_COLOR.online : STATE_COLOR.offline }" /> {{ row.alive ? $t('devio.stOnline') : $t('devio.stOffline') }}</template></el-table-column>
            <el-table-column :label="$t('devio.drivers')" min-width="140"><template #default="{ row }"><span class="mono small">{{ (row.drivers || []).join(', ') || '—' }}</span>
              <div v-if="row.rejected?.length" class="small bad">{{ $t('devio.rejected0', [row.rejected.map((x: any) => x.driver || x).join(', ')]) }}</div></template></el-table-column>
            <el-table-column :label="$t('devio.connections')" min-width="120"><template #default="{ row }"><span class="mono small">{{ (row.conns || []).join(', ') || '—' }}</span></template></el-table-column>
            <el-table-column :label="$t('devio.peer')" min-width="120"><template #default="{ row }"><span class="mono small">{{ row.peer || row.cmd || '' }}</span><div v-if="row.error" class="small bad">{{ row.error }}</div></template></el-table-column>
            <el-table-column :label="$t('devio.lastLog')" min-width="200"><template #default="{ row }"><span class="small">{{ row.log?.[row.log.length - 1]?.msg || '' }}</span></template></el-table-column>
          </el-table>
          <template v-if="admin">
            <div class="sub-t" style="margin-top:14px">{{ $t('devio.stdioAdapters') }} <small class="muted">{{ $t('devio.stdioAdaptersHelp') }}</small><span class="grow" />
              <el-button size="small" @click="editProc(null)"><el-icon><Plus /></el-icon>{{ $t('devio.addAdapter') }}</el-button></div>
            <el-table :data="procs" size="small" :empty-text="$t('devio.noStdioAdapters')">
              <el-table-column prop="id" :label="$t('devio.adapter')" width="140" />
              <el-table-column :label="$t('devio.command')" min-width="220"><template #default="{ row }"><span class="mono small">{{ row.cmd }}</span></template></el-table-column>
              <el-table-column :label="$t('common.status')" width="120"><template #default="{ row }">{{ !row.enabled ? $t('devio.stDisabled') : row.running ? $t('devio.running') : $t('devio.stopped') }}
                <div v-if="row.restarts" class="small muted">{{ $t('devio.restarts0', [row.restarts]) }}</div><div v-if="row.error" class="small bad">{{ row.error }}</div></template></el-table-column>
              <el-table-column width="130"><template #default="{ row }"><el-button link type="primary" @click="editProc(row)">{{ $t('common.edit') }}</el-button>
                <el-popconfirm :title="$t('devio.deleteAdapterConfirm')" @confirm="delProc(row)"><template #reference><el-button link type="danger">{{ $t('common.delete') }}</el-button></template></el-popconfirm></template></el-table-column>
            </el-table>
          </template>
        </div>
      </el-tab-pane>
      <el-tab-pane :label="$t('devio.packetTrace')" name="trace">
        <div class="card"><TraceView :conns="conns" :initial="traceConn" /></div>
      </el-tab-pane>
    </el-tabs>

    <ConnDialog v-model="dlg" :conn="cur" @saved="load" />
    <el-dialog v-model="pd.open" :title="pd.isNew ? $t('devio.addAdapter') : $t('devio.editAdapter')" width="560px">
      <el-form label-width="90px" size="small">
        <el-form-item :label="$t('devio.adapterId')"><el-input v-model="pd.id" :disabled="!pd.isNew" /></el-form-item>
        <el-form-item :label="$t('devio.command')"><el-input v-model="pd.cmd" class="mono" :placeholder="$t('devio.commandHint')" /></el-form-item>
        <el-form-item :label="$t('devio.workDir')"><el-input v-model="pd.cwd" class="mono" /></el-form-item>
        <el-form-item :label="$t('devio.envVars')"><el-input v-model="pd.env" type="textarea" :rows="3" class="mono" :placeholder="'KEY=value'" /></el-form-item>
        <el-form-item :label="$t('devio.enabled')"><el-switch v-model="pd.enabled" /></el-form-item>
      </el-form>
      <p class="small muted">{{ $t('devio.stdioWarning') }}</p>
      <template #footer><el-button @click="pd.open = false">{{ $t('common.cancel') }}</el-button><el-button type="primary" :disabled="!pd.id || !pd.cmd" @click="saveProc">{{ $t('common.save') }}</el-button></template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { $t } from '../i18n';
import { ElMessage, ElMessageBox } from 'element-plus';
import { defineComponent, h, onMounted, onUnmounted, reactive, ref } from 'vue';
import { del, get, post, put } from '../api';
import ConnDialog from '../devio/ConnDialog.vue';
import TraceView from '../devio/TraceView.vue';
import { canManage, connections, fmtVal, isAdminRole, qualityText, SITE, sitePath, STATE_COLOR, stateText } from '../devio/devio';

const manage = canManage(), admin = isAdminRole();
const tab = ref('conns'), conns = ref<any[]>([]), vals = ref<Record<string, any>>({}), expanded = ref<string[]>([]);
const sessions = ref<any[]>([]), procs = ref<any[]>([]), dlg = ref(false), cur = ref<any>(null), traceConn = ref('');
const EmptyHint = defineComponent({ setup: () => () => h('p', { class: 'muted small', style: 'padding:10px' }, $t('devio.noConnectionsYet')) });

function endpoint(c: any) {
  const k = c.config || {};
  if (k.url) return k.url;
  if (k.endpoint) return k.endpoint;
  if (k.host) return `${k.host}${k.port ? ':' + k.port : ''}`;
  if (k.port) return String(k.port);
  return k.bus || '';
}
async function load() {
  conns.value = await connections();
  const a = await get('/api/devio/adapters', true).catch(() => ({ sessions: [], procs: [] }));
  sessions.value = a.sessions || []; procs.value = a.procs || [];
  if (expanded.value.length) loadVals();
}
async function loadVals() {
  const r = await get(SITE + '?values=1', true).catch(() => null);
  if (r) vals.value = Object.fromEntries((r.connections || []).map((c: any) => [c.id, c.values || {}]));
}
function onExpand(_row: any, rows: any[]) { expanded.value = rows.map((r) => r.id); loadVals(); }
function edit(row: any) { cur.value = row; dlg.value = true; }
async function testRow(row: any) {
  const r = await post(`${sitePath(row.id)}/test`, {});
  if (r.ok) ElMessage.success($t('devio.testOk0', [r.ms])); else ElMessageBox.alert(r.error || '', $t('devio.testFailed'), { type: 'error' });
}
function traceOf(row: any) { traceConn.value = row.id; tab.value = 'trace'; }
async function remove(row: any) { await del(sitePath(row.id)); load(); }
// stdio adapters (admin only: the server runs the command)
const pd = reactive<any>({ open: false, isNew: true, id: '', cmd: '', cwd: '', env: '', enabled: true });
function editProc(row: any) {
  Object.assign(pd, { open: true, isNew: !row, id: row?.id || '', cmd: row?.cmd || '', cwd: row?.cwd || '', enabled: row ? row.enabled : true,
    env: Object.entries(row?.env || {}).map(([k, v]) => `${k}=${v}`).join('\n') });
}
async function saveProc() {
  const env: Record<string, string> = {};
  for (const ln of String(pd.env).split('\n')) { const i = ln.indexOf('='); if (i > 0) env[ln.slice(0, i).trim()] = ln.slice(i + 1); }
  await put('/api/devio/adapters/' + encodeURIComponent(pd.id), { cmd: pd.cmd, cwd: pd.cwd, env, enabled: pd.enabled });
  pd.open = false; load();
}
async function delProc(row: any) { await del('/api/devio/adapters/' + encodeURIComponent(row.id)); load(); }
let timer: any = null;
onMounted(() => { load(); timer = setInterval(() => { if (tab.value !== 'trace' && !dlg.value) load(); }, 3000); });
onUnmounted(() => clearInterval(timer));
</script>

<style scoped>
.dot { display: inline-block; width: 8px; height: 8px; border-radius: 50%; margin-right: 4px; vertical-align: middle; }
.vals { display: grid; grid-template-columns: repeat(auto-fill, minmax(220px, 1fr)); gap: 4px 16px; padding: 4px 20px; }
.val { display: flex; gap: 8px; align-items: baseline; font-size: 12px; }
.val b { min-width: 50px; }
.q-bad, .q-stale { color: var(--el-color-danger); } .q-uncertain { color: var(--el-color-warning); }
.bad { color: var(--el-color-danger); }
.ellip { max-width: 160px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.sub-t { display: flex; align-items: center; gap: 8px; font-weight: 600; font-size: 13px; margin: 8px 0 6px; }
.sub-t .grow { flex: 1; }
</style>
