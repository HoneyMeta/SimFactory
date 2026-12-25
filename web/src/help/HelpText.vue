<template>
  <!-- Help text (help/sections.ts is plain text): lines with a middle dot become a list, numbered lines steps, the rest paragraphs; key combinations are drawn as keys -->
  <div class="md ht">
    <component :is="b.t" v-for="(b, i) in blocks" :key="i">
      <template v-if="b.t === 'p'"><Bit v-for="(x, k) in b.items[0]" :key="k" :x="x" /></template>
      <li v-for="(it, j) in b.items" v-else :key="j"><Bit v-for="(x, k) in it" :key="k" :x="x" /></li>
    </component>
  </div>
</template>

<script setup lang="ts">
import { computed, h, type FunctionalComponent } from 'vue';

const props = defineProps<{ text: string }>();
type Bit = { k: '' | 'b' | 'kbd'; s: string };
type Block = { t: 'p' | 'ul' | 'ol'; items: Bit[][] };
const Bit: FunctionalComponent<{ x: Bit }> = ({ x }) => (x.k ? h(x.k, x.s) : (x.s as any));
Bit.props = ['x'];

const KEYS = /((?:Ctrl|Alt|Shift)(?:\+(?:Ctrl|Alt|Shift|Enter|Tab|Space|Delete|[A-Z0-9]|[\u2190-\u2193]))+(?![A-Za-z])|\bF(?:[1-9]|1[0-2])\b|\bEsc\b)/;
function bits(s: string, lead: boolean): Bit[] {
  const out: Bit[] = [];
  const m = lead ? s.match(/^(.{2,16}?)([\uff1a]|: )/) : null;                 // "Topic: explanation": the topic in bold
  if (m && !/["\u201c\uff0c,\u3002(\uff08]/.test(m[1])) { out.push({ k: 'b', s: m[1] + m[2] }); s = s.slice(m[0].length); }
  s.split(KEYS).forEach((x, i) => { if (x) out.push({ k: i % 2 ? 'kbd' : '', s: x }); });
  return out;
}
const blocks = computed<Block[]>(() => {
  const out: Block[] = [];
  for (const raw of props.text.split('\n')) {
    const line = raw.trim();
    if (!line) continue;
    const dot = line.match(/^[\u00b7\u2022]\s*(.*)$/), num = line.match(/^\d+[.)\u3001]\s+(.*)$/);
    const t = dot ? 'ul' : num ? 'ol' : 'p', last = out[out.length - 1], it = bits(dot ? dot[1] : num ? num[1] : line, true);
    if (t !== 'p' && last?.t === t) last.items.push(it); else out.push({ t, items: [it] });
  }
  return out;
});
</script>

<style scoped>
.ht { white-space: normal; line-height: 1.75; color: var(--hm-text-2); }
p { margin: 0 0 8px; } ul, ol { margin: 0 0 10px; padding: 0; list-style: none; } ol { counter-reset: n; }
li { position: relative; padding: 3px 0 3px 18px; } ul li::before { content: ''; position: absolute; left: 4px; top: calc(3px + .8em); width: 5px; height: 5px; border-radius: 50%; background: var(--hm-twin); }
ol li { counter-increment: n; padding-left: 30px; } ol li::before { content: counter(n); position: absolute; left: 0; top: calc(3px + .15em); width: 20px; height: 20px; border-radius: 6px; background: var(--hm-twin-soft); color: var(--hm-twin-ink); font: 600 12px/20px var(--hm-font-num); text-align: center; }
:deep(b) { font-weight: 600; color: var(--hm-text); }
:deep(kbd) { display: inline-block; margin: 0 2px; padding: 0 6px; border: 1px solid var(--hm-border-ctl); border-bottom-width: 2px; border-radius: 5px; background: var(--hm-surface); color: var(--hm-text); font: 500 11.5px/18px var(--hm-font); white-space: nowrap; }
</style>
