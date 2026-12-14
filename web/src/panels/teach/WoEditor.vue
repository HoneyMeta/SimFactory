<template>
  <el-dialog :model-value="modelValue" :title="$t('woEditor.title')" width="1180px" top="3vh" append-to-body destroy-on-close :close-on-click-modal="false"
             :before-close="beforeClose" data-k="woe-dialog" class="woe-dlg">
    <div class="woe" v-loading="loading">
      <aside class="woe-side">
        <div class="woe-side-h">
          <el-button size="small" type="primary" data-k="woe-new" @click="create()"><el-icon><Plus /></el-icon>{{ $t('woEditor.new') }}</el-button>
          <el-dropdown trigger="click" max-height="320px" @command="(id: string) => create(id)">
            <el-button size="small" data-k="woe-copy">{{ $t('woEditor.copy') }}<el-icon class="el-icon--right"><ArrowDown /></el-icon></el-button>
            <template #dropdown>
              <el-dropdown-menu>
                <el-dropdown-item v-for="w in lib" :key="w.id" :command="w.id" :data-copy="w.id">{{ w.title }}</el-dropdown-item>
              </el-dropdown-menu>
            </template>
          </el-dropdown>
        </div>
        <div class="vp-small vp-muted woe-side-t">{{ $t('woEditor.mine') }}</div>
        <div v-if="!mine.length" class="vp-small vp-muted woe-side-empty">{{ $t('woEditor.noMine') }}</div>
        <div class="woe-list">
          <div v-for="m in mine" :key="m.id" class="vp-item" :class="{ on: m.id === curId }" :data-wid="m.id" @click="pick(m.id)">
            <div class="t">{{ m.title }}</div>
            <div class="vp-small vp-muted">{{ $t('woEditor.nVariants', [m.variants]) }} · <span :class="'woe-st woe-st-' + m.status">{{ stLabel(m.status) }}</span></div>
          </div>
        </div>
      </aside>

      <main v-if="cur" class="woe-main" data-k="woe-form">
        <div v-if="chk" class="woe-chk" :class="chk.ok ? 'ok' : 'bad'" data-k="woe-check-res">
          <b>{{ chk.ok ? $t('woEditor.checkOk') : $t('woEditor.checkBad') }}</b>
          <span class="vp-small">{{ $t('woEditor.checkSum', [chk.variants.filter((v: any) => v.ok).length, chk.variants.length, chk.seconds ?? '—']) }}</span>
          <div v-if="chk.baseline" class="vp-small woe-ck-line" :class="chk.baseline.ok ? 'ok' : 'error'" data-k="woe-check-base">
            <el-icon><component :is="chk.baseline.ok ? 'CircleCheckFilled' : 'CircleCloseFilled'" /></el-icon>{{ chk.baseline.msg }}</div>
        </div>

        <!-- 1 work order and fault report -->
        <section class="woe-sec" data-k="woe-sec-base">
          <div class="woe-h"><span class="woe-n">1</span>{{ $t('woEditor.secBase') }}</div>
          <el-form label-width="124px" size="small" @submit.prevent>
            <el-form-item :label="$t('woEditor.fTitle')"><el-input v-model="cur.title" maxlength="60" show-word-limit data-k="woe-title" /></el-form-item>
            <el-form-item :label="$t('woEditor.fScene')">
              <el-select :model-value="cur.scene" filterable style="width: 100%" data-k="woe-scene" @change="onScene">
                <el-option v-for="s in meta?.scenes || []" :key="s.id" :value="s.id" :label="s.name" />
              </el-select>
            </el-form-item>
            <div class="woe-row">
              <el-form-item :label="$t('woEditor.fLevel')"><el-input-number v-model="cur.level" :min="1" :max="5" data-k="woe-level" /></el-form-item>
              <el-form-item :label="$t('woEditor.fMinutes')"><el-input-number v-model="cur.minutes" :min="5" :max="240" :step="5" data-k="woe-minutes" /></el-form-item>
            </div>
            <el-form-item :label="$t('woEditor.fSkills')">
              <el-select v-model="cur.skills" multiple filterable allow-create default-first-option :reserve-keyword="false" style="width: 100%" data-k="woe-skills"
                         :placeholder="$t('woEditor.skillsPh')">
                <el-option v-for="s in skillOpts" :key="s" :value="s" :label="s" />
              </el-select>
            </el-form-item>
            <div class="woe-row">
              <el-form-item :label="$t('woEditor.fFrom')"><el-input v-model="cur.report.from" maxlength="60" :placeholder="$t('woEditor.fromPh')" data-k="woe-from" /></el-form-item>
              <el-form-item :label="$t('woEditor.fTime')"><el-input v-model="cur.report.time" maxlength="20" placeholder="08:40" data-k="woe-time" /></el-form-item>
            </div>
            <el-form-item :label="$t('woEditor.fReport')">
              <el-input v-model="cur.report.text" type="textarea" :rows="3" maxlength="1000" :placeholder="$t('woEditor.reportPh')" data-k="woe-report" />
            </el-form-item>
          </el-form>
          <Issues :list="issuesOf('base')" />
        </section>

        <!-- 2 test-run acceptance -->
        <section class="woe-sec" data-k="woe-sec-verify">
          <div class="woe-h"><span class="woe-n">2</span>{{ $t('woEditor.secVerify') }}<span class="vp-small vp-muted woe-h-tip">{{ $t('woEditor.verifyTip') }}</span></div>
          <el-form label-width="124px" size="small" @submit.prevent>
            <div class="woe-row">
              <el-form-item :label="$t('woEditor.fSeconds')"><el-input-number v-model="cur.verify.seconds" :min="20" :max="600" :step="10" data-k="woe-seconds" /></el-form-item>
              <el-form-item :label="$t('woEditor.fMinOk')"><el-input-number v-model="cur.verify.min_ok" :min="1" :max="1000" data-k="woe-minok" /></el-form-item>
            </div>
            <el-form-item :label="$t('woEditor.fGood')">
              <el-select v-model="cur.verify.good" filterable style="width: 100%" data-k="woe-good">
                <el-option v-for="s in scene?.stats || []" :key="s.key" :value="s.key" :label="statText(s)" />
              </el-select>
            </el-form-item>
            <el-form-item :label="$t('woEditor.fZero')">
              <el-select v-model="cur.verify.zero" multiple filterable style="width: 100%" data-k="woe-zero">
                <el-option v-for="s in scene?.stats || []" :key="s.key" :value="s.key" :label="statText(s)" />
              </el-select>
            </el-form-item>
          </el-form>
          <div v-if="goodStat" class="vp-small vp-muted woe-hint">{{ $t('woEditor.baseHint', [goodStat.label, goodStat.value, cur.verify.min_ok]) }}</div>
          <Issues :list="issuesOf('verify')" />
        </section>

        <!-- 3 fault variants -->
        <section class="woe-sec" data-k="woe-sec-vars">
          <div class="woe-h"><span class="woe-n">3</span>{{ $t('woEditor.secVars') }}
            <span class="vp-small vp-muted woe-h-tip">{{ $t('woEditor.varsTip', [cur.variants.length, meta?.max_variants || 12]) }}</span>
            <span class="vp-grow" />
            <el-button size="small" type="primary" plain :disabled="cur.variants.length >= (meta?.max_variants || 12)" data-k="woe-add-var" @click="addVar()">
              <el-icon><Plus /></el-icon>{{ $t('woEditor.addVar') }}</el-button>
          </div>
          <div v-if="!cur.variants.length" class="vp-small vp-muted woe-empty">{{ $t('woEditor.noVars') }}</div>
          <div v-for="(v, i) in cur.variants" :key="v._k" class="woe-var" :data-var="v.id">
            <div class="woe-var-h">
              <span class="woe-vi">{{ i + 1 }}</span>
              <el-input v-model="v.title" size="small" maxlength="60" :placeholder="$t('woEditor.vTitlePh')" class="woe-vt" data-k="woe-v-title" />
              <span class="vp-small vp-muted">{{ $t('woEditor.vWeight') }}</span>
              <el-input-number v-model="v.weight" size="small" :min="0" :max="100" controls-position="right" class="woe-vw" data-k="woe-v-weight" />
              <el-tag v-if="done.includes(v.id)" size="small" type="info" effect="plain">{{ $t('woEditor.vDone') }}</el-tag>
              <span class="vp-grow" />
              <el-button link size="small" data-k="woe-v-dup" @click="dupVar(i)"><el-icon><CopyDocument /></el-icon>{{ $t('woEditor.vDup') }}</el-button>
              <el-tooltip :disabled="!done.includes(v.id)" :content="$t('woEditor.vDoneTip')">
                <span><el-button link size="small" type="danger" :disabled="done.includes(v.id)" data-k="woe-v-del" @click="delVar(i)">
                  <el-icon><Delete /></el-icon>{{ $t('woEditor.vDel') }}</el-button></span>
              </el-tooltip>
            </div>
            <div class="woe-var-b">
              <div class="woe-col">
                <div class="woe-sub">{{ $t('woEditor.subFault') }}</div>
                <el-radio-group :model-value="catOf(v)" size="small" data-k="woe-v-cat" @change="(c: any) => setCat(v, c)">
                  <el-radio-button value="part">{{ $t('woEditor.catPart') }}</el-radio-button>
                  <el-radio-button value="program">{{ $t('woEditor.catProgram') }}</el-radio-button>
                </el-radio-group>
                <template v-if="catOf(v) === 'part'">
                  <el-select :model-value="f0(v).target" filterable size="small" :placeholder="$t('woEditor.targetPh')" class="woe-w" data-k="woe-v-target"
                             @change="(t: string) => setTarget(v, t)">
                    <el-option-group :label="$t('woEditor.grpComp')">
                      <el-option v-for="t in comps" :key="t.id" :value="t.id" :label="`${t.id} · ${t.label}`" />
                    </el-option-group>
                    <el-option-group :label="$t('woEditor.grpIo')">
                      <el-option v-for="t in ios" :key="t.id" :value="t.id" :label="`${t.id} · ${t.label}${t.addr ? ' (' + t.addr + ')' : ''}`" />
                    </el-option-group>
                  </el-select>
                  <el-select :model-value="f0(v).fault" size="small" :placeholder="$t('woEditor.faultPh')" class="woe-w" :disabled="!f0(v).target" data-k="woe-v-fault"
                             @change="(k: string) => setFault(v, k)">
                    <el-option v-for="k in tgt(f0(v).target)?.faults || []" :key="k" :value="k" :label="meta?.faults?.[k] || k" />
                  </el-select>
                </template>
                <template v-else>
                  <el-radio-group :model-value="f0(v).kind" size="small" data-k="woe-v-pkind" @change="(k: any) => setPkind(v, k)">
                    <el-radio value="prog_param">{{ $t('woEditor.pParam') }}</el-radio>
                    <el-radio value="prog_logic">{{ $t('woEditor.pLogic') }}</el-radio>
                  </el-radio-group>
                  <el-input v-model="f0(v).find" type="textarea" :rows="2" size="small" :placeholder="$t('woEditor.findPh')" class="woe-mono" data-k="woe-v-find" />
                  <el-input v-model="f0(v).replace" type="textarea" :rows="2" size="small" :placeholder="$t('woEditor.replacePh')" class="woe-mono" data-k="woe-v-replace" />
                  <el-button link size="small" type="primary" data-k="woe-prog-toggle" @click="showProg = !showProg">{{ showProg ? $t('woEditor.hideProg') : $t('woEditor.showProg') }}</el-button>
                  <pre v-if="showProg" class="woe-prog" data-k="woe-prog">{{ scene?.program }}</pre>
                </template>
              </div>
              <div class="woe-col">
                <div class="woe-sub">{{ $t('woEditor.subAnswer') }}</div>
                <div class="vp-small woe-ans" data-k="woe-v-answer">
                  <template v-if="v.answer.target">{{ $t('woEditor.ansTarget', [tgtText(v.answer.target)]) }}
                    <span v-if="tgt(v.answer.target)?.kind === 'io'" class="vp-muted">{{ $t('woEditor.ansIoTip', [tgt(v.answer.target)?.comp || '—']) }}</span></template>
                  <span v-else class="vp-muted">{{ $t('woEditor.ansNone') }}</span>
                </div>
                <el-select v-model="v.answer.cause" size="small" :placeholder="$t('woEditor.causePh')" class="woe-w" data-k="woe-v-cause">
                  <el-option v-for="c in meta?.causes || []" :key="c.id" :value="c.id" :label="c.label" />
                </el-select>
                <div class="vp-small woe-fixes" data-k="woe-v-fixes">
                  <span class="vp-muted">{{ $t('woEditor.fixesTitle') }}</span>
                  <template v-if="fixesOf(v).length">
                    <el-tag v-for="x in fixesOf(v)" :key="x.id" size="small" :type="x.credit >= 1 ? 'success' : 'info'" effect="plain">
                      {{ x.label }} · {{ x.credit >= 1 ? $t('woEditor.full') : $t('woEditor.part', [Math.round(x.credit * 10)]) }}{{ x.loto ? ' · ' + $t('woEditor.loto') : '' }}</el-tag>
                  </template>
                  <span v-else class="vp-muted">—</span>
                </div>
                <el-input v-model="v.note" size="small" maxlength="200" :placeholder="$t('woEditor.notePh')" class="woe-w" data-k="woe-v-note" />
              </div>
            </div>
            <div class="woe-sub">{{ $t('woEditor.subRecord') }}<span class="vp-small vp-muted woe-h-tip">{{ $t('woEditor.recordTip') }}</span></div>
            <div class="woe-row woe-kw">
              <el-select v-model="v.record.cause" multiple filterable allow-create default-first-option :reserve-keyword="false" size="small"
                         :placeholder="$t('woEditor.kwCausePh')" data-k="woe-v-kwc">
                <el-option v-for="k in kwOpts(v, 'cause')" :key="k" :value="k" :label="k" />
              </el-select>
              <el-select v-model="v.record.action" multiple filterable allow-create default-first-option :reserve-keyword="false" size="small"
                         :placeholder="$t('woEditor.kwActionPh')" data-k="woe-v-kwa">
                <el-option v-for="k in kwOpts(v, 'action')" :key="k" :value="k" :label="k" />
              </el-select>
            </div>
            <div class="woe-rec">
              <el-input v-for="k in REC" :key="k" v-model="v.std_record[k]" size="small" maxlength="300" :data-k="'woe-v-rec-' + k">
                <template #prepend>{{ recLabel(k) }}</template>
              </el-input>
            </div>
            <Issues :list="issuesOf(v.id)" />
            <div v-if="chkOf(v.id)" class="woe-ck" data-k="woe-v-check">
              <div v-for="it in chkOf(v.id).items" :key="it.key" class="vp-small woe-ck-line" :class="it.level">
                <el-icon><component :is="it.level === 'ok' ? 'CircleCheckFilled' : it.level === 'warn' ? 'WarningFilled' : 'CircleCloseFilled'" /></el-icon>{{ it.msg }}
              </div>
            </div>
          </div>
        </section>
      </main>
      <main v-else class="woe-main woe-none vp-small vp-muted">{{ $t('woEditor.pickOrNew') }}</main>
    </div>
    <template #footer>
      <div class="woe-foot">
        <span v-if="cur" class="vp-small" data-k="woe-sum">
          <span :class="'woe-st woe-st-' + status">{{ stLabel(status) }}</span>
          <template v-if="dirty"> · <span class="vp-muted">{{ $t('woEditor.unsaved') }}</span></template>
          · <span :class="nErr ? 'woe-err' : nWarn ? 'woe-warn' : 'vp-muted'">{{ nErr || nWarn ? $t('woEditor.issuesN', [nErr, nWarn]) : $t('woEditor.noIssues') }}</span>
          <template v-if="used"> · <span class="vp-muted">{{ $t('woEditor.usedN', [used]) }}</span></template>
        </span>
        <span class="vp-grow" />
        <template v-if="cur">
          <el-button size="small" type="danger" plain :disabled="!!used" data-k="woe-del" @click="remove">{{ $t('woEditor.del') }}</el-button>
          <el-button size="small" :loading="busy === 'save'" data-k="woe-save" @click="save()">{{ $t('woEditor.save') }}</el-button>
          <el-button size="small" :loading="busy === 'check'" data-k="woe-check" @click="runCheck">{{ $t('woEditor.check') }}</el-button>
          <el-button size="small" type="primary" :loading="busy === 'publish'" data-k="woe-publish" @click="publish">{{ $t('woEditor.publish') }}</el-button>
        </template>
        <el-button size="small" data-k="woe-close" @click="beforeClose(() => emit('update:modelValue', false))">{{ $t('woEditor.close') }}</el-button>
      </div>
    </template>
  </el-dialog>
</template>

<script setup lang="ts">
import { $t } from '../../i18n';
import { ElMessage, ElMessageBox } from 'element-plus';
import { computed, defineComponent, h, ref, watch } from 'vue';
import { del, get, post, put } from '../../api';

/** 7.0 T7: form-based troubleshooting work-order editor (teachers add a work order without writing code).
 *  On open: start.copy = copy one from the library, start.id = open one of mine, start.create = make a new one. */
const props = defineProps<{ modelValue: boolean; start?: { copy?: string; id?: string; create?: boolean } | null }>();
const emit = defineEmits<{ (e: 'update:modelValue', v: boolean): void; (e: 'saved', id: string): void }>();

const REC = ['phenomenon', 'cause', 'action', 'prevention'];
const recLabel = (k: string) => ({ phenomenon: $t('woEditor.rec_phenomenon'), cause: $t('woEditor.rec_cause'), action: $t('woEditor.rec_action'),
  prevention: $t('woEditor.rec_prevention') } as Record<string, string>)[k] || k;
const meta = ref<any>(null);
const mine = ref<any[]>([]);
const lib = ref<any[]>([]);
const curId = ref('');
const cur = ref<any>(null);
const saved = ref('');
const issues = ref<any[]>([]);
const status = ref('draft');
const used = ref(0);
const done = ref<string[]>([]);
const scene = ref<any>(null);
const chk = ref<any>(null);
const busy = ref('');
const loading = ref(false);
const showProg = ref(false);
let seq = 0;
let blankId = '';     // a new empty draft that was never saved: deleted when the teacher leaves it (copy, another draft, close)

const Issues = defineComponent({
  props: { list: { type: Array, default: () => [] } },
  setup(p: any) {
    return () => (p.list.length ? h('div', { class: 'woe-iss', 'data-k': 'woe-issues' }, p.list.map((x: any) =>
      h('div', { class: 'vp-small ' + (x.level === 'error' ? 'woe-err' : 'woe-warn') }, '• ' + x.msg))) : null);
  },
});

const comps = computed(() => (scene.value?.targets || []).filter((t: any) => t.kind === 'comp'));
const ios = computed(() => (scene.value?.targets || []).filter((t: any) => t.kind === 'io'));
const tgt = (id: string) => (scene.value?.targets || []).find((t: any) => t.id === id);
const tgtText = (id: string) => { const t = tgt(id); return t ? `${t.id} · ${t.label}` : id; };
const goodStat = computed(() => (scene.value?.stats || []).find((s: any) => s.key === cur.value?.verify?.good));
const statText = (s: any) => $t('woEditor.statOpt', [s.label, s.key, s.value]);
const skillOpts = computed(() => [$t('woEditor.sk1'), $t('woEditor.sk2'), $t('woEditor.sk3'), $t('woEditor.sk4'), $t('woEditor.sk5')]);
const plain = (o: any) => JSON.stringify(o, (k, v) => (k === '_k' ? undefined : v));
const dirty = computed(() => !!cur.value && plain(cur.value) !== saved.value);
const nErr = computed(() => issues.value.filter((x) => x.level === 'error').length);
const nWarn = computed(() => issues.value.filter((x) => x.level === 'warn').length);
const issuesOf = (where: string) => issues.value.filter((x) => x.where === where);
const chkOf = (id: string) => chk.value?.variants?.find((x: any) => x.id === id);
const stLabel = (s: string) => (s === 'published' ? $t('woEditor.stPublished') : s === 'changed' ? $t('woEditor.stChanged') : $t('woEditor.stDraft'));

const NOFAULT = { cat: 'part', target: '', fault: '' };
const f0 = (v: any) => v.inject[0] || NOFAULT;
const catOf = (v: any) => (f0(v).cat === 'program' ? 'program' : 'part');
const kindOf = (v: any) => (catOf(v) === 'program' ? f0(v).kind || 'prog_param' : f0(v).fault);
function bestOf(kind: string) {
  const fx = meta.value?.fixes?.[kind] || {};
  return Object.keys(fx).sort((a, b) => fx[b] - fx[a])[0];
}
function fixesOf(v: any) {
  const fx = meta.value?.fixes?.[kindOf(v)] || {};
  return Object.keys(fx).sort((a, b) => fx[b] - fx[a]).map((id) => {
    const a = (meta.value?.actions || []).find((x: any) => x.id === id) || {};
    return { id, label: a.label || id, loto: a.loto, credit: fx[id] };
  });
}
function kwOpts(v: any, which: 'cause' | 'action') {
  const kind = kindOf(v);
  const base = which === 'cause' ? meta.value?.kw?.cause?.[kind] || [] : meta.value?.kw?.action?.[bestOf(kind)] || [];
  const t = tgt(f0(v).target);
  const extra = which === 'cause' && t && catOf(v) === 'part' ? [t.id, t.label] : [];
  return [...new Set([...extra, ...base, ...(v.record[which] || [])])];
}
/** After a fault is picked: fill in the cause, the name and the record keywords from it while they are still empty (the teacher can change them). */
function autofill(v: any) {
  const kind = kindOf(v);
  if (!kind) return;
  const want = meta.value?.cause_of_kind?.[kind];
  if (want && (!v.answer.cause || v._autoCause)) { v.answer.cause = want; v._autoCause = true; }
  if (catOf(v) === 'part') v.answer.target = f0(v).target;
  else v.answer.target = 'PLC';
  if (!v.title || v._autoTitle) {
    const t = catOf(v) === 'part' ? tgt(f0(v).target)?.label || f0(v).target : $t('woEditor.catProgram');
    v.title = `${t} · ${meta.value?.faults?.[kind] || kind}`.slice(0, 60);
    v._autoTitle = true;
  }
  if (!v.record.cause.length) v.record.cause = kwOpts(v, 'cause').slice(0, 4);
  if (!v.record.action.length) v.record.action = (meta.value?.kw?.action?.[bestOf(kind)] || []).slice(0, 3);
}
function setCat(v: any, c: string) {
  v.inject = [c === 'program' ? { cat: 'program', target: 'PLC', kind: 'prog_param', find: '', replace: '' } : { cat: 'part', target: '', fault: '' }];
  v.answer = { target: c === 'program' ? 'PLC' : '', cause: '' };
  v._autoCause = true;
  if (c === 'program') autofill(v);
}
function setTarget(v: any, t: string) {
  const f = f0(v);
  f.target = t;
  const ok = tgt(t)?.faults || [];
  if (!ok.includes(f.fault)) f.fault = ok[0] || '';
  autofill(v);
}
function setFault(v: any, k: string) { f0(v).fault = k; autofill(v); }
function setPkind(v: any, k: string) { f0(v).kind = k; autofill(v); }

function blankVar() {
  const ids = new Set(cur.value.variants.map((x: any) => x.id));
  let n = cur.value.variants.length + 1;
  while (ids.has('v' + n)) n++;
  return { _k: ++seq, id: 'v' + n, title: '', weight: 1, inject: [{ cat: 'part', target: '', fault: '' }], answer: { target: '', cause: '' },
    record: { cause: [], action: [] }, std_record: { phenomenon: '', cause: '', action: '', prevention: '' }, note: '', _autoCause: true, _autoTitle: true };
}
function addVar() { cur.value.variants.push(blankVar()); }
function dupVar(i: number) {
  const c = JSON.parse(plain(cur.value.variants[i]));
  const b = blankVar();
  cur.value.variants.splice(i + 1, 0, { ...c, _k: b._k, id: b.id, title: (c.title || '') + $t('woEditor.dupSuffix') });
}
async function delVar(i: number) {
  const v = cur.value.variants[i];
  if (v.title || f0(v).target || f0(v).find) await ElMessageBox.confirm($t('woEditor.delVarQ', [v.title || v.id]), { type: 'warning' });
  cur.value.variants.splice(i, 1);
}

function load(d: any) {
  const w = JSON.parse(JSON.stringify(d.wo));
  w.report ||= { from: '', time: '', text: '' };
  w.verify ||= { seconds: 60, good: '', min_ok: 3, zero: [] };
  w.skills ||= [];
  for (const v of w.variants || []) {
    v._k = ++seq;
    v.inject ||= [];
    if (!v.inject.length) v.inject.push({ cat: 'part', target: '', fault: '' });
    v.answer ||= { target: '', cause: '' };
    v.record ||= { cause: [], action: [] };
    v.std_record ||= { phenomenon: '', cause: '', action: '', prevention: '' };
    v.note ||= '';
    delete v.path;
  }
  cur.value = w;
  saved.value = plain(w);
  issues.value = d.issues || [];
  status.value = d.status || 'draft';
  if (d.used !== undefined) used.value = d.used;
  if (d.done_variants) done.value = d.done_variants;
}
async function loadScene(sid: string) {
  scene.value = sid ? await get(`/api/teach/wo-author/scenes/${encodeURIComponent(sid)}`, true).catch(() => null) : null;
}
async function refresh() {
  const r = await get('/api/teach/wo-author');
  mine.value = r.mine || [];
  lib.value = r.library || [];
}
async function dropBlank() {
  if (!blankId || blankId !== curId.value) return;
  const id = blankId;
  blankId = '';
  await del(`/api/teach/wo-author/${encodeURIComponent(id)}`).catch(() => undefined);
  await refresh();
}
async function pick(id: string) {
  if (id === curId.value) return;
  if (dirty.value) await ElMessageBox.confirm($t('woEditor.leaveQ'), { type: 'warning' });
  await dropBlank();
  loading.value = true;
  try {
    const d = await get(`/api/teach/wo-author/${encodeURIComponent(id)}`);
    curId.value = id;
    chk.value = null;
    await loadScene(d.wo.scene);
    load(d);
  } finally { loading.value = false; }
}
async function create(copy?: string) {
  if (dirty.value) await ElMessageBox.confirm($t('woEditor.leaveQ'), { type: 'warning' });
  await dropBlank();
  const r = await post('/api/teach/wo-author', copy ? { copy } : {});
  await refresh();
  curId.value = '';
  saved.value = '';
  cur.value = null;
  await pick(r.id);
  if (!copy && cur.value) {
    if (!cur.value.variants.length) addVar();
    saved.value = plain(cur.value);              // the starting variant is not a change of the teacher's
    blankId = r.id;
  }
}
async function onScene(sid: string) {
  if (sid === cur.value.scene) return;
  if (cur.value.variants.some((v: any) => f0(v).target || f0(v).find)) await ElMessageBox.confirm($t('woEditor.sceneQ'), { type: 'warning' });
  cur.value.scene = sid;
  await loadScene(sid);
  const df = scene.value?.defaults || {};
  cur.value.verify = { seconds: df.seconds || 60, good: df.good || '', min_ok: df.min_ok || 3, zero: df.zero || [] };
  for (const v of cur.value.variants) setCat(v, catOf(v));
}
function body() {
  const w = JSON.parse(plain(cur.value));
  for (const v of w.variants) { delete v._autoCause; delete v._autoTitle; }
  return w;
}
async function save(quiet = false) {
  busy.value = busy.value || 'save';
  try {
    const r = await put(`/api/teach/wo-author/${encodeURIComponent(curId.value)}`, { wo: body() });
    if (blankId === curId.value) blankId = '';
    const keep = cur.value;
    issues.value = r.issues || [];
    status.value = r.status || status.value;
    saved.value = plain(keep);
    if (!quiet) ElMessage.success($t('woEditor.saved'));
    await refresh();
    return r;
  } finally { if (busy.value === 'save') busy.value = ''; }
}
async function runCheck() {
  busy.value = 'check';
  try {
    if (dirty.value) await save(true);
    chk.value = await post(`/api/teach/wo-author/${encodeURIComponent(curId.value)}/check`);
    issues.value = chk.value.issues || issues.value;
    if (chk.value.ok) ElMessage.success($t('woEditor.checkOk'));
    else ElMessage.warning($t('woEditor.checkBad'));
  } finally { busy.value = ''; }
}
async function publish() {
  busy.value = 'publish';
  try {
    if (dirty.value) await save(true);
    const r = await post(`/api/teach/wo-author/${encodeURIComponent(curId.value)}/publish`);
    chk.value = r.check || chk.value;
    if (r.check) issues.value = r.check.issues || issues.value;
    if (r.ok) {
      status.value = 'published';
      ElMessage.success($t('woEditor.published'));
      emit('saved', curId.value);
      await refresh();
    } else ElMessage.warning($t('woEditor.publishBlocked'));
  } finally { busy.value = ''; }
}
async function remove() {
  await ElMessageBox.confirm($t('woEditor.delQ', [cur.value.title]), { type: 'warning' });
  await del(`/api/teach/wo-author/${encodeURIComponent(curId.value)}`);
  const id = curId.value;
  if (blankId === id) blankId = '';
  cur.value = null;
  curId.value = '';
  saved.value = '';
  await refresh();
  emit('saved', id);
}
async function beforeClose(done_: () => void) {
  if (dirty.value) {
    try { await ElMessageBox.confirm($t('woEditor.closeQ'), { type: 'warning' }); } catch { return; }
  }
  await dropBlank();
  done_();
  emit('update:modelValue', false);
}

watch(() => props.modelValue, async (open) => {
  if (!open) return;
  loading.value = true;
  try {
    meta.value = meta.value || await get('/api/teach/wo-author/meta');
    await refresh();
  } finally { loading.value = false; }
  const st = props.start || {};
  if (st.copy) await create(st.copy);
  else if (st.id) await pick(st.id);
  else if (st.create) await create();
  else if (mine.value.length && !curId.value) await pick(mine.value[0].id);
}, { immediate: true });
</script>

<style scoped>
.woe { display: flex; gap: 12px; height: 74vh; min-height: 420px; }
.woe-side { width: 220px; flex: none; display: flex; flex-direction: column; min-height: 0; }
.woe-side-h { display: flex; gap: 6px; margin-bottom: 8px; }
.woe-side-t { margin: 2px 0 4px; }
.woe-side-empty { padding: 6px 2px; }
.woe-list { overflow: auto; display: flex; flex-direction: column; gap: 6px; min-height: 0; }
.woe-main { flex: 1; min-width: 0; overflow: auto; border-left: 1px solid var(--el-border-color-lighter); padding: 0 6px 0 14px; }
.woe-none { display: flex; align-items: center; justify-content: center; }
.woe-sec { margin-bottom: 14px; }
.woe-h { display: flex; align-items: center; gap: 6px; font-weight: 600; font-size: 13px; margin-bottom: 8px; position: sticky; top: 0; z-index: 2;
  background: var(--el-bg-color-overlay); padding: 4px 0; }
.woe-h-tip { font-weight: 400; margin-left: 6px; }
.woe-n { display: inline-flex; align-items: center; justify-content: center; width: 18px; height: 18px; border-radius: 50%; background: var(--el-color-primary);
  color: var(--el-color-white); font-size: 11px; flex: none; }
.woe-row { display: flex; gap: 12px; }
.woe-row > * { flex: 1; min-width: 0; }
.woe-hint { margin: -4px 0 4px 124px; }
.woe-empty { padding: 8px 0; }
.woe-var { border: 1px solid var(--el-border-color-light); border-radius: 6px; padding: 8px 10px; margin-bottom: 10px; background: var(--el-fill-color-blank); }
.woe-var-h { display: flex; align-items: center; gap: 8px; margin-bottom: 6px; }
.woe-vi { font-weight: 600; color: var(--el-color-primary); width: 16px; text-align: center; }
.woe-vt { flex: 1; max-width: 480px; }
.woe-vw { width: 90px; }
.woe-var-b { display: flex; gap: 16px; }
.woe-col { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 6px; align-items: flex-start; }
.woe-w { width: 100%; }
.woe-sub { font-size: 12px; font-weight: 600; color: var(--el-text-color-regular); margin: 4px 0 2px; }
.woe-mono :deep(textarea) { font-family: var(--el-font-family-mono, Consolas, monospace); font-size: 12px; }
.woe-prog { max-height: 200px; overflow: auto; width: 100%; margin: 0; padding: 6px 8px; font-size: 11px; background: var(--el-fill-color-light);
  border-radius: 4px; white-space: pre; }
.woe-ans { line-height: 1.6; }
.woe-fixes { display: flex; flex-wrap: wrap; gap: 4px; align-items: center; }
.woe-kw { margin: 2px 0 6px; }
.woe-rec { display: grid; grid-template-columns: 1fr 1fr; gap: 6px; }
.woe-rec :deep(.el-input-group__prepend) { padding: 0 8px; min-width: 64px; justify-content: center; }
.woe-iss { margin-top: 6px; }
.woe-err { color: var(--el-color-danger); }
.woe-warn { color: var(--el-color-warning-dark-2, var(--el-color-warning)); }
.woe-ck { margin-top: 6px; border-top: 1px dashed var(--el-border-color-light); padding-top: 4px; }
.woe-ck-line { display: flex; align-items: flex-start; gap: 4px; line-height: 1.5; }
.woe-ck-line .el-icon { margin-top: 3px; flex: none; }
.woe-ck-line.ok .el-icon { color: var(--el-color-success); }
.woe-ck-line.warn .el-icon { color: var(--el-color-warning); }
.woe-ck-line.error { color: var(--el-color-danger); }
.woe-chk { border-radius: 6px; padding: 6px 10px; margin: 0 0 10px; display: flex; flex-wrap: wrap; gap: 4px 10px; align-items: center; }
.woe-chk.ok { background: var(--el-color-success-light-9); border: 1px solid var(--el-color-success-light-5); }
.woe-chk.bad { background: var(--el-color-danger-light-9); border: 1px solid var(--el-color-danger-light-5); }
.woe-chk .woe-ck-line { flex-basis: 100%; }
.woe-st { font-weight: 500; }
.woe-st-published { color: var(--el-color-success); }
.woe-st-changed { color: var(--el-color-warning-dark-2, var(--el-color-warning)); }
.woe-st-draft { color: var(--el-text-color-secondary); }
.woe-foot { display: flex; align-items: center; gap: 8px; }
</style>
