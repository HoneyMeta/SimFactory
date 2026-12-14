<template>
  <div class="vp-card wo-sec" data-k="wo-checkout">
    <div class="sec-h"><b>{{ $t('workOrder.checkout') }}</b><span class="vp-small vp-muted">{{ $t('workOrder.checkoutHint') }}</span></div>
    <div class="vp-row wrap pj-co-bar">
      <span class="pj-co-plc" :class="plcRun ? 'run' : 'stop'" data-k="wo-plc-state">PLC {{ io?.plc || '—' }}</span>
      <el-button v-if="!plcRun" size="small" type="primary" plain :loading="busy === 'plc'" :disabled="!io?.plc" data-k="wo-plc-run" @click="plc('run')">{{ $t('workOrder.plcRun') }}</el-button>
      <el-button v-else size="small" plain :loading="busy === 'plc'" data-k="wo-plc-stop" @click="plc('stop')">{{ $t('workOrder.plcStop') }}</el-button>
      <span class="vp-small vp-muted">{{ $t('workOrder.checkoutMarked', [marked, rows.length]) }}</span>
    </div>
    <div v-if="warn" class="vp-small pj-co-warn" data-k="wo-co-warn">{{ warn }}</div>
    <!-- one block per point (the lesson panel is narrow): the point, then what to do, the PLC lamp, the field device and the verdict -->
    <div v-for="r in rows" :key="r.name" class="pj-co-row" :data-io="r.name">
      <div class="pj-co-h"><b class="mono">{{ r.addr || '' }}</b> <template v-if="!String(r.label || '').includes(r.name)">{{ r.name }} </template><span class="vp-muted">{{ r.label }}</span></div>
      <div class="pj-co-c">
        <el-button v-if="r.dir === 'in'" size="small" :type="r.actuated ? 'warning' : ''" plain :disabled="!!busy || plcRun" :data-k="'wo-io-act-' + r.name" @click="actuate(r)">
          {{ r.actuated ? $t('workOrder.coRelease') : $t('workOrder.coActuate') }}</el-button>
        <el-button v-else size="small" :type="r.forced ? 'warning' : ''" plain :disabled="!!busy || plcRun" :data-k="'wo-io-force-' + r.name" @click="force(r)">
          {{ r.forced ? $t('workOrder.coUnforce') : $t('workOrder.coForce') }}</el-button>
        <span class="pj-co-led" :class="{ on: r.plc }" :title="$t('workOrder.coPlcLamp')" />
        <span class="vp-small vp-muted">{{ $t('workOrder.coPlcLamp') }}</span>
        <span v-if="r.dir === 'out'" class="vp-small" :class="r.field ? 'vp-pass' : 'vp-muted'">{{ $t('workOrder.coField') }}: {{ r.field ? $t('workOrder.coMoving') : $t('workOrder.coStill') }}</span>
        <span class="vp-grow" />
        <span class="pj-co-mark">
          <button :class="{ on: r.mark === 'ok' }" :disabled="!!busy" :data-k="'wo-io-ok-' + r.name" @click="mark(r, 'ok')">{{ $t('workOrder.ioOk') }}</button>
          <button :class="{ on: r.mark === 'bad', bad: true }" :disabled="!!busy" :data-k="'wo-io-bad-' + r.name" @click="mark(r, 'bad')">{{ $t('workOrder.ioBad') }}</button>
        </span>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
// 7.0 S11 I/O checkout of a safety work order: with the PLC in STOP, operate each input's field device and watch the PLC input lamp,
// force each output and watch the field device move; mark every point right / wrong; then switch the PLC to RUN.
import { $t } from '../../i18n';
import { computed, onBeforeUnmount, ref } from 'vue';
import { get, post } from '../../api';
import { poll } from './util';

const props = defineProps<{ aid: number }>();
const emit = defineEmits<{ (e: 'changed'): void }>();
const io = ref<any>(null);
const busy = ref('');
const warn = ref('');
const rows = computed<any[]>(() => io.value?.rows || []);
const plcRun = computed(() => String(io.value?.plc || '').toUpperCase() === 'RUN');
const marked = computed(() => rows.value.filter((r: any) => r.mark).length);
const url = (x: string) => `/api/teach/assignments/${props.aid}/wo/${x}`;

async function load() { io.value = await get(url('io'), true).catch(() => io.value); }
const stop = poll(load, 2000);
onBeforeUnmount(() => stop());

async function act(name: string, fn: () => Promise<any>) {
  busy.value = name;
  try { return await fn(); } finally { busy.value = ''; }
}
async function actuate(r: any) {
  await act('io', async () => { io.value = await post(url('io_actuate'), { name: r.name, on: !r.actuated }); });
  emit('changed');
}
async function force(r: any) {
  await act('io', async () => {
    const x = await post(url('io_force'), { name: r.name, value: r.forced ? null : true });
    warn.value = x.warn || '';
    io.value = x;
  });
  emit('changed');
}
async function mark(r: any, result: 'ok' | 'bad') {
  await act('io', async () => { await post(url('io_check'), { name: r.name, result }); r.mark = result; });
  emit('changed');
}
async function plc(action: 'run' | 'stop') {
  await act('plc', async () => { await post(url('plc'), { action }); await load(); });
  emit('changed');
}
</script>

<style scoped>
.sec-h { display: flex; align-items: baseline; gap: 8px; margin-bottom: 6px; flex-wrap: wrap; }
.wrap { flex-wrap: wrap; }
.pj-co-bar { gap: 8px; align-items: center; margin-bottom: 6px; }
.pj-co-plc { font-size: 12px; font-weight: 600; padding: 1px 8px; border-radius: 10px; border: 1px solid var(--el-border-color); }
.pj-co-plc.run { border-color: var(--el-color-success); color: var(--el-color-success); }
.pj-co-plc.stop { border-color: var(--el-color-warning); color: var(--el-color-warning); }
.pj-co-warn { padding: 4px 8px; margin-bottom: 6px; border-radius: 4px; background: var(--el-color-danger-light-9); color: var(--el-color-danger); border: 1px solid var(--el-color-danger-light-5); }
.pj-co-row { padding: 5px 0; border-top: 1px solid var(--el-border-color-lighter); font-size: 12px; }
.pj-co-h { margin-bottom: 3px; }
.pj-co-c { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
.pj-co-led { display: inline-block; width: 12px; height: 12px; border-radius: 50%; background: #cbd5e1; border: 1px solid #64748b; }
.pj-co-led.on { background: #22c55e; border-color: #15803d; box-shadow: 0 0 6px 1px rgba(34, 197, 94, 0.6); }
.pj-co-mark { display: inline-flex; border: 1px solid var(--el-border-color); border-radius: 4px; overflow: hidden; }
.pj-co-mark button { white-space: nowrap; border: 0; background: var(--el-fill-color-blank); font-size: 11.5px; padding: 2px 8px; cursor: pointer; color: var(--el-text-color-regular); }
.pj-co-mark button + button { border-left: 1px solid var(--el-border-color); }
.pj-co-mark button.on { background: var(--el-color-success-light-8); color: var(--el-color-success); font-weight: 600; }
.pj-co-mark button.on.bad { background: var(--el-color-danger-light-8); color: var(--el-color-danger); }
.mono { font-family: Consolas, monospace; }
</style>
