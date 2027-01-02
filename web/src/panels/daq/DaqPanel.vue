<template>
  <div ref="root" class="plc-root dq" :class="{ wide }" data-k="daq-panel">
    <EmptyState v-if="!daqCells.length" kind="data" class="dock-empty" :title="$t('daq.none')" :desc="$t('daq.noneDesc')" />
    <div v-else-if="!dq.data" class="pad muted">{{ dq.err || $t('daq.loading') }}</div>
    <template v-else>
      <div class="bar">
        <el-select v-if="daqCells.length > 1" :model-value="dq.bid" size="small" style="width: 150px" @update:model-value="pick">
          <el-option v-for="b in daqCells" :key="b.id" :value="b.id" :label="b.name || b.id" /></el-select>
        <b class="ttl" :title="dq.data.task.name">{{ dq.data.task.name }}</b>
        <span class="cnt" :class="{ full: online === dq.data.devices.length }" data-k="daq-online"><i />{{ $t('daq.onlineN', [online, dq.data.devices.length]) }}</span>
        <span class="cnt" :class="{ full: good === tasks.length }" data-k="daq-good"><i />{{ $t('daq.goodN', [good, tasks.length]) }}</span>
        <span class="grow" />
        <span class="muted sv" aria-live="polite">{{ dq.saving || dq.dirty ? $t('daq.saving') : $t('daq.saved') }}</span>
        <button class="plc-btn pri" :disabled="dq.checking || !dq.work.points.length" data-k="daq-check" @click="check"><el-icon><CircleCheck /></el-icon>{{ dq.checking ? $t('daq.checking') : $t('daq.check') }}</button>
      </div>
      <div v-if="paused" class="plc-banner">{{ $t('daq.paused') }}<button v-if="canEdit()" class="plc-btn" data-k="daq-run" @click="ctl('play', { clock: 'realtime' })">{{ $t('daq.resume') }}</button></div>
      <div v-if="dq.err" class="plc-banner bad">{{ dq.err }}</div>
      <div v-if="dq.check" class="res" :class="{ ok: dq.check.score >= dq.check.max }" data-k="daq-result">
        <b class="sc mono">{{ Math.round(dq.check.score) }}<small>/{{ Math.round(dq.check.max) }}</small></b>
        <span v-for="d in dq.check.details" :key="d.key" class="ri" :class="d.ok ? 'y' : 'n'" :title="d.desc || d.goal"><el-icon><component :is="d.ok ? 'Select' : 'Close'" /></el-icon>{{ d.text }}</span>
        <span v-for="x in whys" :key="x" class="why">{{ x }}</span>
        <button class="x" :aria-label="$t('daq.closeResult')" @click="dq.check = null"><el-icon><Close /></el-icon></button>
      </div>
      <div v-if="!wide" class="tabs" role="tablist">
        <button v-for="t in tabs" :key="t" role="tab" :aria-selected="tab === t" :class="{ on: tab === t }" :data-tab="'daq-' + t" @click="tab = t">{{ $t(`daq.tab_${t}`) }}</button>
      </div>
      <div class="main">
        <div v-show="wide || tab !== 'devices'" class="left">
          <div v-if="wide || tab === 'setup'" class="setup">
            <!-- connections -->
            <div class="sec"><h4>{{ $t('daq.connections') }}</h4><span class="muted">{{ dq.data.devices.some((d: any) => d.proto === 'mqtt') ? $t('daq.connectionsHintMqtt') : $t('daq.connectionsHint') }}</span></div>
            <div class="conns">
              <button v-for="c in dq.work.conns" :key="c.id" class="conn" :class="[cst(c).state, { on: dq.sel === c.id }]" :data-conn="c.id" :aria-expanded="dq.sel === c.id" @click="toggle(c.id)">
                <i class="dot" /><span class="cn"><b>{{ c.name || c.id }}</b><small class="mono">{{ where(c) }}</small></span>
                <span class="cstat"><b>{{ $t(`daq.s_${cst(c).state}`) }}</b><small>{{ SHORT[c.proto] }}</small></span>
              </button>
              <button v-if="!readOnly" class="conn add" data-k="daq-add-conn" @click="addConn(nextDev)"><el-icon><Plus /></el-icon>{{ $t('daq.addConn') }}</button>
            </div>
            <div v-if="selConn" class="form" :data-form="selConn.id">
              <div v-if="cst(selConn).err" class="ferr">{{ cst(selConn).err }}</div>
              <label class="w2"><span>{{ $t('daq.name') }}</span><el-input v-model="selConn.name" size="small" maxlength="40" :disabled="readOnly" data-f="name" @input="touch(selConn)" /></label>
              <label class="w2"><span>{{ $t('daq.protocol') }}</span><el-select :model-value="selConn.proto" size="small" :disabled="readOnly" data-f="proto" @change="(v: string) => { setProto(selConn, v); touch(selConn); }">
                <el-option v-for="x in PROTOS" :key="x" :value="x" :label="protoName(x)" /></el-select></label>
              <template v-if="selConn.proto !== 'modbus_rtu'">
                <label class="w2"><span>{{ $t('daq.host') }}</span><el-input v-model.trim="selConn.host" size="small" class="mono" placeholder="192.168.…" :disabled="readOnly" data-f="host" @input="touch(selConn)" /></label>
                <label><span>{{ $t('daq.port') }}</span><el-input-number v-model="selConn.port" size="small" :min="1" :max="65535" :controls="false" :disabled="readOnly" data-f="port" @change="touch(selConn)" /></label>
              </template>
              <template v-else>
                <label><span>{{ $t('daq.com') }}</span><el-select v-model="selConn.com" size="small" :disabled="readOnly" data-f="com" @change="touch(selConn)"><el-option v-for="x in opt.coms" :key="x" :value="x" /></el-select></label>
                <label><span>{{ $t('daq.baud') }}</span><el-select v-model="selConn.baud" size="small" :disabled="readOnly" data-f="baud" @change="touch(selConn)"><el-option v-for="x in opt.bauds" :key="x" :value="x" /></el-select></label>
                <label><span>{{ $t('daq.parity') }}</span><el-select v-model="selConn.parity" size="small" :disabled="readOnly" data-f="parity" @change="touch(selConn)"><el-option v-for="x in ['N', 'E', 'O']" :key="x" :value="x" :label="$t('daq.parity' + x)" /></el-select></label>
                <label><span>{{ $t('daq.stop') }}</span><el-select v-model="selConn.stop" size="small" :disabled="readOnly" data-f="stop" @change="touch(selConn)"><el-option v-for="x in [1, 2]" :key="x" :value="x" /></el-select></label>
              </template>
              <template v-if="selConn.proto === 'opcua' || selConn.proto === 'mqtt'">
                <label class="w2"><span>{{ $t('daq.user') }}</span><el-input v-model.trim="selConn.user" size="small" maxlength="40" autocomplete="off" :placeholder="$t('daq.anonymous')" :disabled="readOnly" data-f="user" @input="touch(selConn)" /></label>
                <label class="w2"><span>{{ $t('daq.password') }}</span><el-input v-model.trim="selConn.password" size="small" maxlength="60" autocomplete="off" :disabled="readOnly" data-f="password" @input="touch(selConn)" /></label>
                <label v-if="selConn.proto === 'opcua'" class="w2"><span>{{ $t('daq.mode') }}</span><el-select v-model="selConn.mode" size="small" :disabled="readOnly" data-f="mode" @change="touch(selConn)"><el-option value="sub" :label="$t('daq.modeSub')" /><el-option value="poll" :label="$t('daq.modePoll')" /></el-select></label>
                <label v-else class="w2"><span>{{ $t('daq.client') }}</span><el-input v-model.trim="selConn.client" size="small" class="mono" maxlength="40" :disabled="readOnly" data-f="client" @input="touch(selConn)" /></label>
              </template>
              <label v-else><span>{{ selConn.proto === 'modbus_tcp' ? $t('daq.unitId') : $t('daq.station') }}</span><el-input-number v-model="selConn.unit" size="small" :min="0" :max="255" :controls="false" :disabled="readOnly" data-f="unit" @change="touch(selConn)" /></label>
              <label v-if="selConn.proto !== 'mqtt'"><span>{{ $t('daq.timeout') }}</span><el-input-number v-model="selConn.timeout_ms" size="small" :min="50" :max="10000" :step="100" :controls="false" :disabled="readOnly" data-f="timeout" @change="touch(selConn)" /></label>
              <div v-if="selConn.proto === 'modbus_rtu'" class="scan"><button class="plc-btn" :disabled="readOnly || scanning" data-k="daq-scan" @click="doScan(selConn)"><el-icon><Search /></el-icon>{{ $t(scanning ? 'daq.scanning' : 'daq.scan') }}</button>
                <span v-if="scanned?.id === selConn.id" data-k="daq-scanned"><template v-if="scanned.found.length"><span v-for="x in scanned.found" :key="x.unit" class="st1" :class="x.state">{{ $t(x.state === 'ok' ? 'daq.scanOk' : 'daq.scanMixed', [x.unit]) }}</span></template><template v-else>{{ $t('daq.scanNone') }}</template></span>
                <span v-else class="muted">{{ $t('daq.scanHint') }}</span></div>
              <div class="fend"><span class="muted">{{ $t(selConn.proto === 'mqtt' ? 'daq.msgStat' : 'daq.connStat', [cst(selConn).polls ?? 0, cst(selConn).errs ?? 0]) }}<template v-if="cst(selConn).ms != null"> · {{ cst(selConn).ms }} ms</template><template v-if="cst(selConn).load != null"> · {{ $t('daq.busLoad', [cst(selConn).load]) }}</template></span>
                <button v-if="!readOnly" class="plc-btn st" data-k="daq-del" @click="remove('conns', selConn.id)"><el-icon><Delete /></el-icon>{{ $t('daq.delConn') }}</button></div>
            </div>
            <!-- upload: the platform is reached like a device, but it is the gateway that sends -->
            <template v-if="dq.data.platform">
              <div class="sec"><h4>{{ $t('daq.upload') }}</h4><span class="muted">{{ $t('daq.uploadHint') }}</span></div>
              <div class="conns"><button class="conn" :class="[ust, { on: dq.sel === UP }]" :data-conn="UP" :aria-expanded="dq.sel === UP" @click="openUp()">
                <i class="dot" /><span class="cn"><b>{{ dq.data.platform.label }}</b><small class="mono">{{ dq.work.up?.host ? `${dq.work.up.host}:${dq.work.up.port}` : $t('daq.upNone') }}</small></span>
                <span class="cstat"><b>{{ $t(`daq.s_${ust}`) }}</b><small>{{ dq.st?.up?.kept ? $t('daq.upKept', [dq.st.up.kept]) : 'MQTT' }}</small></span></button></div>
              <UpForm v-if="dq.sel === UP && dq.work.up" />
            </template>
            <!-- points: the task list first (set up or not), then the student's other points -->
            <div class="sec"><h4>{{ $t('daq.points') }}</h4><span class="muted">{{ $t('daq.pointsHint') }}</span></div>
            <table class="pts">
              <thead><tr><th>{{ $t('daq.point') }}</th><th>{{ $t('daq.source') }}</th><th class="r hx">{{ $t('daq.raw') }}</th><th class="r">{{ $t('daq.value') }}</th><th class="r">{{ $t('daq.gap') }}</th></tr></thead>
              <tbody>
                <template v-for="r in rows" :key="r.id">
                  <tr :class="{ on: r.p && dq.sel === r.p.id, todo: !r.p }" :data-point="r.name" @click="r.p ? toggle(r.p.id) : readOnly || addPoint(r.t)">
                    <td><span class="pn"><i class="q" :class="r.s?.q || 'none'" :title="$t(`daq.q_${r.s?.q || 'none'}`)" />
                      <button class="nm mono" :aria-expanded="!!r.p && dq.sel === r.p.id" :disabled="!r.p && readOnly">{{ r.name || $t('daq.unnamed') }}</button></span>
                      <small v-if="r.t" class="muted">{{ r.t.label }}<template v-if="multi"> · {{ r.t.dev_label }}</template></small><small v-else class="muted">{{ $t('daq.extra') }}</small></td>
                    <template v-if="r.p">
                      <td :title="r.src[2]"><span class="src" :class="{ mono: r.src[2] }">{{ r.src[0] }}</span><small class="muted">{{ r.src[1] }}</small></td>
                      <td class="r mono hx raw">{{ r.s?.raw || '—' }}</td>
                      <td class="r val"><template v-if="r.s?.q !== 'bad'"><b class="mono">{{ num(r.s?.v) }}</b> <small>{{ r.p.unit }}</small><small v-if="r.s?.q === 'stale'" class="oldv">{{ $t('daq.valueOld', [ago(r.s.age)]) }}</small></template><span v-else class="bad" :title="r.s.err">{{ $t('daq.noValue') }}</span></td>
                      <td class="r mono muted">{{ r.s?.gap ? r.s.gap.toFixed(1) + ' s' : '—' }}</td>
                    </template>
                    <td v-else colspan="4" class="set"><span class="muted">{{ r.t.unit ? $t('daq.everyS', [r.t.unit, r.t.period_ms / 1000]) : $t('daq.everyOnly', [r.t.period_ms / 1000]) }}</span>
                      <button v-if="!readOnly" class="plc-btn" :data-add="r.name"><el-icon><Plus /></el-icon>{{ $t('daq.setUp') }}</button></td>
                  </tr>
                  <tr v-if="r.p && (r.s?.err || r.c)" class="msg" :class="{ on: dq.sel === r.p.id }"><td colspan="5">
                    <span v-if="r.c" class="ck" :class="[r.c.ok && r.c.period_ok ? 'y' : 'n', { old: dq.stale[r.name] }]" :data-why="r.name"><el-icon><component :is="r.c.ok && r.c.period_ok ? 'Select' : 'Close'" /></el-icon>{{ r.c.ok && r.c.period_ok ? $t('daq.right') : r.c.why }}<em v-if="dq.stale[r.name]">{{ $t('daq.oldResult') }}</em></span>
                    <span v-else class="ck n"><el-icon><WarningFilled /></el-icon>{{ r.s.err }}</span></td></tr>
                  <tr v-if="r.p && dq.sel === r.p.id" class="edit"><td colspan="5"><PointForm :key="r.p.id" :p="r.p" :s="r.s" :free-name="!r.t" /></td></tr>
                </template>
              </tbody>
            </table>
            <button v-if="!readOnly" class="plc-btn more" data-k="daq-add-point" @click="addPoint()"><el-icon><Plus /></el-icon>{{ $t('daq.addPoint') }}</button>
          </div>
          <div v-if="wide || lows.includes(tab)" class="log" :class="{ shut: wide && !logOpen, tall: low !== 'frames' }">
            <div v-if="wide" class="lh" role="tablist">
              <button v-for="t in lows" :key="t" role="tab" :class="{ on: logOpen && low === t }" :aria-selected="logOpen && low === t" :data-k="t === 'frames' ? 'daq-log' : `daq-${t}-tab`" @click="logOpen = !(logOpen && low === t); low = t">{{ $t(`daq.tab_${t}`) }}</button>
              <span class="muted">{{ $t(low === 'regs' ? 'daq.regsHint' : low === 'plat' ? 'daq.platHint' : 'daq.framesHint') }}</span>
              <button class="fold" :aria-label="$t(logOpen ? 'daq.fold' : 'daq.unfold')" :title="$t(logOpen ? 'daq.fold' : 'daq.unfold')" @click="logOpen = !logOpen"><el-icon><component :is="logOpen ? 'ArrowDown' : 'ArrowUp'" /></el-icon></button>
            </div>
            <template v-if="!wide || logOpen"><RegView v-if="shown === 'regs'" class="lb" /><PlatView v-else-if="shown === 'plat'" class="lb" /><FrameLog v-else class="lb" /></template>
          </div>
        </div>
        <Devices v-if="wide || tab === 'devices'" class="right" />
      </div>
    </template>
  </div>
</template>

<script setup lang="ts">
// Data acquisition gateway: connections and points on the left, the field devices with their displays and manuals on the right, the
// messages on the wire below. Shared by the floating window and the sidebar (narrow: tabs). State and saving: state.ts.
import { $t } from '../../i18n';
import '../../plc/plc.css';
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import { canEdit } from '../../api';
import { ctl, ed, mode } from '../../editor/store';
import EmptyState from '../../components/EmptyState.vue';
import Devices from './Devices.vue';
import FrameLog from './FrameLog.vue';
import PlatView from './PlatView.vue';
import PointForm from './PointForm.vue';
import RegView from './RegView.vue';
import UpForm from './UpForm.vue';
import { addConn, addPoint, attach, check, connFor, connOf, daqCells, detach, dq, isBits, load, num, openUp, protoName, PROTOS, readOnly, remove, scan, setProto, touch, UP } from './state';

const props = defineProps<{ pid: string }>();
const root = ref<HTMLElement | null>(null);
const wide = ref(false);
const tab = ref('setup');
const logOpen = ref(innerHeight > 860), low = ref('frames');
const lows = computed<string[]>(() => ['frames', ...(dq.data?.devices.some((d: any) => /^modbus/.test(d.proto)) ? ['regs'] : []), ...(dq.data?.platform ? ['plat'] : [])]);
const tabs = computed(() => ['setup', 'devices', ...lows.value]);
const shown = computed(() => (lows.value.includes(wide.value ? low.value : tab.value) ? (wide.value ? low.value : tab.value) : 'frames'));
// what is most useful below: the platform in upload tasks, the viewer for registers nobody has described
watch(() => dq.data?.task.id, () => { const at = dq.data?.platform ? 'plat' : dq.data?.devices.some((d: any) => d.ranges) ? 'regs' : 'frames'; low.value = at; if (at !== 'frames') logOpen.value = true; }, { immediate: true });
const ust = computed(() => dq.st?.up?.state || 'idle');
// station numbers that answer on the port of a serial connection
const scanned = ref<any>(null), scanning = ref(false);
async function doScan(c: any) { scanning.value = true; try { scanned.value = { id: c.id, found: await scan(c.id) }; } catch { /* already notified */ } finally { scanning.value = false; } }
watch(() => dq.work, () => { scanned.value = null; }, { deep: true });
/** 45 -> "45 s", 172800 -> "2 days" */
const ago = (s: number) => (s < 100 ? $t('daq.nSec', [Math.round(s)]) : s < 5400 ? $t('daq.nMin', [Math.round(s / 60)]) : s < 129600 ? $t('daq.nHour', [Math.round(s / 3600)]) : $t('daq.nDay', [Math.round(s / 86400)]));
let ro: ResizeObserver | null = null;
onMounted(() => {
  attach(props.pid || ed.pid);
  ro = new ResizeObserver((es) => { wide.value = (es[0]?.contentRect.width || 0) >= 820; });
  if (root.value) { wide.value = root.value.clientWidth >= 820; ro.observe(root.value); }
});
onBeforeUnmount(() => { ro?.disconnect(); detach(); });
watch(() => props.pid, (p) => { detach(); attach(p); });

const paused = computed(() => mode.value === 'paused' || mode.value === 'edit');
const opt = computed(() => dq.data.options);
const tasks = computed<any[]>(() => dq.data?.task.points || []);
const multi = computed(() => dq.data.devices.length > 1);
const cst = (c: any) => dq.st?.conns?.[c.id] || { state: 'idle' };
const online = computed(() => dq.data.devices.filter((d: any) => dq.st?.devices?.[d.id]?.online).length);
const same = (a: any, b: any) => String(a || '').trim().toLowerCase() === String(b || '').trim().toLowerCase();
const good = computed(() => tasks.value.filter((t) => dq.work.points.some((p: any) => same(p.name, t.name) && dq.st?.points?.[p.id]?.q === 'good')).length);
const selConn = computed(() => connOf(dq.sel));
/** The first device without a connection: "Add connection" takes its name and protocol over. */
const nextDev = computed(() => dq.data.devices.find((d: any) => !connFor(d)));
/** Reasons that do not belong to a single point, each once. */
const whys = computed<string[]>(() => [...new Set<string>((dq.check?.details || []).filter((d: any) => ['link', 'up', 'gap', 'hold', 'clean'].includes(d.key) && !d.ok).map((d: any) => d.desc))].filter(Boolean));
const SHORT: Record<string, string> = { modbus_tcp: 'Modbus TCP', modbus_rtu: 'Modbus RTU', opcua: 'OPC UA', mqtt: 'MQTT' };
function where(c: any) {
  if (c.proto === 'modbus_rtu') return `${c.com} · ${c.baud} · #${c.unit}`;
  return `${c.host || '—'}:${c.port}` + (c.proto === 'modbus_tcp' ? ` · #${c.unit}` : '');
}
/** Where a point comes from: [short, second line, all of it]. */
function srcOf(p: any): string[] {
  const c = connOf(p.conn), line = c?.name || (p.conn ? p.conn : $t('daq.noConn'));
  if (c?.proto === 'opcua') return [String(p.node || '').split(/[./=]/).pop() || '—', line, p.node || '—'];
  if (c?.proto === 'mqtt') return [p.path || '—', p.topic || '—', `${p.topic || '—'}  ${p.path || '—'}`];
  return [`${$t(`daq.short${p.area}`)} ${p.addr}` + (isBits(p.area) ? '' : ` · ${p.dtype === 'bit' ? $t('daq.bitN', [p.bit]) : p.dtype}`), line, ''];
}
const rows = computed(() => {
  const left = [...dq.work.points], out: any[] = [];
  const row = (p: any, t: any) => ({ id: p?.id || 't-' + t.key, name: p?.name ?? t.name, t, p, s: p && dq.st?.points?.[p.id], src: p && srcOf(p), c: p && dq.check?.points.find((x: any) => same(x.name, p.name)) });
  for (const t of tasks.value) {
    const i = left.findIndex((p) => same(p.name, t.name));
    out.push(row(i < 0 ? null : left.splice(i, 1)[0], t));
  }
  return [...out, ...left.map((p) => row(p, null))];
});
function toggle(id: string) {
  dq.sel = dq.sel === id ? '' : id;
  const p = dq.work.points.find((x: any) => x.id === dq.sel), c = connOf(p ? p.conn : dq.sel);
  const t = p && tasks.value.find((x) => same(x.name, p.name));
  const d = t?.dev || dq.data.devices.find((x: any) => connFor(x) === c)?.id;
  if (dq.sel && d) dq.dev = d;                            // show the manual that belongs to it
}
function pick(id: string) { dq.bid = id; dq.data = null; dq.check = null; dq.sel = ''; load(); }
</script>

<style scoped>
.dq { display: flex; flex-direction: column; height: 100%; min-height: 0; background: var(--ld-bg); overflow: hidden; }
.pad { padding: 16px; } .grow { flex: 1; } .r { text-align: right; }
.bar { display: flex; align-items: center; gap: 8px; padding: 7px 10px; border-bottom: 1px solid var(--ld-ln); background: var(--ld-card); flex: none; }
.ttl { font-size: 13.5px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; min-width: 0; }
.cnt { display: inline-flex; align-items: center; gap: 5px; height: 22px; padding: 0 9px; border-radius: 11px; background: var(--hm-surface-3); color: var(--hm-text-2); font-size: 11.5px; white-space: nowrap; }
.cnt i { width: 7px; height: 7px; border-radius: 50%; background: var(--hm-text-3); }
.cnt.full { background: var(--hm-run-soft); color: var(--hm-run-ink); } .cnt.full i { background: var(--hm-run); }
.sv { font-size: 11.5px; white-space: nowrap; }
.res { display: flex; align-items: center; gap: 5px 14px; flex-wrap: wrap; padding: 7px 34px 7px 12px; position: relative; flex: none; background: var(--hm-idle-soft); border-bottom: 1px solid var(--ld-ln); }
.res.ok { background: var(--hm-run-soft); }
.sc { font-size: 20px; line-height: 1; } .sc small { font-size: 12px; font-weight: 400; color: var(--hm-text-2); }
.ri { display: inline-flex; align-items: center; gap: 4px; font-size: 12px; } .y .el-icon { color: var(--hm-run); } .n .el-icon { color: var(--hm-fault); }
.res .why { flex-basis: 100%; font-size: 12px; color: var(--hm-text-2); }
.res .x { position: absolute; right: 8px; top: 7px; border: 0; background: none; cursor: pointer; color: var(--hm-text-2); width: 24px; height: 24px; border-radius: 6px; } .res .x:hover { background: rgba(15, 32, 60, .08); }
.tabs { display: flex; overflow-x: auto; border-bottom: 1px solid var(--ld-ln); background: var(--ld-card); flex: none; padding: 0 6px; }
.tabs button { border: 0; background: none; padding: 8px 12px; font: inherit; font-size: 12.5px; color: var(--hm-text-2); cursor: pointer; border-bottom: 2px solid transparent; }
.tabs button.on { color: var(--ld-tx); font-weight: 600; border-bottom-color: var(--ld-acc); }
.main { flex: 1; min-height: 0; display: flex; }
.left { flex: 1; min-width: 0; display: flex; flex-direction: column; }
.right { flex: 1; min-width: 0; } .wide .right { flex: 0 0 372px; border-left: 1px solid var(--ld-ln); }
.setup { flex: 1; min-height: 0; overflow: auto; padding: 4px 12px 14px; scrollbar-gutter: stable; }
.sec { display: flex; align-items: baseline; gap: 8px; margin: 12px 0 7px; } .sec h4 { margin: 0; font-size: 13px; white-space: nowrap; } .sec .muted { font-size: 11.5px; }

.conns { display: grid; grid-template-columns: repeat(auto-fill, minmax(min(218px, 100%), 1fr)); gap: 7px; }
.conn { display: flex; align-items: center; gap: 8px; min-height: 46px; padding: 6px 10px; border: 1px solid var(--ld-ln); border-radius: 8px; background: var(--ld-card); font: inherit; color: inherit; text-align: left; cursor: pointer; transition: border-color .12s, box-shadow .12s; }
.conn:hover { border-color: var(--el-color-primary-light-5); } .conn.on { border-color: var(--ld-acc); box-shadow: 0 0 0 1px var(--ld-acc); }
.conn .dot { width: 9px; height: 9px; border-radius: 50%; background: var(--hm-text-3); flex: none; }
.conn.online .dot { background: var(--hm-run); } .conn.error .dot, .conn.offline .dot { background: var(--hm-fault); } .conn.connecting .dot { background: var(--hm-idle); }
.cn { flex: 1; min-width: 0; display: flex; flex-direction: column; } .cn b { font-size: 12.5px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; } .cn small { font-size: 11px; color: var(--ld-mu); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.cstat { display: flex; flex-direction: column; align-items: flex-end; font-size: 11.5px; white-space: nowrap; } .cstat b { font-weight: 500; color: var(--hm-text-2); } .cstat small { font-size: 11px; color: var(--ld-mu); }
.online .cstat b { color: var(--hm-run-ink); } .error .cstat b, .offline .cstat b { color: var(--hm-fault-ink); }
.conn.add { justify-content: center; border-style: dashed; color: var(--hm-text-2); background: none; gap: 5px; } .conn.add:hover { color: var(--ld-acc); border-color: var(--ld-acc); }
.form { display: grid; grid-template-columns: repeat(auto-fill, minmax(104px, 1fr)); gap: 9px 10px; margin-top: 8px; padding: 11px 12px; border: 1px solid var(--ld-ln); border-radius: 8px; background: var(--ld-card); }
.form label { display: flex; flex-direction: column; gap: 3px; min-width: 0; } .form label > span { font-size: 11.5px; color: var(--hm-text-2); } .w2 { grid-column: span 2; }
.form :deep(.el-input-number) { width: 100%; } .form :deep(.el-input-number .el-input__inner) { text-align: left; }
.ferr { grid-column: 1 / -1; font-size: 12px; color: var(--hm-fault-ink); background: var(--hm-fault-soft); border-radius: 6px; padding: 5px 9px; }
.scan { grid-column: 1 / -1; display: flex; flex-wrap: wrap; align-items: center; gap: 6px 10px; font-size: 11.5px; } .scan > span { display: inline-flex; flex-wrap: wrap; gap: 5px; }
.st1 { padding: 2px 8px; border-radius: 10px; background: var(--hm-run-soft); color: var(--hm-run-ink); } .st1.mixed { background: var(--hm-fault-soft); color: var(--hm-fault-ink); }
.val .oldv { display: block; font-size: 11px; color: var(--hm-amber-ink); }
.fend { grid-column: 1 / -1; display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 6px 10px; font-size: 11.5px; }

.pts { width: 100%; border-collapse: separate; border-spacing: 0; font-size: 12.5px; background: var(--ld-card); border: 1px solid var(--ld-ln); border-radius: 8px; overflow: hidden; }
.pts th { font-size: 11.5px; font-weight: 500; color: var(--hm-text-2); text-align: left; padding: 6px 9px; background: var(--hm-surface-3); white-space: nowrap; } .pts th.r { text-align: right; }
.pts td { padding: 6px 9px; border-top: 1px solid var(--hm-surface-3); vertical-align: middle; }
.pts tbody tr:not(.edit):not(.msg) { cursor: pointer; } .pts tbody tr:not(.edit):not(.msg):hover { background: var(--ld-hov); } .pts tr.on { background: var(--ld-selbg); }
.pn { display: flex; align-items: center; gap: 7px; } .nm { border: 0; background: none; padding: 0; font-size: 12.5px; font-weight: 600; color: var(--ld-tx); cursor: pointer; text-align: left; overflow-wrap: anywhere; }
.pts small { display: block; font-size: 11px; line-height: 1.45; } .pn + small { padding-left: 15px; } .val small { display: inline; color: var(--hm-text-2); }
.q { width: 8px; height: 8px; border-radius: 50%; background: var(--hm-text-3); flex: none; } .q.good { background: var(--hm-run); } .q.bad { background: var(--hm-fault); } .q.stale, .q.wait { background: var(--hm-idle); } .q.none { background: none; box-shadow: inset 0 0 0 1.5px var(--hm-text-3); }
.src { white-space: nowrap; } .src.mono { font-size: 12px; } .pts td small { overflow-wrap: anywhere; } .raw { font-size: 11.5px; color: var(--hm-text-2); white-space: nowrap; } .val { white-space: nowrap; } .val b { font-size: 14px; } .bad { color: var(--hm-fault-ink); }
.todo .nm { color: var(--hm-text-2); font-weight: 500; } .set { text-align: right; white-space: nowrap; } .set .muted { margin-right: 10px; font-size: 11.5px; } .set .plc-btn { height: 26px; }
.msg td { border-top: 0; padding: 0 9px 7px 24px; } .ck { display: inline-flex; align-items: flex-start; gap: 5px; font-size: 12px; line-height: 1.5; } .ck .el-icon { margin-top: 3px; flex: none; } .ck.n { color: var(--hm-fault-ink); } .ck.y { color: var(--hm-run-ink); } .ck.old { color: var(--ld-mu); } .ck.old .el-icon { color: var(--ld-mu); } .ck em { font-style: normal; color: var(--ld-mu); margin-left: 4px; }
.edit td { padding: 0; border-top: 0; background: var(--ld-selbg); }
.more { margin-top: 8px; }
.log { flex: none; display: flex; flex-direction: column; border-top: 1px solid var(--ld-ln); height: 216px; background: var(--ld-card); } .log.shut { height: auto; } .dq:not(.wide) .log { flex: 1; height: auto; min-height: 0; border: 0; }
.log.tall:not(.shut) { height: clamp(240px, 52%, 460px); }
.lh { display: flex; align-items: center; gap: 2px; padding: 0 8px 0 6px; flex: none; } .lh button { border: 0; background: none; font: inherit; font-size: 12.5px; color: var(--hm-text-2); padding: 7px 8px 6px; cursor: pointer; border-bottom: 2px solid transparent; white-space: nowrap; } .lh button:hover { color: var(--ld-tx); } .lh button.on { color: var(--ld-tx); font-weight: 600; border-bottom-color: var(--ld-acc); }
.lh .muted { flex: 1; min-width: 0; font-size: 11.5px; margin-left: 6px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.lb { flex: 1; min-height: 0; }
.dq:not(.wide) .hx { display: none; }
.dq:not(.wide) .bar { flex-wrap: wrap; padding: 8px 12px; } .dq:not(.wide) .ttl { flex-basis: 100%; } .dq:not(.wide) .tabs button { flex: 1 1 auto; padding: 8px 3px; white-space: nowrap; font-size: 12px; } .dq:not(.wide) .setup { padding: 4px 8px 12px; } .dq:not(.wide) .form { grid-template-columns: repeat(auto-fill, minmax(72px, 1fr)); padding: 10px; }
button:focus-visible { outline: 2px solid var(--ld-acc); outline-offset: 1px; }
</style>
