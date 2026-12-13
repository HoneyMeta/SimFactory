<template>
  <teleport to="body">
    <!-- Student: the teacher paused the whole class -->
    <div v-if="paused" class="tsp-cover" data-k="class-paused">
      <div class="tsp-box">
        <el-icon class="tsp-ic"><VideoPause /></el-icon>
        <div class="tsp-t">{{ $t('classCtl.coverTitle') }}</div>
        <div class="tsp-d">{{ $t('classCtl.coverText', [ctl!.by, ctl!.since]) }}</div>
      </div>
    </div>
    <!-- Broadcast bar: students watch the teacher's sandbox read-only; the teacher sees a stop button -->
    <div v-else-if="bc" class="tsp-bar" :class="{ mine }" data-k="bc-bar">
      <el-icon><Monitor /></el-icon>
      <template v-if="mine">
        <span>{{ $t('classCtl.barMine', [bc.title]) }}</span>
        <el-button size="small" type="success" data-k="bc-stop" :loading="busy" @click="stopBc">{{ $t('classCtl.stopBroadcast') }}</el-button>
      </template>
      <template v-else-if="watchingBc">
        <span>{{ $t('classCtl.barWatching', [bc.name, bc.title]) }}</span>
        <el-button size="small" data-k="bc-back" @click="back">{{ $t('classCtl.backToMine') }}</el-button>
      </template>
      <template v-else>
        <span>{{ $t('classCtl.barOther', [bc.name, bc.title]) }}</span>
        <el-button size="small" type="primary" data-k="bc-watch" @click="watchBc">{{ $t('classCtl.watch') }}</el-button>
      </template>
    </div>
  </teleport>
</template>

<script setup lang="ts">
import { $t } from '../../i18n';
import { computed, ref, watch } from 'vue';
import { post, session } from '../../api';
import { ed } from '../../editor/store';
import { router } from '../../router';
import { readBc, writeBc } from './bc';

/** 7.0 T6 on the student side (and for the broadcasting teacher), driven by the live poll's ctl (every 2 s):
 *  - paused: full-screen cover until the teacher resumes;
 *  - broadcast: switch to the teacher's sandbox read-only, and back to where the student was when it stops (sessionStorage vf_bc). */
const props = defineProps<{ ctl: any; aid?: number; curPid?: string }>();
const busy = ref(false);
const isStu = computed(() => session.user?.role === 'student');
const bc = computed(() => props.ctl?.broadcast || null);
const mine = computed(() => !isStu.value && !!bc.value && bc.value.pid === props.curPid);
const paused = computed(() => isStu.value && !!props.ctl?.paused);
const watchingBc = computed(() => !!bc.value && props.curPid === bc.value.pid);

function go(pid: string, bid: string | null, readonly: boolean, by = '') {
  ed.teach = { ...(ed.teach || {}), broadcast: by || undefined, open: { pid, bid, readonly, n: Date.now() } };
  if (!ed.teach.handled) { session.readonlyPid = readonly ? pid : ''; router.push(`/p/${encodeURIComponent(pid)}/workbench`); }
}
/** Back to where the student was before the broadcast (their sandbox, or the page they were on). */
function goBack(where: string) {
  const m = (where || '').match(/^\/p\/([^/]+)\//);
  if (m) { go(decodeURIComponent(m[1]), null, false); return; }
  session.readonlyPid = '';
  router.push(where || '/teach');
}
function watchBc() {
  const b = bc.value;
  if (!b) return;
  const st = readBc();
  writeBc({ tag: b.pid + '@' + b.since, pid: b.pid, aid: props.aid, back: st?.back || location.pathname });
  go(b.pid, b.bid, true, b.name);
}
function back() {
  const st = readBc();
  goBack(st?.back || '');
}
watch(() => [props.ctl ? 1 : 0, bc.value?.pid, bc.value?.since], () => {
  if (!props.ctl || !isStu.value) return;            // not polled yet / the teacher's own view
  const b = bc.value;
  const st = readBc();
  if (b) {
    const tag = b.pid + '@' + b.since;
    if (st?.tag === tag) return;                       // already switched (or the student chose to go back)
    writeBc({ tag, pid: b.pid, aid: props.aid, back: location.pathname });
    if (props.curPid !== b.pid) go(b.pid, b.bid, true, b.name);
  } else if (st) {
    writeBc(null);
    if (props.curPid === st.pid) goBack(st.back);
  }
}, { immediate: true });

async function stopBc() {
  if (!props.ctl?.cid) return;
  busy.value = true;
  try { await post(`/api/teach/classes/${props.ctl.cid}/control`, { action: 'stop_broadcast' }); } finally { busy.value = false; }
}
</script>

<style scoped>
.tsp-cover { position: fixed; inset: 0; z-index: 5000; background: rgba(15, 23, 42, .78); display: flex; align-items: center; justify-content: center; }
.tsp-box { background: #fff; border-radius: 10px; padding: 28px 40px; text-align: center; max-width: 420px; box-shadow: 0 10px 40px rgba(0, 0, 0, .3); }
.tsp-ic { font-size: 44px; color: #d97706; }
.tsp-t { font-size: 20px; font-weight: 700; margin: 8px 0 6px; color: #0f172a; }
.tsp-d { font-size: 14px; color: #475569; }
.tsp-bar { position: fixed; bottom: 44px; left: 50%; transform: translateX(-50%); z-index: 4000; display: flex; align-items: center; gap: 10px;
  background: #ecfdf5; border: 1px solid #34d399; color: #065f46; border-radius: 20px; padding: 4px 6px 4px 14px; font-size: 13px; box-shadow: 0 2px 10px rgba(0, 0, 0, .12); }
.tsp-bar.mine { background: #eff6ff; border-color: #60a5fa; color: #1e3a8a; }
</style>
