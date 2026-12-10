<template>
  <!-- Renders the add-on components of one slot (addons/index.ts); nothing in the open-source build. -->
  <component :is="it.component" v-for="it in items" :key="it.key" v-bind="$attrs" />
</template>

<script setup lang="ts">
import { slotItems } from './index';

defineOptions({ inheritAttrs: false });
const props = defineProps<{ name: string }>();
const items = slotItems(props.name);
</script>
