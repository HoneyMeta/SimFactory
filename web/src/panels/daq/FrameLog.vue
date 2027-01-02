<template>
  <div class="fl" data-k="daq-frames">
    <div class="fb">
      <el-select v-model="conn" size="small" clearable :placeholder="$t('daq.allConns')" style="width: 170px"><el-option v-for="c in dq.work.conns" :key="c.id" :value="c.id" :label="c.name || c.id" /><el-option v-if="dq.data.platform" :value="UP" :label="dq.data.platform.label" /></el-select>
      <el-checkbox v-model="hold" size="small" data-k="daq-hold">{{ $t('daq.hold') }}</el-checkbox>
      <span class="muted">{{ $t('daq.clickFrame') }}</span>
    </div>
    <div class="fx">
      <div class="ls">
        <button v-for="f in list" :key="f.n" class="fr mono" :class="[f.dir, { on: sel?.n === f.n }]" :data-frame="f.dir" @click="pick(f)">
          <span class="tm">{{ f.t.toFixed(2) }}</span><span class="dr">{{ f.dir === 'tx' ? $t('daq.tx') : f.dir === 'rx' ? $t('daq.rx') : '!' }}</span>
          <span v-if="f.dir === 'err'" class="er">{{ f.text }}</span><span v-else-if="f.op" class="by"><b>{{ f.op }}</b> {{ f.sum }}</span><span v-else class="by">{{ f.hex }}</span><span v-if="f.ms != null && f.dir === 'rx'" class="ms">{{ f.ms }} ms</span></button>
        <div v-if="!list.length" class="muted emp">{{ $t('daq.noFrames') }}</div>
      </div>
      <!-- the bytes of the chosen message, part by part -->
      <div v-if="sel?.op" class="dt" data-k="daq-body"><b class="mono">{{ sel.op }}</b> <span class="mono sm">{{ sel.sum }}</span><pre v-if="sel.body" class="mono">{{ body }}</pre></div>
      <div v-else-if="sel" class="dt" data-k="daq-parts">
        <div v-for="(p, i) in parts" :key="i" class="pt"><b class="mono" :class="'c' + p.c">{{ p.hex }}</b><span>{{ p.label }}</span><em class="mono">{{ p.val }}</em></div>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
// Messages between the gateway and the devices: Modbus requests and answers as bytes, OPC UA services and MQTT packets by name; click one
// to see what each byte means or what is in it.
import { $t } from '../../i18n';
import { computed, ref, shallowRef, watch } from 'vue';
import { dq, UP } from './state';

const conn = ref(''), hold = ref(false), sel = shallowRef<any>(null), kept = shallowRef<any[]>([]);
const list = computed(() => (hold.value ? kept.value : dq.frames).filter((f: any) => !conn.value || f.conn === conn.value).slice(-80).reverse());
watch(hold, (on) => { if (on) kept.value = dq.frames.slice(); }, { flush: 'sync' });
function pick(f: any) { sel.value = f; hold.value = true; }     // choosing a message stops the list, or it would run away
const body = computed(() => { try { return JSON.stringify(JSON.parse(sel.value.body), null, 2); } catch { return sel.value.body; } });
const parts = computed(() => {
  const f = sel.value;
  if (!f?.hex) return f?.text ? [{ c: 0, hex: '', label: f.text, val: '' }] : [];
  const b: string[] = f.hex.split(' '), out: any[] = [];
  let i = 0;
  const cut = (n: number, c: number, key: string, val?: (x: string[]) => any) => { const x = b.slice(i, i + n); i += n; if (x.length) out.push({ c, hex: x.join(' '), label: $t(`daq.f_${key}`), val: val ? val(x) : '' }); };
  const int = (x: string[]) => parseInt(x.join(''), 16);
  // a serial frame ends with a checksum and has no header; the connection may have been changed since, so look at the bytes
  const tcp = b.length >= 8 && b[2] === '00' && b[3] === '00' && parseInt(b[4] + b[5], 16) === b.length - 6;
  if (tcp) { cut(2, 1, 'tid', int); cut(2, 1, 'proto'); cut(2, 1, 'len', int); }
  cut(1, 2, tcp ? 'unit' : 'station', int);
  const fc = int([b[i]]), end = b.length - (tcp ? 0 : 2);
  cut(1, 3, fc > 127 ? 'excfc' : 'fc', (x) => (fc > 127 ? '0x' + x[0] : $t(`daq.fcName${fc}`)));
  if (fc > 127) cut(1, 5, 'exc', int);
  else if (f.dir === 'tx') { cut(2, 4, 'addr', int); cut(2, 4, 'qty', int); }
  else { cut(1, 4, 'count', int); cut(end - i, 5, 'data'); }
  if (!tcp) cut(2, 1, 'crc');
  return out;
});
</script>

<style scoped>
.fl { display: flex; flex-direction: column; min-height: 0; background: var(--ld-card); }
.fb { display: flex; align-items: center; gap: 12px; padding: 4px 12px 7px; flex: none; font-size: 11.5px; }
.fx { flex: 1; min-height: 0; display: flex; border-top: 1px solid var(--hm-surface-3); }
.ls { flex: 1; min-width: 0; overflow: auto; padding: 3px 0; } .emp { padding: 12px; font-size: 12px; }
.fr { display: flex; align-items: baseline; gap: 9px; width: 100%; border: 0; background: none; padding: 1.5px 12px; font-size: 11.5px; line-height: 1.6; text-align: left; cursor: pointer; color: var(--ld-tx); } .fr:hover { background: var(--ld-hov); } .fr.on { background: var(--ld-selbg); }
.tm { color: var(--ld-mu); min-width: 50px; text-align: right; } .dr { min-width: 26px; font-weight: 600; font-family: var(--hm-font); } .tx .dr { color: var(--hm-setup-ink); } .rx .dr { color: var(--hm-run-ink); } .err .dr, .er { color: var(--hm-fault-ink); } .er { font-family: var(--hm-font); }
.by { flex: 1; min-width: 0; overflow-wrap: anywhere; } .ms { color: var(--ld-mu); white-space: nowrap; }
.dt { flex: 0 0 min(330px, 48%); overflow: auto; border-left: 1px solid var(--ld-ln); padding: 7px 12px; font-size: 12px; }
pre { margin: 6px 0 0; font-size: 11.5px; line-height: 1.55; white-space: pre-wrap; overflow-wrap: anywhere; user-select: text; } .sm { color: var(--hm-text-2); overflow-wrap: anywhere; }
.pt { display: grid; grid-template-columns: minmax(62px, auto) 1fr auto; gap: 9px; align-items: baseline; padding: 2px 0; } .pt span { color: var(--hm-text-2); } .pt em { font-style: normal; }
.pt b { font-weight: 600; font-size: 11.5px; padding: 0 5px; border-radius: 4px; max-width: 130px; overflow-wrap: anywhere; justify-self: start; }
.c0 { display: none; } .c1 { background: var(--hm-surface-3); color: var(--hm-text-2); } .c2 { background: var(--hm-amber-soft); color: var(--hm-amber-ink); } .c3 { background: var(--hm-setup-soft); color: var(--hm-setup-ink); } .c4 { background: var(--hm-idle-soft); color: var(--hm-idle-ink); } .c5 { background: var(--hm-run-soft); color: var(--hm-run-ink); }
button:focus-visible { outline: 2px solid var(--ld-acc); outline-offset: -2px; }
</style>
