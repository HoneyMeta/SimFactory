<template>
  <!-- Drive faceplate drawn here (no vendor artwork): LED display, status lamps and the keys of the selected parameter style. -->
  <div class="kp" :class="'d-' + dialect" data-kp>
    <div class="brand"><span>{{ title }}</span><i :class="{ on: v?.leds?.fault }">{{ LED_FAULT[dialect] }}</i></div>
    <div class="disp" :class="{ dark: v?.dark }">
      <span class="ghost mono">{{ ghost }}</span>
      <span class="digits mono" :class="{ blink: v?.blink }" data-display>{{ v?.display ?? '' }}</span>
    </div>
    <div class="leds">
      <span v-for="l in LEDS[dialect]" :key="l.k" class="led" :class="{ on: v?.leds?.[l.k], f: l.k === 'fault' }"><i />{{ l.t }}</span>
    </div>
    <div class="keys" :class="'k-' + dialect">
      <button v-for="k in KEYS[dialect]" :key="k.k" class="key" :class="[k.c || '', { dial: k.dial }]" :style="k.span ? { gridColumn: 'span ' + k.span } : {}"
        :data-key="k.k" :disabled="busy || ro" :title="k.tip" @click="$emit('key', k.k)">{{ k.t }}</button>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue';

const props = defineProps<{ v: any; dialect: string; title: string; busy?: boolean; ro?: boolean }>();
defineEmits<{ (e: 'key', k: string): void }>();

// Key legends are panel markings (the same in every language). Layouts follow each style's habit.
type K = { k: string; t: string; c?: string; span?: number; dial?: boolean; tip?: string };
const KEYS: Record<string, K[]> = {
  generic: [{ k: 'mode', t: 'MODE' }, { k: 'set', t: 'SET' }, { k: 'up', t: '▲' }, { k: 'down', t: '▼' },
    { k: 'fwd', t: 'FWD' }, { k: 'rev', t: 'REV' }, { k: 'run', t: 'RUN', c: 'go' }, { k: 'stop', t: 'STOP/RST', c: 'st' }],
  siemens: [{ k: 'run', t: 'I', c: 'go' }, { k: 'stop', t: 'O', c: 'st' }, { k: 'rev', t: '⇄', span: 2 },
    { k: 'mode', t: 'Fn' }, { k: 'set', t: 'P' }, { k: 'up', t: '▲' }, { k: 'down', t: '▼' }],
  mitsubishi: [{ k: 'pu', t: 'PU/EXT' }, { k: 'mode', t: 'MODE' }, { k: 'set', t: 'SET' }, { k: 'run', t: 'RUN', c: 'go' },
    { k: 'down', t: '◀', dial: true }, { k: 'up', t: '▶', dial: true }, { k: 'fwd', t: 'FWD' }, { k: 'rev', t: 'REV' },
    { k: 'stop', t: 'STOP/RESET', c: 'st', span: 4 }],
};
const LEDS: Record<string, { k: string; t: string }[]> = {
  generic: [{ k: 'run', t: 'RUN' }, { k: 'fwd', t: 'FWD' }, { k: 'rev', t: 'REV' }, { k: 'loc', t: 'LOC' }, { k: 'hz', t: 'Hz' }, { k: 'a', t: 'A' }, { k: 'v', t: 'V' }],
  siemens: [{ k: 'run', t: 'RUN' }, { k: 'rev', t: '⇄' }, { k: 'loc', t: 'HAND' }, { k: 'hz', t: 'Hz' }, { k: 'a', t: 'A' }, { k: 'v', t: 'V' }],
  mitsubishi: [{ k: 'run', t: 'RUN' }, { k: 'pu', t: 'PU' }, { k: 'ext', t: 'EXT' }, { k: 'hz', t: 'Hz' }, { k: 'a', t: 'A' }, { k: 'v', t: 'V' }],
};
const LED_FAULT: Record<string, string> = { generic: 'ALM', siemens: 'FAULT', mitsubishi: 'ALM' };
const ghost = computed(() => (props.dialect === 'siemens' ? '88888' : '8888.8'));
</script>

<style scoped>
.kp { width: 100%; max-width: 300px; margin: 0 auto; padding: 10px 12px 12px; border-radius: 12px; background: linear-gradient(#3a4250, #2a313c); box-shadow: 0 2px 8px rgba(0, 0, 0, .25), inset 0 1px 0 rgba(255, 255, 255, .12); color: #d8dee8; box-sizing: border-box; }
.kp.d-siemens { background: linear-gradient(#41505a, #2f3b44); }
.kp.d-mitsubishi { background: linear-gradient(#e7e9ec, #cfd3d8); color: #2a313c; }
.brand { display: flex; align-items: center; justify-content: space-between; font-size: 10.5px; letter-spacing: .08em; opacity: .85; margin-bottom: 6px; }
.brand i { font-style: normal; padding: 0 5px; border-radius: 3px; background: rgba(0, 0, 0, .2); color: #7c8796; }
.brand i.on { background: #e02424; color: #fff; box-shadow: 0 0 8px #e02424; }
.disp { position: relative; height: 54px; border-radius: 6px; background: #120707; border: 2px solid #0b0b0b; box-shadow: inset 0 2px 6px rgba(0, 0, 0, .8); overflow: hidden; }
.disp .ghost, .disp .digits { position: absolute; right: 10px; top: 50%; transform: translateY(-50%); font-size: 32px; font-weight: 700; letter-spacing: .12em; }
.disp .ghost { color: rgba(255, 60, 40, .07); }
.disp .digits { color: #ff3b2f; text-shadow: 0 0 6px rgba(255, 59, 47, .7); }
.d-mitsubishi .disp .digits { color: #59ff59; text-shadow: 0 0 6px rgba(89, 255, 89, .6); }
.d-mitsubishi .disp .ghost { color: rgba(89, 255, 89, .07); }
.disp.dark .digits { display: none; }
.blink { animation: kpblink 1s steps(2, start) infinite; }
@keyframes kpblink { to { visibility: hidden; } }
.leds { display: flex; flex-wrap: wrap; gap: 4px 10px; margin: 8px 2px; font-size: 10.5px; }
.led { display: inline-flex; align-items: center; gap: 4px; opacity: .8; }
.led i { width: 8px; height: 8px; border-radius: 50%; background: #4b5563; box-shadow: inset 0 1px 1px rgba(0, 0, 0, .5); }
.led.on i { background: #3ee05c; box-shadow: 0 0 6px #3ee05c; }
.led.on.f i { background: #ff3b2f; box-shadow: 0 0 6px #ff3b2f; }
.keys { display: grid; grid-template-columns: repeat(4, 1fr); gap: 7px; }
.key { height: 38px; border: 0; border-radius: 7px; background: linear-gradient(#5b6574, #48515f); color: #eef2f7; font: 700 13px/1 Consolas, "Microsoft YaHei", monospace; cursor: pointer;
  box-shadow: 0 2px 0 #1d232b, inset 0 1px 0 rgba(255, 255, 255, .18); }
.key:active:not(:disabled) { transform: translateY(2px); box-shadow: 0 0 0 #1d232b, inset 0 2px 4px rgba(0, 0, 0, .4); }
.key:disabled { opacity: .55; cursor: default; }
.key.go { background: linear-gradient(#2fa652, #23833f); }
.key.st { background: linear-gradient(#d33a3a, #a92828); }
.d-mitsubishi .key { background: linear-gradient(#fafbfc, #dde1e6); color: #2a313c; box-shadow: 0 2px 0 #9aa3ae, inset 0 1px 0 #fff; }
.d-mitsubishi .key.go { background: linear-gradient(#36b35c, #23833f); color: #fff; }
.d-mitsubishi .key.st { background: linear-gradient(#e24848, #b52a2a); color: #fff; }
.key.dial { border-radius: 19px; background: radial-gradient(circle at 50% 35%, #9aa3ae, #6b7480); color: #fff; }
</style>
