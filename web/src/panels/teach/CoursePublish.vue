<template>
  <div class="vp course-publish">
    <div class="cp-body">
      <div class="side">
        <div class="cp-h"><span class="cp-n">1</span>{{ $t('coursePick.stepCourse') }}</div>
        <div v-for="c in list" :key="c.id" class="vp-item" :class="{ on: sel === c.id }" @click="sel = c.id" :data-course="c.id">
          <div class="vp-row sp"><span class="t">{{ c.name }}</span><span class="vp-small vp-muted">{{ $t('coursePublish.n0Lessons', [c.lessons]) }}</span></div>
          <div class="vp-small vp-muted" style="margin-top: 3px">{{ c.classes.length ? $t('coursePublish.publishedTo') + c.classes.map((x: any) => x.class_name).join($t('common.k360')) : $t('coursePublish.notPublished') }}</div>
        </div>
      </div>
      <div class="main" v-if="course" data-k="cp-lessons">
        <div class="cp-h"><span class="cp-n">2</span>{{ $t('coursePick.stepLessons') }}
          <span class="vp-small vp-muted cp-cnt" data-k="cp-picked">{{ $t('coursePick.picked', [picked.size, allIds.length]) }}</span>
          <span class="vp-grow" />
          <el-button link size="small" type="primary" data-k="cp-all" @click="pickAll(true)">{{ $t('coursePick.all') }}</el-button>
          <el-button link size="small" data-k="cp-none" @click="pickAll(false)">{{ $t('coursePick.none') }}</el-button>
        </div>
        <div class="vp-small vp-muted" style="margin-bottom: 6px">{{ course.desc }}</div>
        <div v-for="ch in course.chapters" :key="ch.id" class="ch" :data-ch="ch.id">
          <div class="chtitle">
            <el-checkbox :model-value="chState(ch) === 'all'" :indeterminate="chState(ch) === 'some'" :disabled="ch.lessons.every((l: any) => have.has(l.id))"
                         @change="(v: any) => pickCh(ch, !!v)">{{ ch.title }}</el-checkbox>
          </div>
          <div v-for="l in ch.lessons" :key="l.id" class="ln vp-small" :data-lesson="l.id">
            <el-checkbox :model-value="have.has(l.id) || picked.has(l.id)" :disabled="have.has(l.id)" @change="(v: any) => pickOne(l.id, !!v)">
              <span class="kind" :class="l.kind">{{ KIND_CN[l.kind] }}</span>{{ l.title }}</el-checkbox>
            <el-tag v-if="have.has(l.id)" size="small" type="success" effect="plain" class="cp-have">{{ $t('coursePick.already') }}</el-tag>
          </div>
        </div>
      </div>
    </div>
    <div class="cp-foot">
      <div class="cp-h"><span class="cp-n">3</span>{{ $t('coursePick.stepPublish') }}</div>
      <el-form inline size="small" @submit.prevent>
        <el-form-item :label="$t('common.publishToClass')">
          <el-select v-model="classId" :placeholder="$t('common.selectClass')" style="width: 220px" data-k="cp-class">
            <el-option v-for="c in classes" :key="c.id" :value="c.id" :label="$t('common.n01Members', [c.name, c.students])" />
          </el-select>
        </el-form-item>
        <el-form-item><el-switch v-model="openAll" :active-text="$t('coursePublish.openAllLessonsNoSequential')" /></el-form-item>
        <el-form-item><el-switch v-model="tutor" :active-text="$t('coursePublish.allowAiTutor')" /></el-form-item>
        <el-form-item :label="$t('common.deadline')">
          <el-date-picker v-model="due" type="datetime" value-format="YYYY-MM-DD HH:mm" format="YYYY-MM-DD HH:mm" :placeholder="$t('common.noTimeLimit')" clearable style="width: 180px" data-k="cp-due" />
        </el-form-item>
        <el-form-item :label="$t('common.correctAnswer')">
          <el-select v-model="reveal" style="width: 130px" data-k="cp-reveal"><el-option v-for="o in REVEAL_OPTS" :key="o.v" :value="o.v" :label="o.l" /></el-select>
        </el-form-item>
      </el-form>
      <div class="vp-small vp-muted" style="margin: -6px 0 6px" data-k="cp-reveal-hint">{{ $t('coursePublish.quizzesAndMultipleChoiceQuestions', [revealHint(reveal, due)]) }}</div>
      <div class="vp-row sp">
        <span class="vp-small" data-k="cp-summary">
          <template v-if="course && classId">
            <b v-if="newIds.length">{{ $t('coursePick.willPublish', [newIds.length]) }}</b>
            <span v-else class="vp-muted">{{ $t('coursePick.nothingNew') }}</span>
            <span v-if="have.size && newIds.length" class="vp-muted">{{ $t('coursePick.alreadyN', [have.size]) }}</span>
            <span v-if="newIds.length && !openAll && newIds.length < allIds.length" class="vp-muted"> · {{ $t('coursePick.lockHint') }}</span>
          </template>
          <span v-else class="vp-muted">{{ $t('coursePublish.publishingCreatesOneAssignmentPer') }}</span>
        </span>
        <span>
          <el-button size="small" @click="emit('cancel')">{{ $t('common.cancel') }}</el-button>
          <el-button size="small" type="primary" :disabled="!sel || !classId || (!picked.size && !have.size)" :loading="saving" data-k="cp-publish" @click="publish">{{ $t('common.publishCourse') }}</el-button>
        </span>
      </div>
      <div v-if="!classes.length" class="vp-small vp-fail" style="margin-top: 6px">{{ $t('coursePublish.noClassesYetCreateA') }}</div>
    </div>
  </div>
</template>

<script setup lang="ts">
// 7.0 T2: start teaching in three steps: (1) choose a course, (2) choose its lessons (all by default; ones already published to the class are locked), (3) choose the class and publish.
import { $t } from '../../i18n';
import { ElMessage } from 'element-plus';
import { computed, onMounted, reactive, ref, watch } from 'vue';
import { get, post } from '../../api';
import { REVEAL_OPTS, revealHint, teachBus } from './util';
import './panel.css';

const props = defineProps<{ classId?: number; course?: string }>();
const emit = defineEmits<{ (e: 'done', v: { course: string; class_id: number }): void; (e: 'cancel'): void }>();
const KIND_CN: Record<string, string> = { cell: 'PLC', plant: $t('common.line'), diagnose: $t('common.troubleshooting'), quiz: $t('common.quiz'), point: $t('common.clickToSelect'), mes: 'MES', workorder: $t('workOrder.kind') };
const list = ref<any[]>([]);
const classes = ref<any[]>([]);
const sel = ref(props.course || '');
const classId = ref<number | null>(props.classId || null);
const openAll = ref(false);
const tutor = ref(true);
const due = ref<string | null>(null);
const reveal = ref('submit');
const saving = ref(false);
const picked = reactive(new Set<string>());
const course = computed(() => list.value.find((c) => c.id === sel.value));
const allIds = computed<string[]>(() => (course.value?.chapters || []).flatMap((ch: any) => ch.lessons.map((l: any) => l.id)));
/** Lessons of this course already published to the chosen class. */
const have = computed(() => new Set<string>((course.value?.classes || []).find((x: any) => x.class_id === classId.value)?.lessons || []));
const newIds = computed(() => allIds.value.filter((id) => picked.has(id) && !have.value.has(id)));

function pickAll(on: boolean) { picked.clear(); if (on) for (const id of allIds.value) picked.add(id); }
function pickOne(id: string, on: boolean) { if (on) picked.add(id); else picked.delete(id); }
function pickCh(ch: any, on: boolean) { for (const l of ch.lessons) if (!have.value.has(l.id)) pickOne(l.id, on); }
function chState(ch: any) {
  const n = ch.lessons.filter((l: any) => have.value.has(l.id) || picked.has(l.id)).length;
  return n === 0 ? 'none' : n === ch.lessons.length ? 'all' : 'some';
}
watch(sel, () => pickAll(true));

async function publish() {
  if (!newIds.value.length && !have.value.size) { ElMessage.warning($t('coursePick.pickOne')); return; }
  saving.value = true;
  try {
    const lessons = picked.size === allIds.value.length ? undefined : [...picked];
    const r = await post(`/api/teach/courses/${sel.value}/publish`, { class_id: classId.value, open_all: openAll.value, tutor: tutor.value, due: due.value || null, reveal: reveal.value, lessons });
    ElMessage.success(r.created ? $t('coursePublish.published0AssignmentsCreated', [r.created]) : $t('coursePublish.thisCourseWasAlreadyPublished'));
    emit('done', { course: sel.value, class_id: classId.value! });
  } finally { saving.value = false; }
}
watch(() => teachBus.classes, async () => { classes.value = await get('/api/teach/classes'); });
onMounted(async () => {
  [list.value, classes.value] = await Promise.all([get('/api/teach/courses'), get('/api/teach/classes')]);
  if (!sel.value && list.value.length) sel.value = list.value.find((c) => c.id === 'machining')?.id || list.value[0].id;
  else pickAll(true);
  if (!classId.value && classes.value.length === 1) classId.value = classes.value[0].id;
});
</script>

<style scoped>
.course-publish { background: transparent; }
.cp-body { display: flex; gap: 12px; height: 46vh; min-height: 300px; }
.cp-body .side { width: 240px; flex: none; overflow: auto; display: flex; flex-direction: column; gap: 6px; }
.cp-body .main { flex: 1; overflow: auto; border-left: 1px solid var(--el-border-color-lighter); padding-left: 12px; }
.cp-h { display: flex; align-items: center; gap: 6px; font-weight: 600; font-size: 13px; margin-bottom: 6px; }
.cp-body .cp-h { position: sticky; top: 0; z-index: 2; background: var(--el-bg-color-overlay); padding: 2px 0; margin-bottom: 4px; }
.cp-n { display: inline-flex; align-items: center; justify-content: center; width: 18px; height: 18px; border-radius: 50%; background: var(--el-color-primary); color: var(--el-color-white); font-size: 11px; flex: none; }
.cp-cnt { font-weight: 400; margin-left: 4px; }
.chtitle { font-weight: 600; font-size: 13px; margin: 8px 0 2px; }
.ln { padding: 0 0 0 18px; display: flex; gap: 6px; align-items: center; }
.ln :deep(.el-checkbox) { height: 24px; }
.ln :deep(.el-checkbox__label) { font-size: 12px; display: inline-flex; gap: 6px; align-items: center; }
.cp-have { margin-left: 2px; }
.kind { font-size: 11px; padding: 0 5px; border-radius: 3px; background: var(--el-fill-color); color: var(--el-text-color-secondary); }
.kind.plant { background: var(--el-color-primary-light-9); color: var(--el-color-primary); }
.kind.diagnose, .kind.workorder { background: var(--el-color-danger-light-9); color: var(--el-color-danger); }
.cp-foot { border-top: 1px solid var(--el-border-color-lighter); padding-top: 10px; margin-top: 10px; }
</style>
