<template>
  <!-- Driver config form generated from the driver's CONFIG_SCHEMA (JSON schema subset: string / number / integer / boolean / enum). -->
  <div class="sf">
    <div v-for="[k, p] in props_" :key="k" class="sf-row" :data-k="k">
      <label :title="p.description || ''">{{ p.title || k }}<i v-if="req.has(k)" class="req">*</i></label>
      <el-select v-if="p.enum" :model-value="val(k, p)" size="small" :disabled="disabled" @update:model-value="(v: any) => set(k, v)">
        <el-option v-for="o in p.enum" :key="String(o)" :value="o" :label="String(o)" />
      </el-select>
      <el-switch v-else-if="p.type === 'boolean'" :model-value="!!val(k, p)" size="small" :disabled="disabled" @update:model-value="(v: any) => set(k, v)" />
      <el-input-number v-else-if="p.type === 'integer' || p.type === 'number'" :model-value="numVal(k, p)" size="small" :controls="false" :disabled="disabled"
        :precision="p.type === 'integer' ? 0 : undefined" :min="p.minimum" :max="p.maximum" :placeholder="p.default !== undefined ? String(p.default) : ''"
        @update:model-value="(v: any) => set(k, v ?? undefined)" />
      <el-input v-else :model-value="val(k, p) ?? ''" size="small" :disabled="disabled" :type="secret(k, p) ? 'password' : 'text'" :show-password="secret(k, p)"
        :placeholder="p.default !== undefined ? String(p.default) : (p.examples?.[0] ?? '')" @update:model-value="(v: any) => set(k, v)" />
      <small v-if="p.description" class="muted sf-help">{{ p.description }}</small>
    </div>
    <p v-if="!props_.length" class="muted small">{{ $t('devio.noConfigFields') }}</p>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue';

const props = defineProps<{ schema: any; modelValue: Record<string, any>; disabled?: boolean; secrets?: string[] }>();
const emit = defineEmits<{ (e: 'update:modelValue', v: Record<string, any>): void }>();
const props_ = computed(() => Object.entries(props.schema?.properties || {}) as [string, any][]);
const req = computed(() => new Set<string>(props.schema?.required || []));
const val = (k: string, p: any) => (props.modelValue?.[k] !== undefined ? props.modelValue[k] : p.type === 'boolean' ? p.default : undefined);
const numVal = (k: string, p: any) => { const v = val(k, p); return v === undefined || v === null || v === '' || isNaN(Number(v)) ? undefined : Number(v); };
const secret = (k: string, p: any) => p.format === 'password' || p.secret === true || (props.secrets || []).includes(k) || /pass|secret|token/i.test(k);
function set(k: string, v: any) {
  const o = { ...(props.modelValue || {}) };
  if (v === undefined || v === '') delete o[k]; else o[k] = v;
  emit('update:modelValue', o);
}
</script>

<style scoped>
.sf { display: grid; gap: 6px; }
.sf-row { display: grid; grid-template-columns: 140px 1fr; align-items: center; column-gap: 10px; }
.sf-row label { font-size: 12px; color: var(--hm-text-2, #666); text-align: right; }
.sf-row .req { color: var(--el-color-danger); font-style: normal; margin-left: 2px; }
.sf-help { grid-column: 2; font-size: 11px; line-height: 1.3; }
.sf-row :deep(.el-input-number) { width: 100%; }
</style>
