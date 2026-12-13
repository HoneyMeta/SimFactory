<template>
  <div class="vp-body wo" data-k="wo-panel">
    <div v-if="!wo" class="vp-empty">{{ $t('workOrder.loading') }}</div>
    <template v-else>
      <!-- Repair request: what the operator reported (the symptom), never the cause -->
      <div class="vp-card wo-req" data-k="wo-request">
        <div class="vp-row sp">
          <b>{{ $t('workOrder.request') }}</b>
          <el-tag size="small" :type="exam ? 'danger' : 'info'" effect="plain" data-k="wo-mode">{{ exam ? $t('workOrder.examMode') : $t('workOrder.practiceMode') }}</el-tag>
        </div>
        <div class="vp-small vp-muted wo-meta">
          <template v-if="rep.from">{{ rep.from }} · </template><template v-if="rep.time">{{ rep.time }} · </template>{{ $t('workOrder.timeLimit', [wo.wo.minutes]) }}
        </div>
        <blockquote class="wo-text" data-k="wo-report">{{ rep.text }}</blockquote>
        <div class="vp-row">
          <template v-if="active">
            <el-tag size="small" type="success" effect="plain">{{ $t('workOrder.inProgress', [run.minutes]) }}</el-tag>
            <el-button v-if="!inSandbox" size="small" type="primary" plain data-k="wo-goto" @click="emit('enter')"><el-icon><Position /></el-icon>{{ $t('workOrder.goToSite') }}</el-button>
            <span class="vp-grow" />
            <el-button size="small" text :loading="busy === 'accept'" data-k="wo-restart" @click="accept(true)">{{ $t('workOrder.restart') }}</el-button>
          </template>
          <template v-else-if="!watching">
            <el-button size="small" type="primary" :loading="busy === 'accept'" :disabled="!!closed" data-k="wo-accept" @click="accept(false)">
              <el-icon><Tickets /></el-icon>{{ run ? $t('workOrder.acceptAgain') : $t('workOrder.accept') }}</el-button>
            <span class="vp-small vp-muted">{{ closed || $t('workOrder.acceptHint') }}</span>
          </template>
        </div>
      </div>

      <template v-if="active">
        <!-- Site procedure: where the student is (order is not enforced, the score looks at it) -->
        <div class="wo-flow" data-k="wo-flow">
          <span v-for="(s, i) in STEPS" :key="s" class="st" :class="{ done: i < stepIdx, cur: i === stepIdx }">{{ i + 1 }} {{ s }}</span>
        </div>

        <div class="vp-card wo-sec" data-k="wo-diagnose">
          <div class="sec-h"><b>{{ $t('workOrder.diagnose') }}</b><span class="vp-small vp-muted">{{ $t('workOrder.diagnoseHint') }}</span></div>
          <div class="vp-row wrap">
            <el-select v-model="dg.target" filterable size="small" :placeholder="$t('workOrder.faultPoint')" class="sel-t" data-k="wo-dg-target">
              <el-option-group v-for="g in groups" :key="g.key" :label="g.label">
                <el-option v-for="t in g.items" :key="t.id" :value="t.id" :label="optLabel(t)" />
              </el-option-group>
            </el-select>
            <el-select v-model="dg.cause" size="small" :placeholder="$t('workOrder.cause')" class="sel-c" data-k="wo-dg-cause">
              <el-option v-for="c in wo.causes" :key="c.id" :value="c.id" :label="c.label" />
            </el-select>
            <el-button size="small" type="primary" plain :disabled="!dg.target || !dg.cause" :loading="busy === 'dg'" data-k="wo-dg-btn" @click="diagnose">{{ $t('workOrder.submitDiagnosis') }}</el-button>
          </div>
          <div v-if="dg.msg" class="vp-small msg" :class="dg.ok === true ? 'vp-pass' : dg.ok === false ? 'vp-fail' : 'vp-muted'" data-k="wo-dg-msg">{{ dg.msg }}</div>
          <div v-else-if="run.diagnoses" class="vp-small vp-muted msg">{{ $t('workOrder.diagnosesN', [run.diagnoses]) }}</div>
        </div>

        <div class="vp-card wo-sec" data-k="wo-safety">
          <div class="sec-h"><b>{{ $t('workOrder.safety') }}</b><span class="vp-small vp-muted">{{ $t('workOrder.safetyHint') }}</span></div>
          <div class="loto">
            <div class="li" :class="run.power ? 'live' : 'dead'" data-k="wo-power-state" :data-on="run.power ? 1 : 0">
              <el-icon><Lightning /></el-icon><span class="vp-grow">{{ run.power ? $t('workOrder.powerOn') : $t('workOrder.powerOff') }}</span>
              <el-button size="small" :type="run.power ? 'danger' : 'success'" plain :loading="busy === 'power'" data-k="wo-power" @click="setPower(!run.power)">
                {{ run.power ? $t('workOrder.switchOff') : $t('workOrder.switchOn') }}</el-button>
            </div>
            <div class="li" :class="{ ok: run.tag }" data-k="wo-tag-state" :data-on="run.tag ? 1 : 0">
              <el-icon><Lock /></el-icon><span class="vp-grow">{{ run.tag ? $t('workOrder.tagged') : $t('workOrder.notTagged') }}</span>
              <el-button size="small" plain :loading="busy === 'tag'" data-k="wo-tag" @click="setTag(!run.tag)">{{ run.tag ? $t('workOrder.removeTag') : $t('workOrder.hangTag') }}</el-button>
            </div>
            <div class="li" :class="{ ok: run.verified }" data-k="wo-verify-state" :data-on="run.verified ? 1 : 0">
              <el-icon><Odometer /></el-icon><span class="vp-grow">{{ run.verified ? $t('workOrder.verified') : $t('workOrder.notVerified') }}</span>
              <el-button size="small" plain :loading="busy === 'verify'" data-k="wo-verify" @click="verifyDead">{{ $t('workOrder.testForDead') }}</el-button>
            </div>
          </div>
          <div v-if="safetyMsg" class="vp-small msg" :class="safetyOk ? 'vp-pass' : 'vp-fail'" data-k="wo-safety-msg">{{ safetyMsg }}</div>
        </div>

        <div class="vp-card wo-sec" data-k="wo-fix">
          <div class="sec-h"><b>{{ $t('workOrder.repair') }}</b><span class="vp-small vp-muted">{{ $t('workOrder.repairHint') }}</span></div>
          <div class="vp-row wrap">
            <el-select v-model="fx.target" filterable size="small" :placeholder="$t('workOrder.repairWhere')" class="sel-t" data-k="wo-fix-target">
              <el-option-group v-for="g in groups.filter((x: any) => x.key !== 'program')" :key="g.key" :label="g.label">
                <el-option v-for="t in g.items" :key="t.id" :value="t.id" :label="optLabel(t)" />
              </el-option-group>
            </el-select>
            <el-select v-model="fx.action" size="small" :placeholder="$t('workOrder.repairAction')" class="sel-c" data-k="wo-fix-action">
              <el-option v-for="a in fixActions" :key="a.id" :value="a.id" :label="a.label">
                <span>{{ a.label }}</span><span class="vp-small vp-muted opt-r">{{ $t('workOrder.actionCost', [a.min, a.cost]) }}</span>
              </el-option>
            </el-select>
            <el-button size="small" type="warning" plain :disabled="!fx.target || !fx.action" :loading="busy === 'fix'" data-k="wo-fix-btn" @click="fix">{{ $t('workOrder.doRepair') }}</el-button>
          </div>
          <div v-if="fx.msg" class="vp-small msg" :class="fx.bad ? 'vp-fail' : fx.effect === 'fixed' ? 'vp-pass' : 'vp-muted'" data-k="wo-fix-msg">{{ fx.msg }}</div>
          <div class="vp-small vp-muted msg">{{ $t('workOrder.programNote') }}
            <el-button size="small" text type="primary" data-k="wo-open-plc" @click="emit('go', 'editor')">{{ $t('workOrder.openPlc') }}</el-button></div>
        </div>

        <div class="vp-card wo-sec" data-k="wo-test">
          <div class="sec-h"><b>{{ $t('workOrder.testRun') }}</b><span class="vp-small vp-muted">{{ $t('workOrder.testHint', [wo.verify?.seconds || 60]) }}</span></div>
          <div class="vp-row wrap">
            <el-button v-if="!run.testing" size="small" plain :loading="busy === 'test'" data-k="wo-test-start" @click="test('start')"><el-icon><VideoPlay /></el-icon>{{ $t('workOrder.startTest') }}</el-button>
            <el-button v-else size="small" type="success" plain :loading="busy === 'test'" data-k="wo-test-end" @click="test('end')"><el-icon><Finished /></el-icon>{{ $t('workOrder.finishTest') }}</el-button>
            <span v-if="run.testing" class="vp-small vp-muted">{{ $t('workOrder.testing') }}</span>
          </div>
          <div v-if="ts.msg" class="vp-small msg" :class="ts.ok === true ? 'vp-pass' : ts.ok === false ? 'vp-fail' : 'vp-muted'" data-k="wo-test-msg">{{ ts.msg }}</div>
        </div>

        <div class="vp-card wo-sec" data-k="wo-record">
          <div class="sec-h"><b>{{ $t('workOrder.record') }}</b><span class="vp-small vp-muted">{{ $t('workOrder.recordHint') }}</span></div>
          <div v-for="k in REC" :key="k.key" class="rec-row">
            <span class="vp-small rec-l">{{ k.label }}</span>
            <el-input v-model="rec[k.key]" type="textarea" :autosize="{ minRows: 1, maxRows: 4 }" size="small" :data-k="'wo-rec-' + k.key" @input="recDirty = true" />
          </div>
          <div class="vp-row"><el-button size="small" plain :loading="busy === 'rec'" data-k="wo-rec-save" @click="saveRecord">{{ $t('workOrder.saveRecord') }}</el-button>
            <span v-if="!recDirty && run.record" class="vp-small vp-pass">{{ $t('workOrder.recordSaved') }}</span></div>
        </div>

        <div class="vp-row submit-row">
          <el-button type="success" size="small" :loading="busy === 'submit'" data-k="wo-submit" @click="submit"><el-icon><Promotion /></el-icon>{{ $t('workOrder.submit') }}</el-button>
          <span class="vp-small" :class="submitWarn ? 'vp-fail' : 'vp-muted'">{{ submitWarn || $t('workOrder.submitHint') }}</span>
        </div>

        <el-collapse class="wo-log">
          <el-collapse-item :title="$t('workOrder.log', [run.log?.length || 0])" name="log">
            <div v-for="(e, i) in [...(run.log || [])].reverse()" :key="i" class="vp-small ev" :data-kind="e.kind">
              <span class="mono vp-muted">{{ fmtClock(e.at) }}</span> {{ evText(e) }}</div>
          </el-collapse-item>
        </el-collapse>
      </template>

      <!-- Result after submission: score, rubric rows, safety vetoes, the answer, path replay -->
      <div v-if="run?.status === 'submitted'" class="vp-card wo-res" data-k="wo-result">
        <div class="vp-row sp">
          <span class="vp-score" :class="score >= 60 ? 'vp-pass' : 'vp-fail'" data-k="wo-score">{{ score }}<small> / 100</small></span>
          <el-button size="small" type="primary" plain data-k="wo-replay" @click="replayId = run.id"><el-icon><Film /></el-icon>{{ $t('workOrder.replay') }}</el-button>
        </div>
        <div v-if="res.veto_fail" class="vp-small vp-fail" data-k="wo-veto-fail">{{ $t('workOrder.vetoFail') }}</div>
        <div v-for="v in res.vetoes || []" :key="v" class="vp-small vp-fail">{{ v }}</div>
        <div v-for="d in res.details || []" :key="d.key" class="det" :class="d.got >= d.weight - 1e-6 ? 'good' : 'bad'" :data-rule="d.key">
          <div class="vp-row sp"><span>{{ d.label }}</span><span class="num">{{ fmtNum(d.got) }}<span class="vp-muted"> / {{ fmtNum(d.weight) }}</span></span></div>
          <div class="vp-small vp-muted">{{ d.text }}</div>
        </div>
        <div v-if="run.answer" class="vp-small answer" data-k="wo-answer">{{ $t('workOrder.answer', [targetName(run.answer.target), run.answer.cause_label || run.answer.cause]) }}</div>
      </div>

      <div v-if="rubric.length" class="vp-small vp-muted rubric">{{ $t('workOrder.rubric') }} {{ rubric }}</div>
    </template>
    <WoReplay v-if="replayId" :rid="replayId" @close="replayId = 0" />
  </div>
</template>

<script setup lang="ts">
import { $t } from '../../i18n';
import { ElMessage, ElMessageBox } from 'element-plus';
import { computed, onBeforeUnmount, reactive, ref, watch } from 'vue';
import { get, post } from '../../api';
import { fmtNum, poll } from './util';
import WoReplay from './WoReplay.vue';
import { evText as woEv } from './wo';

/** 7.0 troubleshooting work order inside the lesson panel: accept → investigate → diagnose → lockout/tagout → repair → test run → record → submit.
 *  Every action is an event on the server; the score and the replay come from that log. */
const props = defineProps<{ aid: number; inSandbox: boolean; watching?: boolean; closed?: string; rules?: any[] }>();
const emit = defineEmits<{ (e: 'enter'): void; (e: 'go', where: string): void; (e: 'submitted'): void }>();

const wo = ref<any>(null);
const busy = ref('');
const replayId = ref(0);
const dg = reactive<any>({ target: '', cause: '', msg: '', ok: null });
const fx = reactive<any>({ target: '', action: '', msg: '', effect: '', bad: false });
const ts = reactive<any>({ msg: '', ok: null });
const safetyMsg = ref(''), safetyOk = ref(true);
const rec = reactive<any>({ phenomenon: '', cause: '', action: '', prevention: '' });
const recDirty = ref(false);
let stop: any = null;

const run = computed(() => wo.value?.run || null);
const active = computed(() => run.value?.status === 'active');
const exam = computed(() => wo.value?.mode === 'exam');
const rep = computed(() => wo.value?.wo?.report || {});
const res = computed(() => run.value?.result || {});
const score = computed(() => {
  const r = res.value;
  return r?.score === undefined ? 0 : Math.round((r.score / (r.max || 100)) * 1000) / 10;
});
const rubric = computed(() => (props.rules || []).map((r: any) => `${r.label} ${fmtNum(r.weight)}`).join(' · '));
const STEPS = [$t('workOrder.stInvestigate'), $t('workOrder.stDiagnose'), $t('workOrder.stLoto'), $t('workOrder.stRepair'), $t('workOrder.stTest'),
  $t('workOrder.stRecord'), $t('workOrder.stSubmit')];
const REC = [{ key: 'phenomenon', label: $t('workOrder.recPhenomenon') }, { key: 'cause', label: $t('workOrder.recCause') },
  { key: 'action', label: $t('workOrder.recAction') }, { key: 'prevention', label: $t('workOrder.recPrevention') }];
const stepIdx = computed(() => {
  const r = run.value;
  if (!r) return 0;
  if (r.record) return 6;
  if ((r.tests || []).some((t: any) => t.ok)) return 5;
  if (r.fixed) return 4;
  if (r.tag || !r.power) return 3;
  if (r.diagnosed) return 2;
  return r.diagnoses ? 1 : 0;
});
const fixActions = computed(() => (wo.value?.actions || []).filter((a: any) => a.id !== 'edit_program'));
const submitWarn = computed(() => (run.value && (run.value.tag || !run.value.power) ? $t('workOrder.restoreBeforeSubmit') : ''));
const groups = computed(() => {
  const ts_ = wo.value?.targets || [];
  return [
    { key: 'comp', label: $t('workOrder.groupComps'), items: ts_.filter((t: any) => t.kind === 'comp') },
    { key: 'io', label: $t('workOrder.groupIo'), items: ts_.filter((t: any) => t.kind === 'io') },
    { key: 'program', label: $t('workOrder.groupProgram'), items: ts_.filter((t: any) => t.kind === 'program') },
  ].filter((g) => g.items.length);
});
const optLabel = (t: any) => (t.kind === 'io' ? `${t.id}${t.addr ? ' ' + t.addr : ''} · ${t.label}` : t.label && t.label !== t.id ? `${t.id} ${t.label}` : t.id);
function targetName(id: string) {
  const t = (wo.value?.targets || []).find((x: any) => x.id === id);
  return t ? optLabel(t) : id;
}
const causeLabel = (id: string) => (wo.value?.causes || []).find((c: any) => c.id === id)?.label || id;
const actionLabel = (id: string) => (wo.value?.actions || []).find((a: any) => a.id === id)?.label || id;
const fmtClock = (ts_: number) => (ts_ ? new Date(ts_ * 1000).toTimeString().slice(0, 8) : '');
const evText = (e: any) => woEv(e, causeLabel, actionLabel);

async function load(quiet = true) {
  const r = await get(`/api/teach/assignments/${props.aid}/wo`, quiet).catch(() => null);
  if (!r) return;
  wo.value = r;
  if (!recDirty.value && r.run?.record) Object.assign(rec, r.run.record);
}
function startPoll() {
  stop?.();
  stop = poll(() => (active.value ? load() : undefined), 3000);
}
watch(() => props.aid, () => { wo.value = null; Object.assign(dg, { target: '', cause: '', msg: '', ok: null }); load(false); }, { immediate: true });
startPoll();
onBeforeUnmount(() => stop?.());

const url = (x: string) => `/api/teach/assignments/${props.aid}/wo/${x}`;
async function act<T>(name: string, fn: () => Promise<T>) {
  busy.value = name;
  try { return await fn(); } finally { busy.value = ''; }
}
async function accept(restart: boolean) {
  if (restart) await ElMessageBox.confirm($t('workOrder.restartConfirm'), $t('workOrder.restart'), { type: 'warning' });
  await act('accept', async () => {
    wo.value = await post(url('accept'), restart ? { restart: true } : {});
    Object.assign(dg, { target: '', cause: '', msg: '', ok: null });
    Object.assign(fx, { target: '', action: '', msg: '', effect: '', bad: false });
    Object.assign(ts, { msg: '', ok: null }); safetyMsg.value = '';
    for (const k of Object.keys(rec)) rec[k] = '';
    recDirty.value = false;
    emit('enter');
  });
}
async function diagnose() {
  await act('dg', async () => {
    const r = await post(url('diagnose'), { target: dg.target, cause: dg.cause });
    dg.msg = r.msg; dg.ok = r.ok;
    await load();
  });
}
async function setPower(on: boolean) {
  await act('power', async () => {
    try {
      await post(url('power'), { on }); safetyMsg.value = on ? $t('workOrder.evPowerOn') : $t('workOrder.evPowerOff'); safetyOk.value = true;
    } finally { await load(); }
  });
}
async function setTag(on: boolean) {
  await act('tag', async () => {
    try { await post(url('tag'), { on }); safetyMsg.value = on ? $t('workOrder.evTagOn') : $t('workOrder.evTagOff'); safetyOk.value = true; } finally { await load(); }
  });
}
async function verifyDead() {
  await act('verify', async () => {
    const r = await post(url('verify_dead'));
    safetyMsg.value = r.msg; safetyOk.value = !!r.dead;
    await load();
  });
}
async function fix() {
  await act('fix', async () => {
    const r = await post(url('fix'), { target: fx.target, action: fx.action });
    fx.msg = r.msg; fx.effect = r.effect || ''; fx.bad = !!r.vetoes?.length;
    await load();
  });
}
async function test(phase: 'start' | 'end') {
  await act('test', async () => {
    const r = await post(url('test'), { phase });
    ts.msg = r.msg; ts.ok = phase === 'end' ? !!r.ok : null;
    await load();
  });
}
async function saveRecord() {
  await act('rec', async () => {
    await post(url('record'), { ...rec });
    recDirty.value = false;
    await load();
  });
}
async function submit() {
  if (recDirty.value) await post(url('record'), { ...rec }).then(() => { recDirty.value = false; });
  await ElMessageBox.confirm(submitWarn.value || $t('workOrder.submitConfirm'), $t('workOrder.submit'), { type: submitWarn.value ? 'warning' : 'info' });
  await act('submit', async () => {
    wo.value = await post(url('submit'));
    ElMessage.success($t('workOrder.submitted', [score.value]));
    emit('submitted');
  });
}
defineExpose({ load });
</script>

<style scoped>
.wo { display: flex; flex-direction: column; gap: 8px; }
.wo-meta { margin-top: 4px; }
.wo-text { margin: 8px 0; padding: 8px 10px; border-left: 3px solid var(--el-color-warning); background: color-mix(in srgb, var(--el-color-warning) 8%, transparent); border-radius: 4px; line-height: 1.6; }
.wo-flow { display: flex; flex-wrap: wrap; gap: 4px; }
.wo-flow .st { font-size: 11px; padding: 1px 7px; border-radius: 10px; border: 1px solid var(--el-border-color); color: var(--el-text-color-secondary); }
.wo-flow .st.done { border-color: var(--el-color-success); color: var(--el-color-success); }
.wo-flow .st.cur { border-color: var(--el-color-primary); background: var(--el-color-primary); color: #fff; }
.sec-h { display: flex; align-items: baseline; gap: 8px; margin-bottom: 6px; flex-wrap: wrap; }
.wrap { flex-wrap: wrap; }
.sel-t { width: 210px; } .sel-c { width: 230px; }
.msg { margin-top: 6px; }
.opt-r { float: right; margin-left: 12px; }
.loto { display: flex; flex-direction: column; gap: 6px; }
.loto .li { display: flex; align-items: center; gap: 8px; padding: 4px 8px; border-radius: 6px; border: 1px solid var(--el-border-color-lighter); }
.loto .li.live { border-color: var(--el-color-danger-light-5); background: color-mix(in srgb, var(--el-color-danger) 6%, transparent); }
.loto .li.dead, .loto .li.ok { border-color: var(--el-color-success-light-5); background: color-mix(in srgb, var(--el-color-success) 6%, transparent); }
.rec-row { display: flex; gap: 8px; align-items: flex-start; margin-bottom: 6px; } .rec-l { width: 64px; flex: none; padding-top: 4px; }
.submit-row { gap: 10px; }
.wo-log .ev { padding: 2px 0; } .mono { font-family: Consolas, monospace; }
.wo-res .det { padding: 6px 0; border-top: 1px solid var(--el-border-color-lighter); } .wo-res .det.bad > .vp-row span:first-child { color: var(--el-color-danger); }
.wo-res .answer { margin-top: 8px; padding: 6px 8px; background: var(--el-fill-color-light); border-radius: 4px; }
.rubric { line-height: 1.6; }
</style>
