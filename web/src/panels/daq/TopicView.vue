<template>
  <div class="tv" data-k="daq-topics">
    <p v-if="!conn" class="wait">{{ $t('daq.topicsAfter') }}</p>
    <template v-else>
      <p class="tip">{{ target?.proto === 'mqtt' ? $t('daq.clickField', [target.p.name || $t('daq.unnamed')]) : $t('daq.openPointFirst') }}</p>
      <p v-if="!topics.length" class="wait">{{ $t('daq.noMessages') }}</p>
      <div v-for="t in topics" :key="t" class="tp">
        <button class="th" :aria-expanded="isOpen(t)" :data-topic="t" @click="open[t] = !isOpen(t)"><el-icon class="ch" :class="{ open: isOpen(t) }"><ArrowRight /></el-icon><span class="mono">{{ t }}</span></button>
        <div v-if="isOpen(t)" class="js mono">
          <template v-for="l in lines(seen[t])" :key="l.path">
            <button v-if="l.leaf" class="ln" :class="{ on: chosen(t, l.path) }" :style="{ paddingLeft: 10 + l.depth * 14 + 'px' }" :data-path="l.path" :title="l.path" @click="fill({ topic: t, path: l.path })"><span class="k">{{ l.key }}</span><b>{{ l.val }}</b></button>
            <div v-else class="ln hd" :style="{ paddingLeft: 10 + l.depth * 14 + 'px' }"><span class="k">{{ l.key }}</span></div>
          </template>
        </div>
      </div>
    </template>
    <h4>{{ $t('daq.fields') }}</h4>
    <table class="fs">
      <thead><tr><th>{{ $t('daq.path') }}</th><th>{{ $t('daq.content') }}</th><th>{{ $t('daq.unit') }}</th></tr></thead>
      <tbody><tr v-for="f in d.fields" :key="f.key"><td class="mono">{{ f.path }}</td><td>{{ f.label }}<small v-if="f.note">{{ f.note }}</small></td><td>{{ f.unit }}</td></tr></tbody>
    </table>
  </div>
</template>

<script setup lang="ts">
// What the MQTT server holds: its topics with their latest messages, listed once a connection to it is open. A click on a value fills
// topic and field into the point whose settings are open. Below: what the fields mean, from the manual of the device.
import { $t } from '../../i18n';
import { computed, reactive } from 'vue';
import { dq, fill, pathKey, target } from './state';

const props = defineProps<{ d: any }>();
const open = reactive<Record<string, boolean>>({});
const conn = computed(() => dq.work.conns.find((c: any) => c.proto === 'mqtt' && c.host === props.d.net.ip && dq.st?.conns?.[c.id]?.state === 'online'));
const seen = computed<Record<string, string>>(() => dq.st?.conns?.[conn.value?.id]?.seen || {});
const topics = computed(() => Object.keys(seen.value).sort((a, b) => Number(b === props.d.topic) - Number(a === props.d.topic) || a.localeCompare(b)));
const isOpen = (t: string) => open[t] ?? t === props.d.topic;          // the device's own topic is unfolded
const chosen = (t: string, path: string) => target.value?.proto === 'mqtt' && target.value.p.topic === t && pathKey(target.value.p.path) === path;
/** A JSON message line by line, each value with the way to it. */
function lines(payload: string) {
  const out: any[] = [];
  const walk = (x: any, depth: number, path: string[]) => {
    for (const [k, v] of Object.entries(x)) {
      const at = [...path, k], leaf = v === null || typeof v !== 'object', key = Array.isArray(x) ? `[${k}]` : k;
      out.push({ key, depth, leaf, path: at.join('.'), val: leaf ? JSON.stringify(v) : '' });
      if (!leaf) walk(v, depth + 1, at);
    }
  };
  try { walk(JSON.parse(payload), 0, []); } catch { /* not JSON: nothing to choose from */ }
  return out;
}
</script>

<style scoped>
.wait, .tip { margin: 0 0 6px; font-size: 12px; line-height: 1.6; color: var(--hm-text-2); } .wait { border: 1px dashed var(--ld-ln2); border-radius: 8px; padding: 12px; text-align: center; }
.tp { border: 1px solid var(--ld-ln); border-radius: 8px; overflow: hidden; } .tp + .tp { margin-top: 6px; }
.th { display: flex; align-items: center; gap: 6px; width: 100%; border: 0; background: var(--hm-surface-3); padding: 5px 9px; font-size: 12px; font-weight: 600; text-align: left; color: var(--ld-tx); cursor: pointer; overflow-wrap: anywhere; } .th:hover { background: var(--ld-hov); }
.ch { transition: transform .12s; color: var(--ld-mu); font-size: 11px; } .ch.open { transform: rotate(90deg); }
.js { padding: 4px 0; font-size: 12px; } .ln { display: flex; justify-content: space-between; gap: 12px; width: 100%; border: 0; background: none; font: inherit; text-align: left; padding: 2px 10px; color: var(--ld-tx); } button.ln { cursor: pointer; } button.ln:hover { background: var(--ld-hov); }
.ln.on { background: var(--ld-selbg); box-shadow: inset 3px 0 0 var(--ld-acc); } .k { color: var(--hm-text-2); } .ln b { font-weight: 600; font-variant-numeric: tabular-nums; overflow-wrap: anywhere; text-align: right; }
h4 { margin: 13px 0 5px; font-size: 12.5px; }
.fs { width: 100%; border-collapse: collapse; font-size: 12px; } .fs th { text-align: left; font-weight: 500; font-size: 11px; color: var(--hm-text-2); padding: 4px 6px; border-bottom: 1px solid var(--ld-ln2); } .fs td { padding: 5px 6px; border-bottom: 1px solid var(--hm-surface-3); vertical-align: top; user-select: text; } .fs small { display: block; font-size: 11px; line-height: 1.5; color: var(--hm-text-2); }
button:focus-visible { outline: 2px solid var(--ld-acc); outline-offset: -2px; }
</style>
