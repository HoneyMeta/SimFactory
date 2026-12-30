<template>
  <div class="nt" data-k="daq-tree">
    <p v-if="!live" class="wait">{{ $t('daq.browseAfter') }}</p>
    <template v-else>
      <p class="tip">{{ target?.proto === 'opcua' ? $t('daq.clickNode', [target.p.name || $t('daq.unnamed')]) : $t('daq.openPointFirst') }}</p>
      <div class="tr" role="tree">
        <template v-for="r in rows" :key="r.id">
          <button v-if="r.folder" class="row fo" role="treeitem" :aria-expanded="!shut[r.id]" :style="{ paddingLeft: 6 + r.depth * 15 + 'px' }" :data-folder="r.id" @click="shut[r.id] = !shut[r.id]">
            <el-icon class="ch" :class="{ open: !shut[r.id] }"><ArrowRight /></el-icon><el-icon class="ic"><FolderOpened /></el-icon><span class="mono">{{ r.name }}</span></button>
          <button v-else class="row va" role="treeitem" :class="{ on: sel === r.node }" :style="{ paddingLeft: 24 + r.depth * 15 + 'px' }" :data-node="r.node" :title="r.node" @click="pick(r.node)">
            <span class="nm"><b class="mono">{{ r.name }}</b><small>{{ r.label }}<template v-if="r.unit"> · {{ r.unit }}</template></small><small v-if="r.enum">{{ pairs(r.enum) }}</small><small v-if="r.note">{{ r.note }}</small></span>
            <span class="vl"><b class="mono">{{ live[r.node] }}</b><small class="mono">{{ r.dtype }}</small></span></button>
        </template>
      </div>
      <p v-if="sel" class="id"><span>{{ $t('daq.node') }}</span><code data-k="daq-node">{{ sel }}</code></p>
    </template>
  </div>
</template>

<script setup lang="ts">
// Address space of an OPC UA server, browsed once a connection to it is open. A click on a variable shows its node ID and fills it into
// the point whose settings are open.
import { $t } from '../../i18n';
import { computed, reactive, ref, watch } from 'vue';
import { fill, target } from './state';

const props = defineProps<{ space: any[]; live?: Record<string, string> }>();
const shut = reactive<Record<string, boolean>>({}), picked = ref('');
const mine = computed(() => (target.value?.proto === 'opcua' ? target.value.p.node || '' : ''));
const sel = computed(() => (props.space.some((x) => x.node === mine.value) ? mine.value : target.value?.proto === 'opcua' ? '' : picked.value));
watch(() => props.space, () => { picked.value = ''; });
const pairs = (e: any) => Object.entries(e).map(([k, v]) => `${k} ${v}`).join(' · ');
const rows = computed(() => {
  const out: any[] = [], seen = new Set<string>();
  for (const x of props.space) {
    let hidden = false;
    x.path.slice(0, -1).forEach((name: string, i: number) => {
      const id = x.path.slice(0, i + 1).join('/');
      if (!seen.has(id) && !hidden) out.push({ id, name, depth: i, folder: true });
      seen.add(id);
      hidden = hidden || !!shut[id];
    });
    if (!hidden) out.push({ ...x, id: x.node, name: x.path[x.path.length - 1], depth: x.path.length - 1 });
  }
  return out;
});
function pick(node: string) { picked.value = node; if (target.value?.proto === 'opcua') fill({ node }); }
</script>

<style scoped>
.wait, .tip { margin: 0 0 6px; font-size: 12px; line-height: 1.6; color: var(--hm-text-2); }
.wait { border: 1px dashed var(--ld-ln2); border-radius: 8px; padding: 12px; text-align: center; }
.tr { border: 1px solid var(--ld-ln); border-radius: 8px; overflow: hidden; }
.row { display: flex; align-items: center; gap: 5px; width: 100%; border: 0; background: none; font: inherit; font-size: 12px; text-align: left; color: var(--ld-tx); padding: 4px 9px; cursor: pointer; } .row + .row { border-top: 1px solid var(--hm-surface-3); } .row:hover { background: var(--ld-hov); }
.fo { background: var(--hm-surface-3); } .ch { transition: transform .12s; color: var(--ld-mu); font-size: 11px; } .ch.open { transform: rotate(90deg); } .ic { color: var(--hm-amber-ink); }
.va { align-items: flex-start; gap: 10px; } .va.on { background: var(--ld-selbg); box-shadow: inset 3px 0 0 var(--ld-acc); }
.nm { flex: 1; min-width: 0; display: flex; flex-direction: column; } .nm b { font-weight: 600; overflow-wrap: anywhere; } .vl { display: flex; flex-direction: column; align-items: flex-end; min-width: 0; max-width: 45%; } .vl b { font-weight: 500; overflow-wrap: anywhere; text-align: right; font-variant-numeric: tabular-nums; }
.row small { font-size: 11px; line-height: 1.45; color: var(--hm-text-2); }
.id { display: flex; align-items: baseline; gap: 8px; margin: 7px 0 0; font-size: 12px; } .id span { color: var(--hm-text-2); white-space: nowrap; } .id code { font-family: var(--hm-mono, monospace); user-select: text; overflow-wrap: anywhere; }
button:focus-visible { outline: 2px solid var(--ld-acc); outline-offset: -2px; }
</style>
