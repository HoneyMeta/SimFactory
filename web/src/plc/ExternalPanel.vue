<template>
  <div class="plc-root xp">
    <div v-if="!noCells" class="xh">
      <el-select v-model="bid" size="small" style="flex: 1" placeholder="PLC">
        <el-option v-for="o in options.filter((x) => x.id !== '_sandbox')" :key="o.id" :value="o.id" :label="o.label" />
      </el-select>
    </div>
    <EmptyCells v-if="noCells" :running="running" :title="$t('externalPanel.anExternalPlcReplacesA')"
      :desc="$t('externalPanel.anExternalPlcPlcsimAdvanced')" />
    <div v-else-if="!bid || bid === '_sandbox'" class="pad muted">{{ $t('externalPanel.loadingPlcs') }}</div>
    <template v-else-if="cfg">
      <div class="xbody">
        <div class="sec">{{ $t('cellInspector.controlMode') }}</div>
        <el-radio-group v-model="mode" size="small">
          <el-radio-button value="internal">{{ $t('cellInspector.builtInSoftPlc') }}</el-radio-button>
          <el-radio-button value="external">{{ $t('common.externalPlc') }}</el-radio-button>
        </el-radio-group>
        <div v-if="mode === 'internal'" class="note muted">{{ $t('externalPanel.thisUnitIsCurrentlyControlled') }}</div>
        <S7ServerCard v-if="mode === 'internal' && isPlcBlock" :pid="pid" :bid="bid" embedded />
        <template v-if="mode === 'external'">
          <div class="sec">{{ $t('common.protocol') }}</div>
          <el-select v-model="cfg.protocol" size="small" style="width: 100%" @change="refreshMap">
            <el-option v-for="(cn, k) in protocols" :key="k" :value="k" :label="cn" />
          </el-select>
          <!-- 6.0 device access: a shared site connection, or a driver (+ device template) of this block's own -->
          <template v-if="cfg.protocol === 'devio'">
            <div v-if="dv.err" class="bad small">{{ dv.err }}</div>
            <el-radio-group v-model="dsrc" size="small">
              <el-radio-button value="conn">{{ $t('plcDevio.srcConn') }}</el-radio-button>
              <el-radio-button value="driver">{{ $t('plcDevio.srcDriver') }}</el-radio-button>
            </el-radio-group>
            <div class="grid2">
              <template v-if="dsrc === 'conn'">
                <label>{{ $t('plcDevio.connection') }}</label>
                <el-select v-model="cfg.conn" size="small" filterable :placeholder="$t('plcDevio.pickConn')" :no-data-text="$t('plcDevio.noConns')" data-act="ext-conn">
                  <el-option v-for="c in dv.conns" :key="c.id" :value="c.id" :label="`${c.id} · ${c.label || c.driver}`">
                    <span class="mono">{{ c.id }}</span> <span class="muted small">{{ c.label || c.driver }}{{ c.access === 'ro' ? ' · ' + $t('plcDevio.readOnly') : '' }}</span>
                  </el-option>
                </el-select>
              </template>
              <template v-else>
                <label>{{ $t('plcDevio.driver') }}</label>
                <el-select v-model="cfg.driver" size="small" filterable :placeholder="$t('plcDevio.pickDriver')" data-act="ext-driver" @change="onDriver">
                  <el-option v-for="d in drivers" :key="d.type" :value="d.type" :label="d.label" :disabled="!d.available" />
                </el-select>
                <label>{{ $t('plcDevio.template') }}</label>
                <el-select v-model="cfg.template" size="small" filterable clearable :placeholder="$t('plcDevio.noTemplate')" data-act="ext-template" @change="onTemplate">
                  <el-option v-for="t in tplOpts" :key="t.id" :value="t.id" :label="t.label" :disabled="!!t.error" />
                </el-select>
                <template v-if="chOpts.length > 1">
                  <label>{{ $t('plcDevio.channel') }}</label>
                  <el-select v-model="cfg.channel" size="small">
                    <el-option v-for="ch in chOpts" :key="ch.id" :value="ch.id" :label="`${ch.id} (${ch.driver})`" />
                  </el-select>
                </template>
              </template>
            </div>
            <div v-if="dsrc === 'conn' && selConn" class="note muted">
              <span class="led" :class="{ on: LIVE.includes(selConn.state) }" /> {{ LIVE.includes(selConn.state) ? $t('common.connected') : $t('externalPanel.notConnected') }}
              <span v-if="selConn.error" class="bad"> · {{ selConn.error }}</span>
            </div>
            <div v-if="connRoWarn" class="note warn">{{ $t('plcDevio.connReadOnly') }}</div>
            <div v-if="dsrc === 'driver' && drv?.note" class="note warn">{{ drv.note }}</div>
            <template v-if="dsrc === 'driver' && drv">
              <div class="sub">{{ $t('plcDevio.driverSettings') }} <small class="muted">{{ $t('plcDevio.driverSettingsHint') }}</small></div>
              <SchemaForm :schema="drv.schema" :value="cfg.config" @set="setConf" />
            </template>
          </template>
          <div v-else class="grid2">
            <template v-if="cfg.protocol === 'modbus_server'">
              <label>{{ $t('externalPanel.listeningPort') }}</label><el-input-number v-model="cfg.port" size="small" :min="1" :max="65535" controls-position="right" />
              <label>{{ $t('externalPanel.slaveId') }}</label><el-input-number v-model="cfg.unit" size="small" :min="0" :max="247" controls-position="right" />
            </template>
            <template v-else-if="cfg.protocol === 'modbus'">
              <label>{{ $t('externalPanel.remoteAddress') }}</label><el-input v-model="cfg.endpoint" size="small" placeholder="192.168.0.10:502" />
              <label>{{ $t('externalPanel.slaveId') }}</label><el-input-number v-model="cfg.unit" size="small" :min="0" :max="247" controls-position="right" />
            </template>
            <template v-else-if="cfg.protocol === 'opcua'">
              <label>{{ $t('common.server') }}</label><el-input v-model="cfg.endpoint" size="small" placeholder="opc.tcp://192.168.0.10:4840" />
              <label>{{ $t('externalPanel.username') }}</label><el-input v-model="cfg.username" size="small" :placeholder="$t('externalPanel.leaveBlankForAnonymousAccess')" />
              <label>{{ $t('common.password') }}</label><el-input v-model="cfg.password" size="small" type="password" show-password />
            </template>
            <template v-else-if="cfg.protocol === 's7'">
              <label>{{ $t('externalPanel.plcAddress') }}</label><el-input v-model="cfg.endpoint" size="small" placeholder="192.168.0.1" />
              <label>{{ $t('externalPanel.rackSlot') }}</label>
              <div class="row"><el-input-number v-model="cfg.rack" size="small" :min="0" :max="7" controls-position="right" /><el-input-number v-model="cfg.slot" size="small" :min="0" :max="31" controls-position="right" /></div>
            </template>
            <template v-else-if="cfg.protocol === 'plcsim'">
              <label>{{ $t('externalPanel.instanceIp') }}</label><el-input v-model="cfg.endpoint" size="small" placeholder="192.168.0.50" data-act="ext-plcsim-ip" />
            </template>
            <label>{{ $t('externalPanel.pollingIntervalMs') }}</label><el-input-number v-model="cfg.poll_ms" size="small" :min="10" :max="1000" :step="10" controls-position="right" />
          </div>
          <!-- 7.0 B1: S7 / PLCSIM connection test (read-only), tag table export, PLCSIM wizard -->
          <div v-if="S7P.includes(cfg.protocol)" class="row wrap">
            <button class="plc-btn" :disabled="probing || !cfg.endpoint" data-act="ext-test" @click="probe"><el-icon><Connection /></el-icon>{{ $t('externalPanel.testConnection') }}</button>
            <button class="plc-btn" data-act="ext-tags" @click="tagsXlsx"><el-icon><Download /></el-icon>{{ $t('externalPanel.tagTable') }}</button>
            <button v-if="cfg.protocol === 'plcsim'" class="plc-btn" data-act="ext-wizard" @click="wizard = true"><el-icon><Guide /></el-icon>{{ $t('externalPanel.plcsimWizard') }}</button>
          </div>
          <ProbeResult v-if="probeRes && S7P.includes(cfg.protocol)" :r="probeRes" />
          <el-checkbox v-model="cfg.realtime" size="small">{{ $t('externalPanel.realTimeModeSimulationSpeed') }}</el-checkbox>
          <template v-if="CLIENT.includes(cfg.protocol)">
            <el-switch v-model="cfg.monitor" size="small" :active-text="cfg.protocol === 'devio' ? $t('plcDevio.monitorDevio') : $t('plcDevio.monitor')" data-act="ext-monitor" />
            <div class="note muted">{{ cfg.protocol === 'devio' ? $t('plcDevio.monitorNoteDevio') : $t('plcDevio.monitorNote') }}</div>
          </template>
          <div class="note muted">{{ NOTES[cfg.protocol] }}</div>
          <div class="sec">{{ $t('externalPanel.signalMapping') }} <small class="muted">{{ $t('externalPanel.plcChannelExternalAddressLeave') }}</small></div>
          <div v-if="cfg.protocol === 'devio'" class="note muted">{{ mapNote }}</div>
          <table class="tbl">
            <thead><tr><th>I/O</th><th>{{ $t('common.direction') }}</th><th>{{ $t('common.type') }}</th><th>{{ $t('externalPanel.externalAddress') }}</th></tr></thead>
            <tbody>
              <tr v-for="m in mapping" :key="m.name">
                <td class="mono">{{ m.name }}</td><td><span class="dir" :class="m.dir">{{ m.dir === 'in' ? $t('externalPanel.sensorPlc') : $t('externalPanel.plcActuator') }}</span></td>
                <td class="mono muted">{{ m.type }}</td>
                <td><input class="pj-ci mono" :value="userAddr[m.name] ?? ''" :placeholder="ph(m)" :list="ptList ? dlId : undefined" :disabled="cfg.protocol === 'opcua_server'" @change="userAddr[m.name] = ($event.target as any).value" /></td>
              </tr>
            </tbody>
          </table>
          <datalist v-if="ptList" :id="dlId"><option v-for="n in ptList" :key="n" :value="n" /></datalist>
        </template>
        <div v-if="status" class="stat">
          <div><span class="led" :class="{ on: status.connected }" /> {{ status.connected ? $t('common.connected') : $t('externalPanel.notConnected') }} <span class="muted">{{ status.peer }}</span>
            <span v-if="status.monitor" class="mtag">{{ $t('plcDevio.monitorOn') }}</span></div>
          <div class="muted small mono">{{ $t('externalPanel.exchanges0Errors1', [status.polls, status.errors]) }}<template v-if="status.last_ms"> {{ $t('externalPanel.lastExchange0Ms', [status.last_ms]) }}</template><template v-if="status.p95_ms"> {{ $t('plcDevio.p95Ms', [status.p95_ms]) }}</template></div>
          <div v-if="status.error" class="bad small">{{ status.error }}</div>
        </div>
        <DeviationTable v-if="Array.isArray(status?.deviation)" :rows="status.deviation" />
      </div>
      <PlcsimWizard v-if="wizard" v-model="wizard" :pid="pid" :bid="bid" :cfg="cfg" :mapping="mapping" :user-addr="userAddr" @apply="wizardApply" />
      <div class="xf">
        <button class="plc-btn pri" data-act="apply-ext" @click="apply"><el-icon><Check /></el-icon>{{ $t('common.apply') }}</button>
        <span class="muted small">{{ curMode === 'external' ? $t('externalPanel.currentExternalPlc') : $t('externalPanel.currentBuiltInSoftPlc') }}</span>
      </div>
    </template>
  </div>
</template>

<script setup lang="ts">
import { $t } from '../i18n';
import './plc.css';
import { ElMessage } from 'element-plus';
import { computed, onBeforeUnmount, reactive, ref, watch } from 'vue';
import { useCells } from './cells';
import DeviationTable from './DeviationTable.vue';
import EmptyCells from './EmptyCells.vue';
import PlcsimWizard from './PlcsimWizard.vue';
import { downloadFile, plcApi } from './plcApi';
import ProbeResult from './ProbeResult.vue';
import S7ServerCard from './S7ServerCard.vue';
import SchemaForm from './SchemaForm.vue';

const props = defineProps<{ pid: string; bid?: string }>();
const { bid, options, noCells, running, cells } = useCells(() => props.pid, () => props.bid);
watch(cells, (cs) => { if (bid.value === '_sandbox' && cs.length) bid.value = cs[0].id; });
const cfg = ref<any>(null);
const mode = ref('internal');
const curMode = ref('internal');
const protocols = ref<Record<string, string>>({});
const mapping = ref<any[]>([]);
const userAddr = ref<Record<string, string>>({});
const status = ref<any>(null);
/** Protocols where the factory connects out (monitor mode applies), as in vfactory/plc/external.py CLIENT_PROTOCOLS. */
const CLIENT = ['modbus', 'opcua', 's7', 'plcsim', 'devio'];
/** Protocols served by the S7 driver (connection test, tag table), as S7_PROTOCOLS in vfactory/plc/external.py. */
const S7P = ['s7', 'plcsim'];
const LIVE = ['online', 'degraded'];
const NOTES: Record<string, string> = {
  modbus_server: $t('externalPanel.theVirtualFactoryActsAs'),
  modbus: $t('externalPanel.theVirtualFactoryActsAs2'),
  opcua_server: $t('externalPanel.publishesThisUnitSI'),
  opcua: $t('externalPanel.theVirtualFactoryActsAs3'),
  s7: $t('externalPanel.siemensS7S712001500'),
  plcsim: $t('externalPanel.plcsimNote'),
  devio: $t('plcDevio.protocolNote'),
};
/** S7 server only exists for PLC blocks (not legacy control units). */
const isPlcBlock = computed(() => cells.value.find((c: any) => c.id === bid.value)?.kind === 'plc');
// ---- devio: drivers, templates and site connections (device access API, needs the licence feature)
const dv = reactive<{ drivers: any[]; templates: any[]; conns: any[]; err: string }>({ drivers: [], templates: [], conns: [], err: '' });
const dsrc = ref<'conn' | 'driver'>('driver');
const dlId = 'xp-pts-' + Math.random().toString(36).slice(2, 8);
const drivers = computed(() => dv.drivers.filter((d) => !d.hidden || d.type === cfg.value?.driver));
const drv = computed<any>(() => dv.drivers.find((d) => d.type === cfg.value?.driver) || null);
const tplOpts = computed(() => (cfg.value?.driver ? dv.templates.filter((t) => (t.channels || []).some((ch: any) => ch.driver === cfg.value.driver)) : dv.templates));
const chOpts = computed<any[]>(() => {
  const t = dv.templates.find((x) => x.id === cfg.value?.template);
  return (t?.channels || []).filter((ch: any) => !cfg.value?.driver || ch.driver === cfg.value.driver);
});
const selConn = computed<any>(() => dv.conns.find((c) => c.id === cfg.value?.conn) || null);
const connRoWarn = computed(() => cfg.value?.protocol === 'devio' && dsrc.value === 'conn' && selConn.value?.access === 'ro' && !cfg.value.monitor);
/** Point names of the chosen site connection: suggestions for the mapping addresses. */
const ptList = computed<string[] | null>(() => (cfg.value?.protocol === 'devio' && dsrc.value === 'conn' && selConn.value ? (selConn.value.tags || []).map((t: any) => t.name) : null));
const byName = computed(() => cfg.value?.protocol === 'devio' && (dsrc.value === 'conn' || !!cfg.value.template));
const mapNote = computed(() => (dsrc.value === 'conn' ? $t('plcDevio.mapConn') : cfg.value?.template ? $t('plcDevio.mapTemplate')
  : $t('plcDevio.mapDriver', [drv.value?.address_help || '—'])));
/** Placeholder = address used when left blank (devio with a template / connection: the I/O name). */
const ph = (m: any) => (cfg.value?.protocol === 'devio' ? (byName.value ? m.name : '') : m.addr);
let devioReq: Promise<void> | null = null;
function loadDevio() {
  return (devioReq ||= (async () => {
    try {
      const [d, t, c] = await Promise.all([plcApi.devioDrivers(), plcApi.devioTemplates(), plcApi.devioConns()]);
      dv.drivers = d.drivers || []; dv.templates = t.templates || []; dv.conns = c.connections || []; dv.err = '';
    } catch (e: any) { dv.err = e?.message || ''; }
  })().finally(() => { devioReq = null; }));
}
watch(() => cfg.value?.protocol, (p) => { if (p === 'devio') loadDevio(); });
function onDriver() {
  cfg.value.config = {};
  if (cfg.value.template && !tplOpts.value.some((t) => t.id === cfg.value.template)) { cfg.value.template = ''; cfg.value.channel = ''; }
}
function onTemplate(id: string) {
  const t = dv.templates.find((x) => x.id === id);
  if (!t) { cfg.value.channel = ''; return; }
  if (!cfg.value.driver) cfg.value.driver = t.channels?.[0]?.driver || '';
  cfg.value.channel = (chOpts.value.find((c) => c.id === 'main') || chOpts.value[0])?.id || '';
}
function setConf(k: string, v: any) {
  if (v === '' || v === null || v === undefined) delete cfg.value.config[k];
  else cfg.value.config[k] = v;
}

async function load() {
  if (!bid.value || bid.value === '_sandbox') { cfg.value = null; return; }
  const r = await plcApi.external(props.pid, bid.value);
  cfg.value = { protocol: 'modbus_server', port: 1502, unit: 1, realtime: true, poll_ms: 20, rack: 0, slot: 1, monitor: false, ...r.config, config: { ...(r.config.config || {}) } };
  dsrc.value = r.config.conn ? 'conn' : 'driver';
  mode.value = curMode.value = r.mode; protocols.value = r.protocols; mapping.value = r.mapping; status.value = r.status;
  userAddr.value = Object.fromEntries((r.config.mapping || []).filter((m: any) => m.addr).map((m: any) => [m.name, m.addr]));
  if (cfg.value.protocol === 'devio') loadDevio();          // fresh connection states
}
async function refreshMap() {
  userAddr.value = {}; probeRes.value = null;
  if (cfg.value.protocol === 'plcsim') { cfg.value.rack = 0; cfg.value.slot = 1; }          // S7-1500 CPU: rack 0, slot 1
  mapping.value = (await plcApi.external(props.pid, bid.value, cfg.value.protocol)).mapping;
}
// ---- 7.0 B1: connection test, tag table, wizard
const probing = ref(false);
const probeRes = ref<any>(null);
const wizard = ref(false);
async function probe() {
  probing.value = true;
  const c = extConfig();
  try { probeRes.value = c ? await plcApi.testExternal(props.pid, bid.value, { ...c, mapping: Object.entries(userAddr.value).filter(([, a]) => a).map(([name, addr]) => ({ name, addr })) }) : null; }
  catch (e: any) { probeRes.value = { ok: false, error: e?.message || String(e) }; }
  finally { probing.value = false; }
}
async function tagsXlsx() {
  await downloadFile(plcApi.extTagsUrl(props.pid, bid.value, cfg.value.protocol), `${props.pid}-${bid.value}-PLC_Tags.xlsx`);
}
async function wizardApply() { mode.value = 'external'; await apply(); wizard.value = false; }
/** External config to send; null = not complete (a message was shown). */
function extConfig() {
  const c: any = JSON.parse(JSON.stringify(cfg.value));
  if (!CLIENT.includes(c.protocol)) delete c.monitor;
  if (c.protocol !== 'devio') { for (const k of ['conn', 'driver', 'template', 'channel', 'config']) delete c[k]; return c; }
  let pm = 0;
  if (dsrc.value === 'conn') {
    if (!c.conn) { ElMessage.warning($t('plcDevio.needConn')); return null; }
    delete c.driver; delete c.template; delete c.channel; delete c.config;
    pm = Number(selConn.value?.config?.poll_ms) || 0;
  } else {
    if (!c.driver) { ElMessage.warning($t('plcDevio.needDriver')); return null; }
    delete c.conn;
    if (!c.template) { delete c.template; delete c.channel; } else if (!c.channel) delete c.channel;
    const sch = drv.value?.schema || {};
    const miss = (sch.required || []).filter((k: string) => (c.config?.[k] ?? '') === '' && sch.properties?.[k]?.default === undefined);
    if (miss.length) { ElMessage.warning($t('plcDevio.needFields', [miss.map((k: string) => sch.properties?.[k]?.title || k).join(', ')])); return null; }
    pm = Number(c.config?.poll_ms) || (c.template ? 0 : Number(sch.properties?.poll_ms?.default) || 0);
  }
  // Pulse stretching follows the top-level poll_ms: keep it equal to the connection's exchange period when known (else the scan cycle is used)
  if (pm) c.poll_ms = pm; else delete c.poll_ms;
  return c;
}
async function apply() {
  const c = mode.value === 'external' ? extConfig() : cfg.value;
  if (!c) return;
  const body = { ...c, mode: mode.value, mapping: Object.entries(userAddr.value).filter(([, a]) => a).map(([name, addr]) => ({ name, addr })) };
  const r = await plcApi.setExternal(props.pid, bid.value, body);
  ElMessage.success(r.mode === 'external' ? $t('externalPanel.switchedToExternalPlc') : $t('externalPanel.switchedBackToTheBuilt'));
  await load();
}
watch(bid, () => { probeRes.value = null; load(); }, { immediate: true });
const t = setInterval(async () => { if (curMode.value === 'external' && bid.value) { try { status.value = (await plcApi.external(props.pid, bid.value)).status; } catch { /* */ } } }, 1500);
onBeforeUnmount(() => clearInterval(t));
</script>

<style scoped>
.xp { display: flex; flex-direction: column; height: 100%; min-height: 0; background: var(--ld-bg); }
.xh { display: flex; padding: 8px; border-bottom: 1px solid var(--ld-ln); }
.xbody { flex: 1; overflow: auto; padding: 4px 10px 10px; display: flex; flex-direction: column; gap: 6px; }
.sec { font-weight: 600; margin-top: 8px; }
.sub { font-weight: 600; font-size: 12px; margin-top: 4px; }
.grid2 { display: grid; grid-template-columns: 92px 1fr; gap: 6px 8px; align-items: center; }
.grid2 label { color: var(--ld-mu); font-size: 12px; }
.note { font-size: 11.5px; line-height: 1.6; } .note.warn { color: var(--ld-warn); }
.tbl { width: 100%; border-collapse: collapse; font-size: 12px; }
.tbl th { text-align: left; color: var(--ld-mu); font-weight: 500; padding: 3px 4px; border-bottom: 1px solid var(--ld-ln); }
.tbl td { padding: 2px 4px; border-bottom: 1px solid var(--ld-ln); }
.pj-ci { width: 100%; height: 22px; border: 1px solid var(--ld-ln); border-radius: 3px; background: var(--ld-card); color: var(--ld-tx); padding: 0 5px; font-size: 12px; }
.dir { font-size: 10.5px; padding: 0 4px; border-radius: 3px; white-space: nowrap; }
.dir.in { background: var(--ld-in-bg); color: var(--ld-in); } .dir.out { background: var(--ld-pow-bg); color: var(--ld-pow); }
.stat { margin-top: 8px; padding: 8px; border: 1px solid var(--ld-ln); border-radius: 6px; background: var(--ld-card); display: flex; flex-direction: column; gap: 3px; }
.led { display: inline-block; width: 10px; height: 10px; border-radius: 50%; background: var(--ld-ln); vertical-align: -1px; }
.led.on { background: var(--ld-on-led); box-shadow: 0 0 6px var(--ld-on-led); }
.mtag { margin-left: 6px; font-size: 10.5px; padding: 0 5px; border-radius: 3px; background: var(--ld-info-bg); color: var(--ld-in); white-space: nowrap; }
.xf { display: flex; align-items: center; gap: 10px; padding: 8px 10px; border-top: 1px solid var(--ld-ln); }
.row { display: flex; gap: 4px; } .row.wrap { flex-wrap: wrap; gap: 6px; } .bad { color: var(--ld-bad); } .small { font-size: 11.5px; } .pad { padding: 14px; }
</style>
