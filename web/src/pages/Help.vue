<template>
  <div class="page help" data-help="start">
    <div class="page-head"><h2>{{ $t('common.helpCenter') }}</h2><span class="grow" /><el-input v-model="q" :placeholder="$t('help.searchHelp')" clearable style="width:260px"><template #prefix><el-icon><Search /></el-icon></template></el-input></div>
    <div class="grid" style="grid-template-columns: 236px minmax(0, 1fr)">
      <div class="card toc"><div v-for="s in shown" :key="s.id" class="click" :class="{ on: cur === s.id }" @click="go(s.id)">{{ s.title }}</div></div>
      <div class="card body">
        <EmptyState v-if="!shown.length" kind="search" :title="$t('helpDrawer.noMatchingHelpFound')" :desc="$t('helpDrawer.tryDifferentWordsOrPress')" />
        <section v-for="s in shown" :key="s.id" :id="'h-' + s.id"><h3>{{ s.title }}</h3><HelpText :text="s.text" /></section>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue';
import { useRoute } from 'vue-router';
import { session } from '../api';
import { sectionsFor } from '../help/sections';
import EmptyState from '../components/EmptyState.vue';
import HelpText from '../help/HelpText.vue';

// Content lives in help/sections.ts (also used by the F1 context help drawer); ?s=<section> jumps to that section
const route = useRoute();
const q = ref(''), cur = ref(String(route.query.s || '') || (session.user?.role === 'student' ? 'stu' : 'start'));
const ALL = computed(() => sectionsFor());
const shown = computed(() => (q.value ? ALL.value.filter((s) => (s.title + s.text).toLowerCase().includes(q.value.trim().toLowerCase())) : ALL.value));
function go(id: string) { cur.value = id; document.getElementById('h-' + id)?.scrollIntoView({ behavior: 'smooth' }); }
onMounted(() => { if (route.query.s) setTimeout(() => go(String(route.query.s)), 60); });
</script>

<style scoped>
.toc { position: sticky; top: 0; align-self: start; max-height: calc(100vh - 170px); overflow: auto; padding: 8px; background: transparent; border: 0; box-shadow: none; }
.toc div { padding: 7px 12px; border-radius: 8px; font-size: var(--hm-fs-sm); line-height: 1.45; color: var(--hm-text-2); transition: background var(--hm-dur-1); } .toc div:hover { background: var(--hm-surface-3); color: var(--hm-text); } .toc div.on { background: var(--hm-primary-soft); color: var(--hm-primary-press); font-weight: 600; }
.body { padding: 26px clamp(20px, 4vw, 56px); } .body section { max-width: 860px; padding-bottom: 26px; margin-bottom: 26px; border-bottom: 1px solid var(--hm-hairline); scroll-margin-top: 16px; } .body section:last-of-type { border-bottom: 0; }
.body h3 { font-size: var(--hm-fs-xl); font-weight: 700; margin-bottom: 12px; } .body .md { font-size: 14px; }
@media (max-width: 800px) { .grid { grid-template-columns: 1fr !important; } }
</style>
