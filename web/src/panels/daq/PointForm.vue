<template>
  <div class="pf" :data-form="p.id" @click.stop>
    <div class="g">
      <label v-if="freeName" class="w2"><span>{{ $t('daq.pointName') }}</span><el-input v-model.trim="p.name" size="small" maxlength="60" :disabled="readOnly" data-f="name" @input="touch(p)" /></label>
      <label class="w2"><span>{{ $t('daq.connection') }}</span><el-select v-model="p.conn" size="small" :disabled="readOnly" :placeholder="$t('daq.choose')" data-f="conn" @change="touch(p)"><el-option v-for="c in dq.work.conns" :key="c.id" :value="c.id" :label="c.name || c.id" /></el-select></label>
      <label v-if="proto === 'opcua'" class="wa"><span>{{ $t('daq.node') }}</span><el-input v-model.trim="p.node" size="small" class="mono" maxlength="160" placeholder="ns=2;s=…" :disabled="readOnly" data-f="node" @input="touch(p)" /></label>
      <template v-if="proto === 'mqtt'">
        <label class="wa"><span>{{ $t('daq.topic') }}</span><el-input v-model.trim="p.topic" size="small" class="mono" maxlength="160" :disabled="readOnly" data-f="topic" @input="touch(p)" /></label>
        <label class="w2"><span>{{ $t('daq.path') }}</span><el-input v-model.trim="p.path" size="small" class="mono" maxlength="160" :disabled="readOnly" data-f="path" @input="touch(p)" /></label>
      </template>
      <template v-if="!named">
      <label class="w2"><span>{{ $t('daq.area') }}</span><el-select :model-value="p.area" size="small" :disabled="readOnly" data-f="area" @change="setArea"><el-option v-for="a in AREAS" :key="a.v" :value="a.v" :label="a.fc + ' ' + areaName(a.v)" /></el-select></label>
      <label><span>{{ $t('daq.addr') }}</span><el-input v-model="addr" size="small" class="mono" :class="{ 'is-bad': parseAddr(addr) === null }" :disabled="readOnly" data-f="addr" @input="setAddr" /></label>
      <template v-if="!isBits(p.area)">
        <label class="w2"><span>{{ $t('daq.dtype') }}</span><el-select :model-value="p.dtype" size="small" :disabled="readOnly" data-f="dtype" @change="setType"><el-option v-for="t in DTYPES" :key="t" :value="t" :label="dtypeName(t)" /></el-select></label>
        <label v-if="regs(p.dtype) > 1"><span>{{ $t('daq.order') }}</span><el-select v-model="p.order" size="small" :disabled="readOnly" data-f="order" @change="touch(p)"><el-option v-for="o in dq.data.options.orders" :key="o" :value="o" /></el-select></label>
        <label v-if="p.dtype === 'bit'"><span>{{ $t('daq.bitNo') }}</span><el-input-number v-model="p.bit" size="small" :min="0" :max="15" :controls="false" :disabled="readOnly" data-f="bit" @change="touch(p)" /></label>
      </template>
      </template>
      <template v-if="named || (!isBits(p.area) && p.dtype !== 'bit')">
        <label><span>{{ $t('daq.scale') }}</span><el-input v-model="scale" size="small" class="mono" :class="{ 'is-bad': !fin(scale) }" :disabled="readOnly" data-f="scale" @input="setNum('scale', scale)" /></label>
        <label><span>{{ $t('daq.offset') }}</span><el-input v-model="offset" size="small" class="mono" :class="{ 'is-bad': !fin(offset) }" :disabled="readOnly" data-f="offset" @input="setNum('offset', offset)" /></label>
      </template>
      <label><span>{{ $t('daq.unit') }}</span><el-input v-model="p.unit" size="small" maxlength="16" :disabled="readOnly" data-f="unit" @input="touch(p)" /></label>
      <label v-if="proto !== 'mqtt'"><span>{{ $t('daq.period') }}</span><el-select v-model="p.period_ms" size="small" :disabled="readOnly" data-f="period" @change="touch(p)"><el-option v-for="x in periods" :key="x" :value="x" :label="x < 1000 ? x + ' ms' : x / 1000 + ' s'" /></el-select></label>
    </div>
    <div class="foot">
      <!-- how the value comes about: bytes, number, scale, offset -->
      <span v-if="s?.raw && s.q !== 'bad'" class="how mono" data-k="daq-how"><b>{{ s.raw }}</b><template v-if="!named || p.scale !== 1 || p.offset"><i>→</i>{{ num(s.x) }}</template><template v-if="p.scale !== 1"> × {{ p.scale }}</template><template v-if="p.offset"> {{ p.offset < 0 ? '−' : '+' }} {{ Math.abs(p.offset) }}</template><template v-if="p.scale !== 1 || p.offset"> = {{ num(s.v) }}</template> {{ p.unit }}</span>
      <span v-else class="muted">{{ !p.conn ? $t('daq.chooseConn') : named && !(proto === 'mqtt' ? p.path : p.node) ? $t(proto === 'mqtt' ? 'daq.pickField' : 'daq.pickNode') : $t('daq.noBytes') }}</span>
      <button v-if="!readOnly" class="plc-btn st" data-k="daq-del" @click="remove('points', p.id)"><el-icon><Delete /></el-icon>{{ $t('daq.delPoint') }}</button>
    </div>
  </div>
</template>

<script setup lang="ts">
// Settings of one collected point, opened below its row.
import { $t } from '../../i18n';
import { computed, ref, watch } from 'vue';
import { AREAS, areaName, connOf, dq, DTYPES, dtypeName, isBits, num, parseAddr, readOnly, regs, remove, touch } from './state';

const props = defineProps<{ p: any; s?: any; freeName?: boolean }>();
const addr = ref(String(props.p.addr)), scale = ref(String(props.p.scale)), offset = ref(String(props.p.offset));
const periods = computed(() => [...new Set([100, 200, 500, 1000, 2000, 5000, 10000, 60000, props.p.period_ms])].sort((a, b) => a - b));
const proto = computed(() => connOf(props.p.conn)?.proto || ''), named = computed(() => proto.value === 'opcua' || proto.value === 'mqtt');
const fin = (x: string) => x.trim() !== '' && isFinite(Number(x));
// the point can be filled in from outside: a click in the register viewer
watch(() => props.p.addr, (n) => { if (parseAddr(addr.value) !== n) addr.value = String(n); });
watch(() => [props.p.scale, props.p.offset], ([a, b]) => { if (Number(scale.value) !== a) scale.value = String(a); if (Number(offset.value) !== b) offset.value = String(b); });
function setAddr() { const n = parseAddr(addr.value); if (n !== null && n !== props.p.addr) { props.p.addr = n; touch(props.p); } }
function setNum(k: 'scale' | 'offset', x: string) { if (fin(x) && Number(x) !== props.p[k]) { props.p[k] = Number(x); touch(props.p); } }
function setArea(v: string) { props.p.area = v; if (isBits(v)) props.p.dtype = 'bool'; else if (props.p.dtype === 'bool') props.p.dtype = 'uint16'; if (isBits(v)) noScale(); touch(props.p); }
function setType(v: string) { props.p.dtype = v; if (regs(v) === 1) props.p.order = 'ABCD'; if (v === 'bit') noScale(); touch(props.p); }
/** A single bit has no scale: do not leave one behind in a field that is no longer shown. */
function noScale() { props.p.scale = 1; props.p.offset = 0; scale.value = '1'; offset.value = '0'; }
</script>

<style scoped>
.pf { padding: 10px 12px 11px 24px; cursor: default; }
.g { display: grid; grid-template-columns: repeat(auto-fill, minmax(92px, 1fr)); gap: 9px 10px; }
.g label { display: flex; flex-direction: column; gap: 3px; min-width: 0; } .g label > span { font-size: 11.5px; color: var(--hm-text-2); } .w2 { grid-column: span 2; } .wa { grid-column: 1 / -1; }
.g :deep(.el-input-number) { width: 100%; } .g :deep(.el-input-number .el-input__inner) { text-align: left; }
.is-bad :deep(.el-input__wrapper) { box-shadow: 0 0 0 1px var(--hm-fault) inset; }
.foot { display: flex; align-items: center; justify-content: space-between; gap: 10px; margin-top: 10px; font-size: 12px; }
.how { color: var(--hm-text-2); line-height: 1.6; overflow-wrap: anywhere; } .how b { font-weight: 600; color: var(--ld-tx); } .how i { font-style: normal; margin: 0 6px; color: var(--ld-mu); }
</style>
