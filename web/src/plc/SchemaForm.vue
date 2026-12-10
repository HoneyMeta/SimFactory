<template>
  <!-- Small form for a device-access driver's JSON schema (string / number / integer / boolean / enum). Empty = driver or template default. -->
  <div class="sfm">
    <template v-for="[k, p] in fields" :key="k">
      <label :title="p.description || ''">{{ p.title || k }}<i v-if="req.has(k)" class="rq">*</i></label>
      <el-select v-if="Array.isArray(p.enum)" :model-value="value[k]" size="small" clearable :placeholder="ph(p)" @update:model-value="(v: any) => emit('set', k, v)">
        <el-option v-for="o in p.enum" :key="String(o)" :value="o" :label="String(o)" />
      </el-select>
      <el-switch v-else-if="p.type === 'boolean'" :model-value="value[k] ?? p.default ?? false" size="small" @update:model-value="(v: any) => emit('set', k, v)" />
      <el-input-number v-else-if="p.type === 'integer' || p.type === 'number'" :model-value="value[k] ?? undefined" size="small" controls-position="right"
        :min="p.minimum ?? -Infinity" :max="p.maximum ?? Infinity" :precision="p.type === 'integer' ? 0 : undefined" :placeholder="ph(p)"
        @update:model-value="(v: any) => emit('set', k, v)" />
      <el-input v-else :model-value="value[k] ?? ''" size="small" :type="p['x-secret'] ? 'password' : 'text'" :show-password="!!p['x-secret']" :placeholder="ph(p)"
        @update:model-value="(v: any) => emit('set', k, v)" />
    </template>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue';

const props = defineProps<{ schema: any; value: Record<string, any> }>();
const emit = defineEmits<{ (e: 'set', key: string, v: any): void }>();
/** Properties in x-order, then declaration order. */
const fields = computed(() => Object.entries<any>(props.schema?.properties || {})
  .map(([k, p], i) => [k, p, p?.['x-order'] ?? 100 + i] as [string, any, number])
  .sort((a, b) => a[2] - b[2]).map(([k, p]) => [k, p] as [string, any]));
const req = computed(() => new Set<string>(props.schema?.required || []));
const ph = (p: any) => (p?.default !== undefined && p.default !== null ? String(p.default) : '');
</script>

<style scoped>
.sfm { display: grid; grid-template-columns: minmax(92px, 42%) 1fr; gap: 6px 8px; align-items: center; }
.sfm label { color: var(--ld-mu); font-size: 12px; line-height: 1.3; }
.sfm :deep(.el-input-number) { width: 100%; }
.rq { font-style: normal; color: var(--ld-bad); margin-left: 2px; }
</style>
