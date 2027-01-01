<template>
  <!-- Write permit (F4): which connection, which points, how long, for whom. Every write still goes through the safety gate. -->
  <el-dialog :model-value="modelValue" :title="$t('devio.grantPermit')" width="560px" append-to-body @update:model-value="(v: boolean) => emit('update:modelValue', v)">
    <el-form label-width="96px" size="small">
      <el-form-item :label="$t('devio.connection')">
        <el-select v-model="f.conn" style="width:100%" data-k="permit-conn">
          <el-option v-for="c in conns" :key="c.id" :value="c.id" :label="`${c.id}${c.block ? ' · ' + c.block : ''}`" :disabled="c.access !== 'rw'">
            <span>{{ c.id }}</span><span class="muted small"> · {{ c.block }} · {{ stateText(c.state) }}</span><span v-if="c.access !== 'rw'" class="small bad"> · {{ $t('devio.readOnly') }}</span>
          </el-option>
        </el-select>
      </el-form-item>
      <el-form-item :label="$t('devio.points')">
        <el-select v-model="f.points" multiple clearable collapse-tags collapse-tags-tooltip :placeholder="$t('devio.allWritablePoints')" style="width:100%">
          <el-option v-for="t in writable" :key="t.name" :value="t.name" :label="t.label ? `${t.name} · ${t.label}` : t.name">
            <span class="mono">{{ t.name }}</span><span class="muted small"> {{ t.label }}</span><span v-if="t.risk" class="small warn"> · {{ t.risk }}</span></el-option>
        </el-select>
      </el-form-item>
      <el-form-item :label="$t('devio.duration')">
        <el-radio-group v-model="f.minutes"><el-radio-button v-for="m in [5, 10, 20, 45, 90]" :key="m" :value="m">{{ $t('devio.nMin', [m]) }}</el-radio-button></el-radio-group>
      </el-form-item>
      <el-form-item :label="$t('devio.forUser')"><el-input v-model="f.user" :placeholder="$t('devio.forUserHint')" /></el-form-item>
      <el-form-item :label="$t('devio.note')"><el-input v-model="f.note" maxlength="80" /></el-form-item>
      <el-form-item v-if="admin"><el-checkbox v-model="f.force">{{ $t('devio.skipVirtualGate') }}</el-checkbox></el-form-item>
    </el-form>
    <ul class="small muted rules"><li>{{ $t('devio.permitRule1') }}</li><li>{{ $t('devio.permitRule2') }}</li><li>{{ $t('devio.permitRule3') }}</li><li>{{ $t('devio.permitRule4') }}</li></ul>
    <template #footer><el-button @click="emit('update:modelValue', false)">{{ $t('common.cancel') }}</el-button>
      <el-button type="primary" :disabled="!f.conn" data-k="permit-grant" @click="grant">{{ $t('devio.grant') }}</el-button></template>
  </el-dialog>
</template>

<script setup lang="ts">
import { $t } from '../i18n';
import { ElMessage } from 'element-plus';
import { computed, reactive, watch } from 'vue';
import { post } from '../api';
import { DP, isAdminRole, stateText } from './devio';

const props = defineProps<{ modelValue: boolean; pid: string; conns: any[]; initial?: string }>();
const emit = defineEmits<{ (e: 'update:modelValue', v: boolean): void; (e: 'granted'): void }>();
const admin = isAdminRole();
const f = reactive<any>({ conn: '', points: [], minutes: 20, user: '', note: '', force: false });
const writable = computed(() => (props.conns.find((c) => c.id === f.conn)?.tags || []).filter((t: any) => String(t.access || '').includes('w') && !t.internal));
async function grant() {
  await post(`${DP(props.pid)}/permit`, { conn: f.conn, points: f.points.length ? f.points : null, minutes: f.minutes, user: f.user, note: f.note, force: f.force || undefined });
  ElMessage.success($t('devio.permitGranted'));
  emit('granted'); emit('update:modelValue', false);
}
watch(() => props.modelValue, (o) => {
  if (!o) return;
  Object.assign(f, { conn: props.initial || props.conns.find((c) => c.access === 'rw')?.id || '', points: [], minutes: 20, user: '', note: '', force: false });
});
watch(() => f.conn, () => { f.points = []; });
</script>

<style scoped>
.rules { padding-left: 18px; margin: 4px 0 0; }
.bad { color: var(--el-color-danger); } .warn { color: var(--el-color-warning); }
</style>
