<template>
  <div class="dv" data-k="daq-devices">
    <div v-if="dq.data.devices.length > 1 || pl" class="pick" role="tablist">
      <button v-for="x in dq.data.devices" :key="x.id" role="tab" :aria-selected="x.id === dq.dev" :class="{ on: x.id === dq.dev }" :data-dev="x.id" @click="dq.dev = x.id">{{ x.label }}</button>
      <button v-if="pl" role="tab" :aria-selected="dq.dev === PLAT" :class="{ on: dq.dev === PLAT }" :data-dev="PLAT" @click="dq.dev = PLAT"><el-icon><MostlyCloudy /></el-icon>{{ $t('daq.platform') }}</button>
    </div>
    <!-- the platform: what its operator hands out to somebody who wants to connect a gateway -->
    <div v-if="pl && dq.dev === PLAT" class="body" data-k="daq-platform">
      <h4 class="t0">{{ pl.label }}</h4>
      <p class="desc">{{ $t('daq.platDesc') }}</p>
      <h4>{{ $t('daq.platAccess') }}</h4>
      <dl class="net" data-k="daq-net"><template v-for="[k, v] in access" :key="k"><dt>{{ k }}</dt><dd class="mono">{{ v }}</dd></template></dl>
      <h4>{{ $t('daq.platNeeds') }}</h4>
      <ul class="need"><li>{{ $t('daq.platEvery', [pl.every_s]) }}</li><li v-if="pl.hold_h">{{ $t('daq.platHold', [pl.hold_h]) }}</li></ul>
      <h4>{{ $t('daq.platMsg') }}</h4>
      <pre class="mono">{{ sample }}</pre>
      <p class="note">{{ $t('daq.platTs') }}</p>
    </div>
    <div v-if="d" class="body">
      <!-- the instrument itself: its own display is the reference for the collected values -->
      <div class="face" :class="{ off: !live?.power }" data-k="daq-face">
        <div class="fh"><b>{{ d.label }}</b><span>{{ d.type }}</span></div>
        <div class="lcd" :style="{ '--u': unitW }"><div v-for="x in d.panel" :key="x.key" class="ln" :data-reading="x.key"><span>{{ x.label }}</span><b class="mono">{{ show(x) }}</b><em>{{ x.unit }}</em></div></div>
        <div v-if="d.ops.length" class="ops" :class="{ many: d.ops.length > 4 }"><button v-for="o in d.ops" :key="o.op" :disabled="readOnly" :data-op="o.op" @click="operate(d.id, o.op)">{{ o.label }}</button></div>
      </div>
      <div v-if="d.site?.length" class="site" data-k="daq-site">
        <h4>{{ $t('daq.onSite') }}</h4>
        <div v-for="x in d.site" :key="x.key" class="si" :data-site="x.key">
          <span>{{ x.label }}</span>
          <span v-if="x.kind === 'switch'" class="act pw"><small>{{ $t(siteOf(d, x) ? 'daq.powerOn' : 'daq.powerOff') }}</small><el-switch :model-value="!!siteOf(d, x)" size="small" :disabled="readOnly" :aria-label="x.label" @update:model-value="(v: any) => setSite(d, x, v ? 1 : 0)" /></span>
          <el-input-number v-else-if="x.kind === 'number'" :model-value="siteOf(d, x)" size="small" :min="1" :max="247" :disabled="readOnly" @update:model-value="(v: any) => v && setSite(d, x, v)" />
          <el-select v-else-if="x.kind === 'baud'" :model-value="siteOf(d, x)" size="small" :disabled="readOnly" @update:model-value="(v: any) => setSite(d, x, v)"><el-option v-for="b in dq.data.options.bauds" :key="b" :value="b" /></el-select>
          <span v-else class="act"><small v-if="siteOf(d, x)" class="ok"><el-icon><Select /></el-icon>{{ x.done }}</small><button v-else class="plc-btn" :disabled="readOnly" @click="setSite(d, x, 1)">{{ x.do }}</button></span>
        </div>
      </div>
      <p class="desc">{{ d.desc }}</p>
      <h4>{{ $t('daq.comm') }}</h4>
      <dl class="net" data-k="daq-net"><template v-for="[k, v] in net" :key="k"><dt>{{ k }}</dt><dd class="mono">{{ v }}</dd></template></dl>
      <h4>{{ d.book || $t(d.space ? 'daq.space' : d.fields ? 'daq.messages' : 'daq.regMap') }}</h4>
      <p v-for="(n, i) in d.notes" :key="i" class="note">{{ n }}</p>
      <NodeTree v-if="d.space" :space="d.space" :live="live?.nodes" />
      <TopicView v-else-if="d.fields" :d="d" />
      <table v-if="d.ranges?.length" class="regs" data-k="daq-ranges">
        <thead><tr><th>{{ $t('daq.fc') }}</th><th>{{ $t('daq.area') }}</th><th>{{ $t('daq.addr') }}</th></tr></thead>
        <tbody><tr v-for="(r, i) in d.ranges" :key="i"><td class="mono">0{{ r.fc }}</td><td>{{ areaName(r.area) }}</td><td class="mono">{{ r.from }} – {{ r.to }}</td></tr></tbody>
      </table>
      <table v-if="d.regs.length" class="regs">
        <thead><tr><th>{{ $t('daq.fc') }}</th><th>{{ $t('daq.addr') }}</th><th>{{ $t('daq.content') }}</th><th>{{ $t('daq.format') }}</th></tr></thead>
        <tbody>
          <tr v-for="r in d.regs" :key="r.key" :data-reg="r.key">
            <td class="mono" :title="areaName(r.area)">0{{ r.fc }}</td><td class="mono">{{ r.addr }}</td>
            <td>{{ r.label }}<small v-if="r.note">{{ r.note }}</small>
              <small v-if="r.enum">{{ pairs(r.enum) }}</small><small v-for="(v, k) in r.bits || {}" :key="k">{{ $t('daq.bitN', [k]) }}{{ $t('daq.colon') }}{{ v }}</small></td>
            <td><span class="mono">{{ r.dtype === 'bool' ? $t('daq.oneBit') : r.dtype }}</span><small v-if="r.n > 1" class="mono">{{ r.order }}</small>
              <small v-if="r.scale !== 1 || r.offset || r.unit" class="mono">{{ r.scale !== 1 ? '× ' + r.scale : '' }}{{ r.offset ? ' + ' + r.offset : '' }} {{ r.unit }}</small></td>
          </tr>
        </tbody>
      </table>
    </div>
  </div>
</template>

<script setup lang="ts">
// Field devices of the task: the display on the instrument, how to reach it, and what it offers: the register map as printed in the
// manual, the address space of an OPC UA server, the messages of an MQTT device.
import { $t } from '../../i18n';
import { computed } from 'vue';
import NodeTree from './NodeTree.vue';
import TopicView from './TopicView.vue';
import { areaName, device, dq, operate, PLAT, protoName, readOnly, setSite, siteOf } from './state';

const d = computed(() => device(dq.dev));
const pl = computed(() => dq.data.platform);
const access = computed(() => { const n = pl.value.net; return [[$t('daq.host'), n.ip], [$t('daq.port'), n.port], [$t('daq.client'), n.client], [$t('daq.user'), n.user], [$t('daq.password'), n.password], [$t('daq.topic'), n.topic]]; });
const sample = computed(() => { const p = dq.data.task.points[0]?.name; return `{\n  "ts": ${pl.value.epoch * 1000},\n  "values": {\n    "${p}": 12.34,\n    …\n  }\n}`; });
const live = computed(() => dq.st?.devices?.[dq.dev]);
const unitW = computed(() => Math.max(42, ...(d.value?.panel || []).map((x: any) => 6 + 5.6 * String(x.unit || '').length)) + 'px');      // room for the longest unit, the same in every line
const pairs = (e: any) => Object.entries(e).map(([k, v]) => `${k} ${v}`).join(' · ');
function show(x: any) {
  const v = live.value?.panel?.[x.key];
  if (v === undefined || v === null) return '';
  if (x.enum) return x.enum[String(v)] ?? x.enum[String(Math.round(v))] ?? v;
  return x.bool ? (v ? $t('daq.yes') : $t('daq.no')) : Number(v).toFixed(x.dec);
}
const net = computed(() => {
  const n = d.value?.net || {}, pr = d.value?.proto;
  const login = n.user ? [[$t('daq.user'), n.user], [$t('daq.password'), n.password]] : [[$t('daq.login'), $t('daq.anonymousOk')]];
  if (pr === 'opcua') return [[$t('daq.protocol'), protoName(pr)], [$t('daq.host'), n.ip], [$t('daq.port'), n.port], ...login];
  if (pr === 'mqtt') return [[$t('daq.protocol'), protoName(pr)], [$t('daq.broker'), n.ip], [$t('daq.port'), n.port], ...login, [$t('daq.topic'), n.topic], [$t('daq.sends'), $t('daq.everyNs', [d.value.every_s])]];
  return n.com ? [[$t('daq.com'), n.com], [$t('daq.station'), n.unit ?? 1], [$t('daq.baud'), n.baud ?? 9600], [$t('daq.parity'), $t('daq.parity' + (n.parity || 'N'))], [$t('daq.bits'), '8'], [$t('daq.stop'), n.stop ?? 1], [$t('daq.protocol'), $t('daq.rtu')]]
    : [[$t('daq.host'), n.ip], [$t('daq.port'), n.port ?? 502], [$t('daq.unitId'), n.unit ?? 1], [$t('daq.protocol'), $t('daq.tcp')]];
});
</script>

<style scoped>
.dv { display: flex; flex-direction: column; min-height: 0; background: var(--ld-card); }
.pick { display: flex; flex-wrap: wrap; gap: 5px; padding: 9px 12px; border-bottom: 1px solid var(--ld-ln); flex: none; }
.pick button { border: 1px solid var(--ld-ln); background: var(--ld-card); border-radius: 14px; padding: 3px 11px; font: inherit; font-size: 12px; cursor: pointer; color: var(--hm-text-2); }
.pick .el-icon { margin-right: 4px; vertical-align: -2px; } .pick button:hover { border-color: var(--el-color-primary-light-5); } .pick button.on { background: var(--ld-selbg); border-color: var(--ld-acc); color: var(--hm-setup-ink); font-weight: 600; }
.body { flex: 1; min-height: 0; overflow: auto; padding: 12px; scrollbar-gutter: stable; }
.face { border-radius: 10px; padding: 10px 11px 11px; background: linear-gradient(#e9edf2, #d9dfe7); box-shadow: inset 0 0 0 1px #c3ccd7, inset 0 1px 0 1px #fff; }
.fh { display: flex; align-items: baseline; justify-content: space-between; gap: 8px; margin-bottom: 7px; font-size: 12px; color: #2c3a4d; } .fh span { font-size: 11px; color: #56657a; }
.lcd { background: var(--hmi-lcd); border-radius: 6px; padding: 7px 11px; box-shadow: inset 0 2px 5px rgba(0, 0, 0, .5); }
.ln { display: grid; grid-template-columns: minmax(48px, 1fr) auto var(--u); align-items: baseline; gap: 7px; padding: 2.5px 0; } .ln + .ln { border-top: 1px solid rgba(255, 255, 255, .07); }
.ln span { min-width: 0; overflow-wrap: anywhere; font-size: 11.5px; color: var(--hmi-lcd-mu); } .ln b { font-size: 16px; font-weight: 600; letter-spacing: .02em; color: var(--hmi-lcd-tx); font-variant-numeric: tabular-nums; min-height: 21px; } .ln em { font-style: normal; font-size: 11px; color: var(--hmi-lcd-mu); }
.dq:not(.wide) .ln { gap: 4px; grid-template-columns: minmax(40px, 1fr) auto var(--u); } .dq:not(.wide) .ln b { font-size: 13px; letter-spacing: 0; } .dq:not(.wide) .lcd { padding: 6px 8px; }
.face.off .lcd { filter: brightness(.6); }
.ops { display: flex; gap: 7px; margin-top: 9px; } .ops.many { display: grid; grid-template-columns: repeat(auto-fit, minmax(118px, 1fr)); } .ops button { flex: 1; border: 1px solid #b4bfcc; border-radius: 6px; background: linear-gradient(#fff, #edf1f5); padding: 5px 8px; font: inherit; font-size: 12px; cursor: pointer; color: #2c3a4d; } .ops button:active:not(:disabled) { background: #dde4ec; } .ops button:disabled { opacity: .5; cursor: default; }
.site { margin-top: 10px; padding: 9px 11px 10px; border: 1px solid var(--ld-ln); border-radius: 10px; } .site h4 { margin: 0 0 5px; }
.si { display: flex; align-items: center; justify-content: space-between; gap: 10px; min-height: 30px; font-size: 12px; } .si + .si { border-top: 1px solid var(--hm-surface-3); } .si > span:first-child { color: var(--hm-text-2); } .si :deep(.el-input-number) { width: 104px; } .si :deep(.el-select) { width: 104px; }
.pw { display: inline-flex; align-items: center; gap: 8px; } .pw small { font-size: 12px; color: var(--hm-text-2); }
.act .ok { display: inline-flex; align-items: center; gap: 4px; font-size: 12px; color: var(--hm-run-ink); }
.desc { margin: 9px 0 0; font-size: 12px; line-height: 1.6; color: var(--hm-text-2); }
h4 { margin: 15px 0 6px; font-size: 12.5px; } .t0 { margin-top: 2px; font-size: 14px; }
.need { margin: 0; padding-left: 18px; font-size: 12px; line-height: 1.7; } pre { margin: 0 0 7px; padding: 8px 11px; border-radius: 8px; background: var(--hm-surface-3); font-size: 11.5px; line-height: 1.55; white-space: pre-wrap; user-select: text; }
.net { display: grid; grid-template-columns: auto 1fr; gap: 3px 14px; margin: 0; font-size: 12px; } dt { color: var(--hm-text-2); } dd { margin: 0; user-select: text; overflow-wrap: anywhere; }
.note { margin: 0 0 5px; font-size: 12px; line-height: 1.6; color: var(--hm-amber-ink); background: var(--hm-amber-soft); border-radius: 6px; padding: 5px 9px; }
.regs { width: 100%; border-collapse: collapse; font-size: 12px; margin-top: 8px; } .regs th { text-align: left; font-weight: 500; font-size: 11px; color: var(--hm-text-2); padding: 4px 6px; border-bottom: 1px solid var(--ld-ln2); white-space: nowrap; }
.regs td { padding: 5px 6px; border-bottom: 1px solid var(--hm-surface-3); vertical-align: top; user-select: text; } .regs small { display: block; font-size: 11px; line-height: 1.5; color: var(--hm-text-2); }
button:focus-visible { outline: 2px solid var(--ld-acc); outline-offset: 1px; }
</style>
