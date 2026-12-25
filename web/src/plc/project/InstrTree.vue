<template>
  <!-- Instruction tree: click inserts at the selection (ladder) or at the cursor (SCL). -->
  <div class="it" data-k="instr-tree">
    <div class="it-h">{{ $t('plcProject.instructions') }}</div>
    <input v-model="q" class="it-q" :placeholder="$t('plcProject.searchInstructions')" />
    <div class="it-body">
      <div v-for="g in shown" :key="g.k" class="grp">
        <div class="gh" @click="open[g.k] = !open[g.k]">{{ open[g.k] || q ? '▾' : '▸' }} {{ g.label }}</div>
        <template v-if="open[g.k] || q">
          <div v-for="it in g.items" :key="it.k" class="item" :data-instr="it.k" :title="it.cn" @click="emit('pick', lang === 'LD' ? it.k : it.st)">
            <b class="mono">{{ it.name }}</b><span class="muted">{{ it.cn }}</span>
          </div>
        </template>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { $t } from '../../i18n';
import { computed, reactive, ref } from 'vue';
import { blockIfaces, FUNC_DEFS, T_CN } from '../ld';
import { FB_TYPES } from '../plcApi';

const props = defineProps<{ lang: string; self?: string }>();
const emit = defineEmits<{ (e: 'pick', k: string): void }>();
const q = ref('');
const open = reactive<Record<string, boolean>>({ bit: true, timer: true, counter: false, cmp: false, math: false, move: false, conv: false, word: false, ctrl: false, tech: false, call: true });
type It = { k: string; name: string; cn: string; st: string; tip?: string };
const el = (k: string, st: string, name = k): It => ({ k, name, cn: T_CN[k] || '', st });
const fb = (k: string): It => ({ k: 'FB:' + k, name: k, cn: FB_TYPES[k]?.cn || '', st: `#${FB_TYPES[k]?.prefix || 'T'}1(${FB_TYPES[k]?.in.filter((p) => p !== 'EN').map((p) => p + ' := ').join(', ')});\n` });
const fn = (k: string): It => ({ k: 'FUNC:' + k, name: k, cn: '', st: `${k}(${FUNC_DEFS[k].in.map((p) => p + ' := ').join(', ')})` });
const groups = computed(() => {
  const fnOf = (cat: string) => Object.keys(FUNC_DEFS).filter((k) => FUNC_DEFS[k].cat === cat).map(fn);
  const calls = [...blockIfaces.entries()].filter(([n, d]) => d.kind !== 'OB' && n !== props.self)
    .map(([n, d]) => ({ k: 'CALL:' + n, name: n, cn: d.kind, st: d.kind === 'FB' ? `"${n}_DB"(${d.ins.map((p) => p + ' := ').join(', ')});\n` : `"${n}"(${d.ins.map((p) => p + ' := ').join(', ')});\n` }));
  return [
    { k: 'bit', label: $t('plcProject.grpBitLogic'), items: [el('NO', ''), el('NC', 'NOT '), el('P', ''), el('N', ''), el('COIL', ''), el('NCOIL', ''), el('SET', ''), el('RESET', ''), el('SR', ''), el('RS', ''),
      ...(props.lang === 'LD' ? [] : ['R_TRIG', 'F_TRIG'].filter((k) => FB_TYPES[k]).map(fb))] },
    { k: 'timer', label: $t('plcProject.grpTimers'), items: ['TON', 'TOF', 'TP', 'TONR'].filter((k) => FB_TYPES[k]).map(fb) },
    { k: 'counter', label: $t('plcProject.grpCounters'), items: ['CTU', 'CTD', 'CTUD'].map(fb) },
    { k: 'cmp', label: $t('plcProject.grpCompare'), items: [el('CMP', ' >= ')] },
    { k: 'math', label: $t('plcProject.grpMath'), items: [el('MATH', ' + '), ...fnOf('math')] },
    { k: 'move', label: $t('plcProject.grpMove'), items: [el('MOVE', ' := ;'), ...fnOf('move')] },
    { k: 'conv', label: $t('plcProject.grpConversion'), items: [el('CONV', 'INT_TO_REAL()'), el('NORM_X', 'NORM_X(MIN := 0, VALUE := , MAX := 27648)'), el('SCALE_X', 'SCALE_X(MIN := 0.0, VALUE := , MAX := 100.0)'), ...fnOf('conv')] },
    { k: 'word', label: $t('plcProject.grpShift'), items: fnOf('word') },
    { k: 'ctrl', label: $t('plcProject.grpProgramControl'), items: [el('JMP', 'GOTO ;'), el('JMPN', 'IF NOT  THEN GOTO ; END_IF;'), el('RET', 'RETURN;')] },
    { k: 'tech', label: $t('plcProject.grpTechnology'), items: ['PID_Compact'].filter((k) => FB_TYPES[k]).map(fb) },
    { k: 'call', label: $t('plcProject.grpBlocks'), items: calls },
  ].map((g) => ({ ...g, items: g.items.filter((i) => props.lang === 'LD' || i.st) }));
});
const shown = computed(() => {
  const s = q.value.trim().toUpperCase();
  return groups.value.map((g) => ({ ...g, items: s ? g.items.filter((i) => i.name.toUpperCase().includes(s) || i.cn.toUpperCase().includes(s)) : g.items })).filter((g) => g.items.length);
});
</script>

<style scoped>
.it { display: flex; flex-direction: column; height: 100%; min-height: 0; border-left: 1px solid var(--ld-ln); background: var(--ld-card); }
.it-h { padding: 6px 8px; font-weight: 600; border-bottom: 1px solid var(--ld-ln); }
.it-q { margin: 6px; height: 24px; border: 1px solid var(--ld-ln); border-radius: 4px; padding: 0 6px; font: inherit; font-size: 12px; outline: none; }
.it-body { flex: 1; overflow: auto; padding-bottom: 8px; }
.gh { padding: 4px 8px; cursor: pointer; font-weight: 600; font-size: 12px; color: var(--ld-tx); user-select: none; }
.gh:hover { background: var(--ld-hov); }
.item { display: flex; gap: 6px; align-items: baseline; padding: 3px 8px 3px 20px; cursor: pointer; font-size: 12px; white-space: nowrap; overflow: hidden; }
.item:hover { background: var(--ld-selbg); color: var(--ld-sel); }
.item .muted { font-size: 11px; overflow: hidden; text-overflow: ellipsis; }
</style>
