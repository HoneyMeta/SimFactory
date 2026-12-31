<template>
  <div class="rv" data-k="daq-regs">
    <div class="tb">
      <el-select v-model="q.conn" size="small" :placeholder="$t('daq.connection')" class="wc" :disabled="on" data-f="conn"><el-option v-for="c in conns" :key="c.id" :value="c.id" :label="c.name || c.id" /></el-select>
      <el-select v-model="q.area" size="small" class="wa" :disabled="on" data-f="area"><el-option v-for="a in AREAS" :key="a.v" :value="a.v" :label="a.fc + ' ' + areaName(a.v)" /></el-select>
      <label><span>{{ $t('daq.from') }}</span><el-input v-model="q.addr" size="small" class="mono wn" :disabled="on" data-f="addr" /></label>
      <label><span>{{ $t('daq.howMany') }}</span><el-input-number v-model="q.qty" size="small" :min="1" :max="125" :controls="false" class="wn" :disabled="on" data-f="qty" /></label>
      <button class="plc-btn" :class="{ pri: !on }" :disabled="readOnly || (!on && (!q.conn || parseAddr(q.addr) === null))" data-k="daq-look" @click="toggle"><el-icon><component :is="on ? 'VideoPause' : 'VideoPlay'" /></el-icon>{{ $t(on ? 'daq.stopReading' : 'daq.read') }}</button>
      <template v-if="words.length">
        <button class="plc-btn" data-k="daq-remember" @click="remember"><el-icon><Flag /></el-icon>{{ $t('daq.remember') }}</button>
        <el-checkbox v-model="only" size="small" :disabled="!base.length" data-k="daq-only">{{ $t('daq.onlyChanged', [moved.size]) }}</el-checkbox>
        <label v-if="!bits"><span>{{ $t('daq.order32') }}</span><el-select v-model="order" size="small" class="wo" data-f="order"><el-option v-for="o in dq.data.options.orders" :key="o" :value="o" /></el-select></label>
        <span class="tip">{{ mine ? $t('daq.clickField', [mine.name || $t('daq.unnamed')]) : $t('daq.openPointFirst') }}</span>
      </template>
    </div>
    <div v-if="st?.err" class="err" data-k="daq-look-err">{{ st.err }}</div>
    <div v-if="words.length" class="tw" :class="{ off: !on }">
      <table>
        <thead><tr v-if="bits"><th>{{ $t('daq.addr') }}</th><th>{{ $t('daq.value') }}</th><th></th></tr>
          <tr v-else><th>{{ $t('daq.addr') }}</th><th>{{ $t('daq.hex') }}</th><th>{{ $t('daq.bitsHead') }}</th><th class="r">uint16</th><th class="r">int16</th><th class="r">uint32</th><th class="r">int32</th><th class="r">float32</th></tr></thead>
        <tbody>
          <tr v-for="r in rows" :key="r.a" :data-addr="r.a" :class="{ moved: moved.has(r.a), now: fresh[r.a] }">
            <td class="mono a" :title="'0x' + hex(r.a)">{{ r.a }}</td>
            <template v-if="bits"><td class="mono"><button class="c" :class="{ on: at(r.a, 'bool') }" @click="put(r.a, 'bool')">{{ r.w }}</button></td><td></td></template>
            <template v-else>
              <td class="mono h">{{ hex(r.w) }}</td>
              <td class="mono b"><span v-for="g in 4" :key="g" class="ng"><button v-for="k in 4" :key="k" :class="{ one: r.w >> bit(g, k) & 1, ch: base.length && ((r.w ^ base[r.a - start]) >> bit(g, k)) & 1, on: at(r.a, 'bit', bit(g, k)) }" :title="$t('daq.bitN', [bit(g, k)])" :data-bit="bit(g, k)" @click="put(r.a, 'bit', bit(g, k))">{{ (r.w >> bit(g, k)) & 1 }}</button></span></td>
              <td class="r mono"><button class="c" :class="{ on: at(r.a, 'uint16') }" data-t="uint16" @click="put(r.a, 'uint16')">{{ r.w }}</button><small v-if="base.length && base[r.a - start] !== r.w">{{ $t('daq.was', [base[r.a - start]]) }}</small></td>
              <td class="r mono"><button class="c" :class="{ on: at(r.a, 'int16') }" data-t="int16" @click="put(r.a, 'int16')">{{ r.w > 32767 ? r.w - 65536 : r.w }}</button></td>
              <td v-for="t in ['uint32', 'int32', 'float32']" :key="t" class="r mono w32"><button v-if="r.p" class="c" :class="{ on: at(r.a, t) }" :data-t="t" @click="put(r.a, t)">{{ wide(r.p, t) }}</button></td>
            </template>
          </tr>
          <tr v-if="!rows.length"><td :colspan="bits ? 3 : 8" class="none">{{ $t('daq.nothingMoved') }}</td></tr>
        </tbody>
      </table>
    </div>
    <p v-else-if="!st?.err" class="emp">{{ $t(on ? 'daq.lookWait' : conns.length ? 'daq.lookIntro' : 'daq.lookNoConn') }}</p>
  </div>
</template>

<script setup lang="ts">
// Register viewer: a range of registers read once a second, each shown as every data type. For devices without a register map: remember the
// values, operate the device, see what follows. A click on a number (or a bit) fills it into the point whose settings are open.
import { $t } from '../../i18n';
import { computed, onBeforeUnmount, reactive, ref, watch } from 'vue';
import { AREAS, areaName, connFor, device, dq, fill, isBits, look, num, parseAddr, readOnly, target } from './state';

const q = reactive<any>({ conn: '', area: 'HR', addr: '0', qty: 20 });
const order = ref('ABCD'), only = ref(false);
const st = computed(() => dq.st?.look), on = computed(() => !!st.value);
const conns = computed(() => dq.work.conns.filter((c: any) => /^modbus/.test(c.proto)));
/** Start with the device in view: its connection and the registers it has. */
function preset() {
  if (on.value) { Object.assign(q, { conn: st.value.conn, area: st.value.area, addr: String(st.value.addr), qty: st.value.qty }); return; }
  const d = device(dq.dev), c = connFor(d), r = d?.span;
  if (c && /^modbus/.test(c.proto)) q.conn = c.id; else if (!conns.value.some((x: any) => x.id === q.conn)) q.conn = conns.value[0]?.id || '';
  if (r) Object.assign(q, { area: r.area, addr: String(r.from), qty: r.to - r.from + 1 });
}
watch(() => [dq.dev, conns.value.map((c: any) => c.id).join()], preset, { immediate: true });
function toggle() { if (on.value) look(null); else { clear(); look({ conn: q.conn, area: q.area, addr: parseAddr(q.addr), qty: q.qty }); } }
onBeforeUnmount(() => { if (on.value) look(null); });

// the last answer stays on the page after "stop"
const last = ref<any>(null), base = ref<number[]>([]), moved = ref(new Set<number>()), fresh = reactive<Record<number, boolean>>({});
const start = computed(() => last.value?.addr ?? 0), bits = computed(() => isBits(last.value?.area));
const cut = (x: any): number[] => (x?.data ? x.data.match(isBits(x.area) ? /../g : /..../g).map((h: string) => parseInt(h, 16)) : []);
const words = computed(() => cut(last.value));
function clear() { last.value = null; base.value = []; moved.value = new Set(); only.value = false; for (const k of Object.keys(fresh)) delete fresh[+k]; }
watch(st, (x) => {
  if (!x?.data) return;
  const old = words.value, now = cut(x), same = last.value && last.value.addr === x.addr && last.value.area === x.area && old.length === now.length;
  if (!same) clear();
  now.forEach((w, i) => { fresh[x.addr + i] = !!same && old[i] !== w; });
  last.value = { ...x };
  const more = now.map((w, i) => (base.value.length && base.value[i] !== w ? x.addr + i : -1)).filter((a) => a >= 0 && !moved.value.has(a));
  if (more.length) moved.value = new Set([...moved.value, ...more]);
}, { immediate: true });
function remember() { base.value = [...words.value]; moved.value = new Set(); }

const rows = computed(() => words.value.map((w, i) => ({ a: start.value + i, w, p: i + 1 < words.value.length ? [w, words.value[i + 1]] : null })).filter((r) => !only.value || !base.value.length || moved.value.has(r.a)));
const hex = (n: number) => n.toString(16).toUpperCase().padStart(4, '0');
const bit = (g: number, k: number) => 16 - (g - 1) * 4 - k;
const dv = new DataView(new ArrayBuffer(4));
/** Two registers as a 32-bit value in the chosen byte order. */
function wide(p: number[], t: string) {
  let [a, b] = p;
  const sw = (x: number) => ((x & 255) << 8) | (x >> 8);
  if (order.value === 'BADC' || order.value === 'DCBA') { a = sw(a); b = sw(b); }
  if (order.value === 'CDAB' || order.value === 'DCBA') [a, b] = [b, a];
  dv.setUint16(0, a); dv.setUint16(2, b);
  const v = t === 'float32' ? dv.getFloat32(0) : t === 'int32' ? dv.getInt32(0) : dv.getUint32(0);
  return t === 'float32' ? num(v) : String(v);
}
const mine = computed(() => (target.value && !/^(opcua|mqtt)$/.test(target.value.proto || '') ? target.value.p : null));
const at = (a: number, t: string, n = 0) => { const p = mine.value; return !!p && p.area === last.value.area && p.addr === a && p.dtype === t && (t !== 'bit' || p.bit === n) && (!/32$/.test(t) || p.order === order.value); };
function put(a: number, t: string, n = 0) {
  if (!mine.value) return;
  fill({ conn: last.value.conn, area: last.value.area, addr: a, dtype: t, bit: n, order: /32$/.test(t) ? order.value : 'ABCD', ...(t === 'bit' || t === 'bool' ? { scale: 1, offset: 0 } : {}) });
}
</script>

<style scoped>
.rv { display: flex; flex-direction: column; min-height: 0; background: var(--ld-card); border-top: 1px solid var(--hm-surface-3); }
.tb { display: flex; flex-wrap: wrap; align-items: center; gap: 6px 8px; padding: 7px 12px; flex: none; font-size: 11.5px; } .tb label { display: inline-flex; align-items: center; gap: 5px; } .tb label > span { color: var(--hm-text-2); white-space: nowrap; }
.wc { width: 132px; } .wa { width: 142px; } .wn { width: 50px; } .wn :deep(.el-input__wrapper) { padding: 1px 8px; } .wo { width: 84px; } .tb :deep(.el-input-number .el-input__inner) { text-align: left; }
.err { margin: 0 12px 7px; padding: 5px 9px; font-size: 12px; border-radius: 6px; background: var(--hm-fault-soft); color: var(--hm-fault-ink); }
.tip { flex: 1 1 200px; color: var(--hm-text-2); } .emp { margin: 0; padding: 6px 12px 12px; font-size: 12px; line-height: 1.6; color: var(--hm-text-2); }
.tw { flex: 1; min-height: 0; overflow: auto; } .tw.off { opacity: .7; }
table { width: 100%; border-collapse: separate; border-spacing: 0; font-size: 12px; } th { position: sticky; top: 0; z-index: 1; background: var(--hm-surface-3); font-size: 11px; font-weight: 500; color: var(--hm-text-2); text-align: left; padding: 4px 8px; white-space: nowrap; } th.r { text-align: right; }
td { padding: 1px 8px; border-bottom: 1px solid var(--hm-surface-3); white-space: nowrap; } td.r { text-align: right; } .a { font-weight: 600; } .h { color: var(--hm-text-2); }
td small { margin-left: 6px; font-size: 11px; color: var(--hm-amber-ink); font-family: var(--hm-font); }
.moved { background: var(--hm-amber-soft); } .now .h, .now .a { color: var(--hm-setup-ink); }
.c { border: 0; background: none; font: inherit; color: inherit; padding: 2px 4px; border-radius: 4px; cursor: pointer; font-variant-numeric: tabular-nums; } .c:hover { background: var(--ld-hov); box-shadow: 0 0 0 1px var(--ld-ln2); } .c.on { background: var(--ld-acc); color: #fff; }
.w32 { color: var(--hm-text-2); }
.ng { display: inline-block; margin-right: 5px; } .ng button { border: 0; background: none; font: inherit; font-size: 11.5px; padding: 2px 1px; width: 10px; cursor: pointer; color: var(--ld-mu); } .ng button.one { color: var(--ld-tx); font-weight: 600; } .ng button.ch { background: var(--hm-amber); color: #fff; border-radius: 3px; } .ng button:hover { background: var(--ld-hov); color: var(--ld-tx); } .ng button.on { background: var(--ld-acc); color: #fff; border-radius: 3px; }
.none { padding: 10px 12px; color: var(--hm-text-2); }
button:focus-visible { outline: 2px solid var(--ld-acc); outline-offset: -1px; }
</style>
