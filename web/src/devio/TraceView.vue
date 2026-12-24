<template>
  <!-- Packet trace of one connection (F5): on / off, pause, filter, decoded text, export CSV / pcap; plus the connection log. -->
  <div class="tv">
    <div class="tv-bar">
      <el-select v-model="cid" size="small" filterable :placeholder="$t('devio.pickConnection')" style="width:220px" data-k="trace-conn">
        <el-option v-for="c in conns" :key="c.id || c" :value="c.id || c" :label="c.label && c.label !== c.id ? `${c.id} · ${c.label}` : (c.id || c)" />
      </el-select>
      <template v-if="cid">
        <el-select v-model="minutes" size="small" style="width:96px" :disabled="!manage"><el-option v-for="m in [1, 2, 5, 10]" :key="m" :value="m" :label="$t('devio.nMin', [m])" /></el-select>
        <el-button size="small" :type="on ? 'warning' : 'primary'" :disabled="!manage" data-k="trace-toggle" @click="toggle">{{ on ? $t('devio.traceStop') : $t('devio.traceStart') }}</el-button>
        <el-button size="small" @click="paused = !paused">{{ paused ? $t('devio.resume') : $t('devio.pause') }}</el-button>
        <el-button size="small" @click="clearView">{{ $t('devio.clearView') }}</el-button>
        <el-input v-model="filter" size="small" clearable :placeholder="$t('devio.filterHexText')" style="width:180px" />
        <span class="grow" />
        <span v-if="on" class="tag-st st-run small">{{ $t('devio.recordingUntil', [untilText]) }}</span>
        <el-button size="small" @click="exp('csv')">CSV</el-button>
        <el-button size="small" @click="exp('pcap')">pcap</el-button>
      </template>
    </div>
    <p v-if="!cid" class="muted small">{{ conns.length ? $t('devio.pickConnectionToTrace') : $t('devio.noConnectionsHere') }}</p>
    <template v-else>
      <el-table :data="shown" size="small" height="340" class="tv-t" :empty-text="on ? $t('devio.waitingForPackets') : $t('devio.traceOffHint')">
        <el-table-column :label="$t('devio.time')" width="104"><template #default="{ row }"><span class="mono">{{ fmtTime(row.t) }}</span></template></el-table-column>
        <el-table-column :label="$t('devio.dir')" width="56"><template #default="{ row }"><span class="dir" :class="row.dir">{{ row.dir === 'tx' ? '→' : row.dir === 'rx' ? '←' : '·' }} {{ row.dir }}</span></template></el-table-column>
        <el-table-column prop="len" :label="$t('devio.bytes')" width="64" />
        <el-table-column :label="$t('devio.decoded')" min-width="220"><template #default="{ row }"><span class="small">{{ row.explain || row.text }}</span></template></el-table-column>
        <el-table-column label="HEX" min-width="260"><template #default="{ row }"><span class="mono small hex" :title="row.hex">{{ row.hex }}</span></template></el-table-column>
      </el-table>
      <div class="tv-log">
        <div class="sub-t">{{ $t('devio.connLog') }} <small class="muted">{{ log.length }}</small></div>
        <div v-for="(e, i) in log" :key="i" class="pj-ev" :class="e.level"><time class="mono">{{ fmtTime(e.t) }}</time> <b v-if="e.level !== 'info'">{{ e.level }}</b> {{ e.msg }}</div>
        <p v-if="!log.length" class="muted small">{{ $t('devio.noLog') }}</p>
      </div>
    </template>
  </div>
</template>

<script setup lang="ts">
import { computed, onUnmounted, ref, watch } from 'vue';
import { download, get, post } from '../api';
import { canManage, DP, fmtTime, sitePath } from './devio';

const props = defineProps<{ conns: any[]; pid?: string; initial?: string }>();
const manage = canManage();
const cid = ref(props.initial || ''), minutes = ref(5), on = ref(false), until = ref<number | null>(null), paused = ref(false), filter = ref('');
const items = ref<any[]>([]), log = ref<any[]>([]);
let last = 0, timer: any = null;
const untilText = computed(() => (until.value ? fmtTime(until.value).slice(0, 8) : ''));
const shown = computed(() => {
  const f = filter.value.trim().toLowerCase();
  const xs = f ? items.value.filter((x) => x.hex.includes(f) || String(x.explain || x.text || '').toLowerCase().includes(f)) : items.value;
  return xs.slice(-500).reverse();
});
const traceUrl = (extra = '') => (props.pid ? `${DP(props.pid)}/trace?conn=${encodeURIComponent(cid.value)}${extra}` : `${sitePath(cid.value)}/trace?x=1${extra}`);

async function poll() {
  if (!cid.value) return;
  const c = cid.value;
  const r = await get(traceUrl(`&since=${last}&limit=500`), true).catch(() => null);
  if (!r || c !== cid.value) return;
  on.value = !!r.on; until.value = r.until || null;
  if (!paused.value && r.items?.length) {
    items.value = items.value.concat(r.items).slice(-2000);
    last = r.items[r.items.length - 1].seq;
  }
  const d = await get(sitePath(c), true).catch(() => null);
  if (d && c === cid.value) log.value = (d.log || []).slice(-60).reverse();
}
async function toggle() {
  const want = !on.value;
  if (props.pid) await post(`${DP(props.pid)}/trace`, { conn: cid.value, on: want, minutes: minutes.value });
  else await post(`${sitePath(cid.value)}/trace`, { on: want, minutes: minutes.value });
  on.value = want; poll();
}
function exp(fmt: string) { download(traceUrl(`&format=${fmt}`)); }
function clearView() { items.value = []; }
watch(cid, () => { items.value = []; log.value = []; last = 0; poll(); });
watch(() => props.initial, (v) => { if (v) cid.value = v; });
watch(() => props.conns, (cs) => { if (!cid.value && cs?.length === 1) cid.value = cs[0].id || cs[0]; }, { immediate: true });
timer = setInterval(poll, 1000);
poll();
onUnmounted(() => clearInterval(timer));
</script>

<style scoped>
.tv-bar { display: flex; gap: 6px; align-items: center; flex-wrap: wrap; margin-bottom: 8px; }
.tv-bar .grow { flex: 1; }
.dir.tx { color: var(--el-color-primary); } .dir.rx { color: var(--el-color-success); }
.hex { word-break: break-all; }
.tv-log { margin-top: 10px; max-height: 200px; overflow: auto; }
.tv-log .pj-ev { font-size: 12px; line-height: 1.5; }
.tv-log .pj-ev.warn { color: var(--el-color-warning); } .tv-log .pj-ev.error { color: var(--el-color-danger); }
.sub-t { font-weight: 600; font-size: 13px; margin: 4px 0; }
</style>
