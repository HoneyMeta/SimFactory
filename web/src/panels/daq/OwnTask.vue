<template>
  <div v-if="lib" class="own" data-k="own-task">
    <!-- Devices, and what has to be collected from each -->
    <h4>{{ $t('daq.ownDevices') }}</h4>
    <div v-for="(d, i) in d0.devices" :key="d.id" class="dev" :data-dev="d.id">
      <div class="dh">
        <el-select :model-value="d.type" size="small" class="ty" data-f="type" @change="(v: string) => setType(d, v)"><el-option v-for="t in lib.types" :key="t.type" :value="t.type" :label="t.label"><span>{{ t.label }}</span><span class="fam">{{ FAM[t.family] }}</span></el-option></el-select>
        <el-input v-model="d.label" size="small" class="nm" maxlength="40" :placeholder="typ(d).label" data-f="label" />
        <span class="grow" />
        <el-button link :title="$t('common.delete')" :aria-label="$t('common.delete')" data-k="own-del-dev" @click="delDev(i)"><el-icon><Delete /></el-icon></el-button>
      </div>
      <div class="note">{{ typ(d).desc }}<b v-if="typ(d).blind"> {{ $t('daq.ownBlind') }}</b></div>
      <div class="net">
        <label v-if="fam(d) === 'modbus'" class="w2"><span>{{ $t('daq.protocol') }}</span><el-select :model-value="'com' in d.net ? 'rtu' : 'tcp'" size="small" data-f="link" @change="(v: string) => setLink(d, v)"><el-option value="tcp" :label="$t('daq.tcp')" /><el-option value="rtu" :label="$t('daq.rtu')" /></el-select></label>
        <template v-if="'com' in d.net">
          <label><span>{{ $t('daq.com') }}</span><el-select v-model="d.net.com" size="small" data-f="com"><el-option v-for="n in 4" :key="n" :value="'COM' + n" :label="'COM' + n" /></el-select></label>
          <label><span>{{ $t('daq.station') }}</span><el-input-number v-model="d.net.unit" size="small" :min="1" :max="247" :controls="false" data-f="unit" /></label>
          <label><span>{{ $t('daq.baud') }}</span><el-select v-model="d.net.baud" size="small" data-f="baud"><el-option v-for="b in lib.bauds" :key="b" :value="b" :label="String(b)" /></el-select></label>
        </template>
        <template v-else>
          <label class="w2"><span>{{ fam(d) === 'mqtt' ? $t('daq.broker') : $t('daq.host') }}</span><el-input v-model.trim="d.net.ip" size="small" class="mono" maxlength="15" data-f="ip" /></label>
          <label><span>{{ $t('daq.port') }}</span><el-input-number v-model="d.net.port" size="small" :min="1" :max="65535" :controls="false" data-f="port" /></label>
          <label v-if="fam(d) === 'modbus'"><span>{{ $t('daq.unitId') }}</span><el-input-number v-model="d.net.unit" size="small" :min="1" :max="247" :controls="false" data-f="unit" /></label>
          <template v-else>
            <label class="w2"><span>{{ $t('daq.user') }}</span><el-input v-model.trim="d.net.user" size="small" maxlength="40" autocomplete="off" :placeholder="$t('daq.anonymous')" data-f="user" /></label>
            <label class="w2"><span>{{ $t('daq.password') }}</span><el-input v-model.trim="d.net.password" size="small" maxlength="60" autocomplete="off" data-f="password" /></label>
            <label v-if="fam(d) === 'mqtt'" class="w4"><span>{{ $t('daq.topic') }}</span><el-input v-model.trim="d.net.topic" size="small" class="mono" maxlength="160" data-f="topic" /></label>
          </template>
        </template>
      </div>
      <table class="pts">
        <thead><tr><th class="ck"><el-checkbox :model-value="nOf(d) === typ(d).signals.length" :indeterminate="nOf(d) > 0 && nOf(d) < typ(d).signals.length" :aria-label="$t('common.all')" data-k="own-all" @change="(v: any) => all(d, !!v)" /></th><th>{{ $t('daq.ownCollect') }}</th><th>{{ $t('daq.pointName') }}</th><th>{{ $t('daq.ownEvery') }}</th></tr></thead>
        <tbody>
          <tr v-for="s in typ(d).signals" :key="sk(s)" :class="{ off: !pt(d, s) }" :data-sig="sk(s)">
            <td class="ck"><el-checkbox :model-value="!!pt(d, s)" :aria-label="s.label" @change="(v: any) => toggle(d, s, !!v)" /></td>
            <td>{{ s.label }}<span v-if="s.unit" class="u">{{ s.unit }}</span></td>
            <td><el-input v-if="pt(d, s)" v-model.trim="pt(d, s).name" size="small" class="mono" maxlength="40" @focus="was = pt(d, s).name" @change="(v: string) => renamed(v)" /></td>
            <td><el-select v-if="pt(d, s)" v-model="pt(d, s).period_ms" size="small"><el-option v-for="ms in periods(d, pt(d, s).period_ms)" :key="ms" :value="ms" :label="ms / 1000 + ' s'" /></el-select></td>
          </tr>
        </tbody>
      </table>
    </div>
    <el-button v-if="d0.devices.length < lib.max.devices" size="small" data-k="own-add-dev" @click="addDev"><el-icon><Plus /></el-icon>{{ $t('daq.ownAddDevice') }}</el-button>

    <!-- What students find -->
    <h4>{{ $t('daq.ownBegin') }}</h4>
    <el-radio-group :model-value="d0.begin" class="col" @change="(v: any) => (d0.begin = v)">
      <el-radio value="empty" data-k="own-empty">{{ $t('daq.ownEmpty') }}</el-radio>
      <el-radio value="given" data-k="own-given">{{ $t('daq.ownGiven') }}</el-radio>
    </el-radio-group>
    <template v-if="d0.begin === 'given'">
      <div v-for="(f, i) in d0.faults" :key="i" class="flt" :data-fault="i">
        <el-select :model-value="f.dev ? 'd:' + f.dev : 'p:' + f.point" size="small" class="w1" filterable :placeholder="$t('daq.ownWhere')" @change="(v: string) => setWhere(f, v)">
          <el-option-group :label="$t('daq.ownDevices')"><el-option v-for="d in d0.devices" :key="d.id" :value="'d:' + d.id" :label="d.label || typ(d).label" /></el-option-group>
          <el-option-group :label="$t('daq.points')"><el-option v-for="p in d0.points.filter((x) => kindsAt({ point: x.name }).length)" :key="p.name" :value="'p:' + p.name" :label="p.name" /></el-option-group>
        </el-select>
        <el-select v-model="f.kind" size="small" class="w1" data-f="kind"><el-option v-for="k in kindsAt(f)" :key="k" :value="k" :label="lib.faults[k]" /></el-select>
        <el-button link :title="$t('common.delete')" :aria-label="$t('common.delete')" @click="d0.faults.splice(i, 1)"><el-icon><Delete /></el-icon></el-button>
      </div>
      <el-button v-if="d0.devices.length && d0.faults.length < lib.max.faults" size="small" data-k="own-add-fault" @click="addFault"><el-icon><Plus /></el-icon>{{ $t('daq.ownAddFault') }}</el-button>
    </template>

    <!-- Upload -->
    <h4>{{ $t('daq.upload') }}</h4>
    <el-checkbox :model-value="!!d0.upload" data-k="own-upload" @change="(v: any) => (d0.upload = v ? { every_s: 5, hold_h: 0 } : null)">{{ $t('daq.ownUpload') }}</el-checkbox>
    <div v-if="d0.upload" class="line">
      <span>{{ $t('daq.ownUpEvery') }}</span><el-select v-model="d0.upload.every_s" size="small" style="width: 84px" data-f="every"><el-option v-for="s in [1, 2, 5, 10]" :key="s" :value="s" :label="s + ' s'" /></el-select>
      <span>{{ $t('daq.ownHold') }}</span><el-input-number v-model="d0.upload.hold_h" size="small" :min="0" :max="24" controls-position="right" style="width: 88px" data-f="hold" /><span>{{ $t('daq.ownHoldUnit') }}</span>
    </div>

    <div class="res" :class="res?.issues?.length ? 'bad' : res ? 'ok' : ''" data-k="own-result">
      <template v-if="!res">{{ $t('daq.checking') }}</template>
      <template v-else-if="res.issues.length"><b>{{ $t('daq.ownMissing') }}</b><ul><li v-for="x in res.issues" :key="x">{{ x }}</li></ul></template>
      <template v-else>{{ $t('daq.ownReady', [d0.devices.length, d0.points.length]) + (res.broken ? $t('daq.ownBroken', [res.broken]) : '') }}</template>
    </div>
  </div>
</template>

<script setup lang="ts">
// Course editor: an acquisition task of the teacher's own. The definition is part of the lesson (lesson.daq, see vfactory/daq/own.py);
// the server checks it, builds the task and grades the reference and the start.
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import { get, post } from '../../api';
import { $t } from '../../i18n';

const props = defineProps<{ task: any; title: string }>();
const emit = defineEmits<{ (e: 'rules', v: any[]): void }>();
const d0 = computed<any>(() => props.task);
const lib = ref<any>(null);
const res = ref<any>(null);
const FAM: Record<string, string> = { modbus: 'Modbus', opcua: 'OPC UA', mqtt: 'MQTT' };
const typ = (d: any) => lib.value.types.find((t: any) => t.type === d.type);
const fam = (d: any) => typ(d).family;
const sk = (s: any) => `${s.reg}:${s.bit ?? ''}`;
const pt = (d: any, s: any) => d0.value.points.find((p: any) => p.dev === d.id && sk(p) === sk(s));
const nOf = (d: any) => d0.value.points.filter((p: any) => p.dev === d.id).length;
const periods = (d: any, now: number) => [...new Set([500, 1000, 2000, 5000, 10000, 60000, now])].filter((ms) => ms >= typ(d).min_ms).sort((a, b) => a - b);

function netOf(f: string, link = 'tcp') {
  const used = d0.value.devices.map((d: any) => d.net);
  const free = (from: number, is: (n: any, x: number) => boolean) => { let x = from; while (used.some((n: any) => is(n, x))) x++; return x; };
  if (f === 'modbus' && link === 'rtu') return { com: 'COM1', unit: free(1, (n, x) => n.com === 'COM1' && n.unit === x), baud: used.find((n: any) => n.com === 'COM1')?.baud || 9600 };
  if (f === 'mqtt') {
    const b = used.find((n: any) => n.proto === 'mqtt');
    return { proto: 'mqtt', ip: b?.ip || '192.168.10.10', port: b?.port || 1883, topic: `plant1/device${free(1, (n, x) => n.topic === `plant1/device${x}/data`)}/data`, user: b?.user ?? 'gateway', password: b?.password ?? 'collect-01' };
  }
  const ip = '192.168.10.' + free(21, (n, x) => n.ip === '192.168.10.' + x);
  return f === 'opcua' ? { proto: 'opcua', ip, port: 4840, user: 'collector', password: 'Read-2026' } : { ip, port: 502, unit: 1 };
}
function addDev() {
  const t = lib.value.types[0];
  let n = 1;
  while (d0.value.devices.some((d: any) => d.id === 'D' + n)) n++;
  d0.value.devices.push({ id: 'D' + n, type: t.type, label: free(t.label), net: netOf(t.family) });
}
/** A device name nobody else has: "Chiller", "Chiller 2", … */
function free(label: string, d: any = null) {
  let s = label;
  for (let n = 2; d0.value.devices.some((x: any) => x !== d && x.label === s); n++) s = `${label} ${n}`;
  return s;
}
function setType(d: any, v: string) {
  const old = typ(d);
  drop((p) => p.dev === d.id);
  d0.value.faults = d0.value.faults.filter((f: any) => f.dev !== d.id);
  d.type = v;
  d.label = free(typ(d).label, d);
  if (old.family !== typ(d).family) d.net = netOf(typ(d).family);
}
const setLink = (d: any, v: string) => { d.net = netOf('modbus', v); fit(); };
function delDev(i: number) {
  const d = d0.value.devices[i];
  drop((p) => p.dev === d.id);
  d0.value.faults = d0.value.faults.filter((f: any) => f.dev !== d.id);
  d0.value.devices.splice(i, 1);
}
/** Remove points, and the faults that sit in them. */
function drop(is: (p: any) => boolean) {
  const gone = d0.value.points.filter(is).map((p: any) => p.name);
  d0.value.points = d0.value.points.filter((p: any) => !is(p));
  d0.value.faults = d0.value.faults.filter((f: any) => !gone.includes(f.point));
}
function toggle(d: any, s: any, on: boolean) {
  if (!on) return drop((p) => p.dev === d.id && sk(p) === sk(s));
  if (pt(d, s)) return;
  const same = d0.value.devices.filter((x: any) => x.type === d.type);
  const pre = d.type.split('_')[0] + (same.length > 1 ? same.indexOf(d) + 1 : '');
  let name = `${pre}_${s.name}`;
  for (let k = 2; d0.value.points.some((p: any) => p.name === name); k++) name = `${pre}_${s.name}_${k}`;
  d0.value.points.push({ dev: d.id, reg: s.reg, ...(s.bit === undefined ? {} : { bit: s.bit }), name, period_ms: Math.max(1000, typ(d).min_ms) });
}
const all = (d: any, on: boolean) => { if (on) for (const s of typ(d).signals) toggle(d, s, true); else drop((p) => p.dev === d.id); };
let was = '';
const renamed = (v: string) => { for (const f of d0.value.faults) if (f.point && f.point === was) f.point = v; was = v; };

/** Which faults fit a device or a point (the same rules as own.faults_for on the server). */
function kindsAt(f: any): string[] {
  if (f.dev) {
    const d = d0.value.devices.find((x: any) => x.id === f.dev);
    if (!d) return [];
    const m = fam(d);
    return [m === 'mqtt' ? 'battery' : 'power', ...('com' in d.net ? ['unit', 'baud'] : ['host']), ...(m === 'modbus' ? ['module'] : []), ...(d.net.user ? ['login'] : [])];
  }
  const p = d0.value.points.find((x: any) => x.name === f.point);
  const d = p && d0.value.devices.find((x: any) => x.id === p.dev);
  return d ? typ(d).faults[sk(p)] || [] : [];
}
const fit = () => { for (const f of d0.value.faults) { const ks = kindsAt(f); if (ks.length && !ks.includes(f.kind)) f.kind = ks[0]; } };
function setWhere(f: any, v: string) {
  delete f.dev; delete f.point;
  f[v[0] === 'd' ? 'dev' : 'point'] = v.slice(2);
  fit();
}
function addFault() {
  const f = { dev: d0.value.devices[0].id, kind: '' };
  const ks = kindsAt(f);
  f.kind = ks.find((k) => !d0.value.faults.some((x: any) => x.dev === f.dev && x.kind === k)) || ks[0];
  d0.value.faults.push(f);
}

let t: any = null;
let seq = 0;
async function check() {
  const n = ++seq;
  const r = await post('/api/teach/authoring/daq/task', { daq: d0.value, title: props.title }).catch(() => null);
  if (n !== seq || !r) return;
  res.value = r;
  emit('rules', r.rules);
}
const later = () => { clearTimeout(t); t = setTimeout(check, 400); };
watch(() => props.task, later, { deep: true });
onMounted(async () => { lib.value = await get('/api/teach/authoring/daq/library'); check(); });
onBeforeUnmount(() => { clearTimeout(t); seq++; });
</script>

<style scoped>
.own { width: 100%; max-width: 860px; line-height: 1.5; } .own h4 { margin: 18px 0 8px; font-size: 13px; } .own h4:first-child { margin-top: 2px; }
.dev { border: 1px solid var(--el-border-color-lighter); border-radius: 9px; padding: 10px 12px 6px; margin-bottom: 10px; background: var(--hm-surface); }
.dh { display: flex; align-items: center; gap: 8px; } .ty { width: 210px; } .nm { width: 220px; } .grow { flex: 1; }
.fam { float: right; margin-left: 16px; color: var(--hm-text-3); font-size: 11.5px; }
.note { margin: 6px 0 8px; font-size: 12px; color: var(--hm-text-2); } .note b { font-weight: 600; color: var(--hm-idle-ink); }
.net { display: grid; grid-template-columns: repeat(auto-fill, minmax(96px, 1fr)); gap: 8px 10px; }
.net label { display: flex; flex-direction: column; gap: 2px; min-width: 0; } .net label > span { font-size: 11.5px; line-height: 1.4; color: var(--hm-text-2); } .w2 { grid-column: span 2; } .w4 { grid-column: span 4; }
.net :deep(.el-input-number) { width: 100%; } .net :deep(.el-input-number .el-input__inner) { text-align: left; }
.pts { width: 100%; border-collapse: collapse; margin-top: 10px; font-size: 12.5px; }
.pts th { text-align: left; font-weight: 600; font-size: 11.5px; color: var(--hm-text-2); padding: 3px 8px 3px 0; border-bottom: 1px solid var(--el-border-color-lighter); }
.pts td { padding: 2px 8px 2px 0; height: 30px; } .pts tr.off td { color: var(--hm-text-3); } .pts .ck { width: 30px; } .pts th:nth-child(3) { width: 38%; } .pts th:nth-child(4) { width: 104px; }
.u { margin-left: 6px; color: var(--hm-text-3); font-size: 11.5px; }
.mono :deep(input) { font-family: var(--hm-font-mono); font-size: 12px; }
.col { display: flex; flex-direction: column; align-items: flex-start; }
.flt { display: flex; gap: 8px; align-items: center; margin: 6px 0; } .w1 { width: 240px; }
.line { display: flex; flex-wrap: wrap; align-items: center; gap: 7px; font-size: 12.5px; margin-top: 4px; }
.res { margin-top: 16px; padding: 8px 12px; border-radius: 8px; font-size: 12.5px; background: var(--el-fill-color-light); } .res.ok { background: var(--hm-run-soft); color: var(--hm-run-ink); } .res.bad { background: var(--hm-fault-soft); color: var(--hm-fault-ink); }
.res ul { margin: 4px 0 0; padding-left: 18px; }
</style>
