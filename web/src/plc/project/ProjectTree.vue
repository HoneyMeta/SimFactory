<template>
  <!-- Project tree: device, PLC tags, program blocks (OB / FB / FC and DBs), PLC data types, watch and force tables, diagnostics. -->
  <div class="pt" data-k="project-tree">
    <div class="pt-h"><b>{{ P.s.cell?.name || P.s.bid }}</b><span class="muted small">{{ cpuLabel }}</span></div>
    <div class="pt-body">
      <div class="node" :class="{ on: active === 'dev' }" data-node="dev" @click="emit('open', 'dev')">⚙ {{ $t('plcProject.deviceConfiguration') }}</div>
      <div class="node" :class="{ on: active === 'tags' }" data-node="tags" @click="emit('open', 'tags')">▦ {{ $t('plcProject.plcTags') }} <span class="muted small">{{ P.s.project?.tags.length || 0 }}</span></div>

      <div class="fold">
        <span>▾ {{ $t('plcProject.programBlocks') }}</span>
        <el-dropdown v-if="!ro" trigger="click" @command="addCmd">
          <button class="add" data-act="add-block" :title="$t('plcProject.addNewBlock')">+</button>
          <template #dropdown><el-dropdown-menu>
            <el-dropdown-item command="FB">{{ $t('plcProject.newFb') }}</el-dropdown-item>
            <el-dropdown-item command="FC">{{ $t('plcProject.newFc') }}</el-dropdown-item>
            <el-dropdown-item command="OB">{{ $t('plcProject.newOb') }}</el-dropdown-item>
            <el-dropdown-item command="DB" divided>{{ $t('plcProject.newGlobalDb') }}</el-dropdown-item>
            <el-dropdown-item command="IDB" :disabled="!fbs.length">{{ $t('plcProject.newInstanceDb') }}</el-dropdown-item>
          </el-dropdown-menu></template>
        </el-dropdown>
      </div>
      <div v-for="b in blocks" :key="'b' + b.name" class="node sub" :class="{ on: active === 'blk:' + b.name, err: errBlocks.has(b.name) }" :data-node="'blk:' + b.name" @click="emit('open', 'blk:' + b.name)">
        <span class="kd" :class="b.kind">{{ b.kind }}</span><span class="nm">{{ b.name }}</span><span class="muted small">[{{ b.kind }}{{ b.number }}] {{ b.lang === 'LD' ? 'LAD' : 'SCL' }}</span>
        <span v-if="!ro" class="acts"><i :title="$t('common.rename')" @click.stop="rename('blk', b.name)">✎</i><i v-if="!isOb1(b)" :title="$t('common.delete')" @click.stop="del('blk', b.name)">×</i></span>
      </div>
      <div v-for="d in dbs" :key="'d' + d.name" class="node sub" :class="{ on: active === 'db:' + d.name }" :data-node="'db:' + d.name" @click="emit('open', 'db:' + d.name)">
        <span class="kd DB">DB</span><span class="nm">{{ d.name }}</span><span class="muted small">[DB{{ d.number }}] {{ d.kind === 'instance' ? d.of : '' }}</span>
        <span v-if="!ro" class="acts"><i :title="$t('common.delete')" @click.stop="del('db', d.name)">×</i></span>
      </div>

      <div class="fold">
        <span>▾ {{ $t('plcProject.plcDataTypes') }}</span>
        <button v-if="!ro" class="add" data-act="add-udt" :title="$t('plcProject.addDataType')" @click="addUdt">+</button>
      </div>
      <div v-for="u in P.s.project?.udts || []" :key="'u' + u.name" class="node sub" :class="{ on: active === 'udt:' + u.name }" :data-node="'udt:' + u.name" @click="emit('open', 'udt:' + u.name)">
        <span class="kd UDT">T</span><span class="nm">{{ u.name }}</span>
        <span v-if="!ro" class="acts"><i :title="$t('common.delete')" @click.stop="del('udt', u.name)">×</i></span>
      </div>

      <div class="fold">
        <span>▾ {{ $t('plcProject.watchAndForceTables') }}</span>
        <button v-if="!ro" class="add" data-act="add-watch" :title="$t('plcProject.addWatchTable')" @click="addWatch">+</button>
      </div>
      <div v-for="(w, i) in P.s.project?.watch || []" :key="'w' + i" class="node sub" :class="{ on: active === 'watch:' + i }" :data-node="'watch:' + i" @click="emit('open', 'watch:' + i)">👁 {{ w.name }}</div>
      <div class="node sub" :class="{ on: active === 'force' }" data-node="force" @click="emit('open', 'force')">⚑ {{ $t('plcProject.forceTable') }}</div>

      <div class="node" :class="{ on: active === 'diag' }" data-node="diag" @click="emit('open', 'diag')">
        ⚠ {{ $t('plcProject.diagnosticBuffer') }} <span v-if="errCount" class="pj-badge">{{ errCount }}</span>
      </div>
    </div>

    <el-dialog v-model="dlg.open" :title="$t('plcProject.addNewBlock')" width="420px" append-to-body data-k="add-block-dialog">
      <el-form label-width="90px" size="small">
        <el-form-item :label="$t('common.type')">
          <el-radio-group v-model="dlg.kind"><el-radio-button value="FB">FB</el-radio-button><el-radio-button value="FC">FC</el-radio-button><el-radio-button value="OB">OB</el-radio-button></el-radio-group>
        </el-form-item>
        <el-form-item :label="$t('common.name')"><el-input v-model="dlg.name" data-k="add-block-name" /></el-form-item>
        <el-form-item :label="$t('plcProject.language')">
          <el-radio-group v-model="dlg.lang"><el-radio-button value="LD">LAD</el-radio-button><el-radio-button value="ST">SCL</el-radio-button></el-radio-group>
        </el-form-item>
        <el-form-item v-if="dlg.kind === 'OB'" :label="$t('plcProject.obEvent')">
          <el-select v-model="dlg.ob">
            <el-option :value="100" :label="$t('plcProject.obStartup')" :disabled="hasOb(100)" />
            <el-option v-for="n in [30, 31, 32]" :key="n" :value="n" :label="$t('plcProject.obCyclic0', [n])" :disabled="hasOb(n)" />
          </el-select>
        </el-form-item>
        <el-form-item v-if="dlg.kind === 'OB' && dlg.ob !== 100" :label="$t('plcProject.cycleMs')"><el-input-number v-model="dlg.cycle" :min="1" :max="60000" /></el-form-item>
        <el-form-item v-if="dlg.kind === 'FC'" :label="$t('plcProject.returnType')"><el-input v-model="dlg.ret" placeholder="Void" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dlg.open = false">{{ $t('common.cancel') }}</el-button>
        <el-button type="primary" data-act="add-block-ok" @click="doAdd">{{ $t('common.ok') }}</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { $t } from '../../i18n';
import { ElMessage, ElMessageBox } from 'element-plus';
import { computed, onMounted, reactive, ref } from 'vue';
import { plcApi } from '../plcApi';
import type { Proj } from '../project';

/** CPU names from the hardware catalogue (loaded once). */
const cpuNames = ref<Record<string, string>>({});
let catLoad: Promise<void> | null = null;

const props = defineProps<{ proj: Proj; active: string; ro?: boolean }>();
const emit = defineEmits<{ (e: 'open', key: string): void }>();
const P = props.proj;
const ORDER: Record<string, number> = { OB: 0, FB: 1, FC: 2 };
const blocks = computed(() => [...(P.s.project?.blocks || [])].sort((a: any, b: any) => (ORDER[a.kind] - ORDER[b.kind]) || (a.number - b.number)));
const dbs = computed(() => [...(P.s.project?.dbs || [])].sort((a: any, b: any) => a.number - b.number));
const fbs = computed(() => blocks.value.filter((b: any) => b.kind === 'FB'));
const isOb1 = (b: any) => b.kind === 'OB' && Number(b.number) === 1;
const hasOb = (n: number) => blocks.value.some((b: any) => b.kind === 'OB' && Number(b.number) === n);
const errBlocks = computed(() => new Set(P.s.errors.map((e: any) => e.block || P.ob1Name())));
const errCount = computed(() => P.s.diag.filter((e: any) => e.kind === 'error').length);
const cpuLabel = computed(() => {
  const d = P.s.project?.device;
  if (!d) return $t('plcProject.noDevice');
  const id = String(d.cpu || '').toLowerCase();
  return cpuNames.value[id] || cpuNames.value[id.split('-')[0]] || id.toUpperCase();
});
onMounted(() => {
  catLoad ||= plcApi.hw().then((c: any) => { cpuNames.value = Object.fromEntries((c.cpus || []).map((x: any) => [x.id, x.name])); }).catch(() => { catLoad = null; });
});
const dlg = reactive({ open: false, kind: 'FB' as 'FB' | 'FC' | 'OB', name: '', lang: 'LD' as 'LD' | 'ST', ob: 100, cycle: 100, ret: '' });

async function addCmd(c: string) {
  if (c === 'DB') { const n = P.addDb('global', 'Data'); emit('open', 'db:' + n); return; }
  if (c === 'IDB') {
    try {
      const r: any = await ElMessageBox.prompt($t('plcProject.instanceOfWhichFb', [fbs.value.map((b: any) => b.name).join(', ')]), $t('plcProject.newInstanceDb'), { inputValue: fbs.value[0]?.name || '' });
      const fb = String(r.value || '').trim();
      if (!fbs.value.some((b: any) => b.name === fb)) { ElMessage.warning($t('plcProject.noSuchFb', [fb])); return; }
      emit('open', 'db:' + P.addDb('instance', fb + '_DB', fb));
    } catch { /* cancel */ }
    return;
  }
  Object.assign(dlg, { open: true, kind: c, name: c === 'OB' ? '' : c === 'FB' ? 'Block_FB' : 'Block_FC', lang: 'LD', ob: hasOb(100) ? 30 : 100, cycle: 100, ret: '' });
  if (c === 'OB') dlg.name = dlg.ob === 100 ? 'Startup' : 'Cyclic_' + dlg.ob;
}
function doAdd() {
  const extra: any = {};
  if (dlg.kind === 'OB' && dlg.ob !== 100) extra.cycle_ms = dlg.cycle;
  if (dlg.kind === 'FC' && dlg.ret && dlg.ret !== 'Void') extra.ret = dlg.ret;
  if (dlg.kind === 'OB' && hasOb(dlg.ob)) { ElMessage.warning($t('plcProject.obExists0', [dlg.ob])); return; }
  const n = P.addBlock(dlg.kind, dlg.lang, dlg.name.trim(), dlg.kind === 'OB' ? dlg.ob : undefined, extra);
  dlg.open = false;
  emit('open', 'blk:' + n);
}
function addUdt() { emit('open', 'udt:' + P.addUdt('UDT_1')); }
function addWatch() {
  const n = (P.s.project?.watch.length || 0);
  P.change((p) => p.watch.push({ name: $t('plcProject.watchTable0', [n + 1]), rows: [] }));
  emit('open', 'watch:' + n);
}
async function rename(kind: string, name: string) {
  try {
    const r: any = await ElMessageBox.prompt($t('plcProject.newName'), $t('common.rename'), { inputValue: name, inputPattern: /^[A-Za-z_][A-Za-z0-9_]{0,63}$/, inputErrorMessage: $t('plcProject.nameRule') });
    const nm = String(r.value).trim();
    if (nm !== name && kind === 'blk' && !P.renameBlock(name, nm)) ElMessage.warning($t('plcProject.nameTaken0', [nm]));
  } catch { /* cancel */ }
}
async function del(kind: string, name: string) {
  try { await ElMessageBox.confirm($t('plcProject.deleteConfirm0', [name]), $t('common.delete'), { type: 'warning' }); } catch { return; }
  if (kind === 'blk') P.deleteBlock(name);
  else if (kind === 'db') P.deleteDb(name);
  else if (kind === 'udt') P.deleteUdt(name);
}
</script>

<style scoped>
.pt { display: flex; flex-direction: column; height: 100%; min-height: 0; background: var(--ld-card); border-right: 1px solid var(--ld-ln); }
.pt-h { display: flex; flex-direction: column; padding: 7px 10px; border-bottom: 1px solid var(--ld-ln); gap: 1px; }
.pt-body { flex: 1; overflow: auto; padding: 4px 0 10px; }
.node { display: flex; align-items: center; gap: 5px; padding: 3px 10px; cursor: pointer; font-size: 12.5px; white-space: nowrap; user-select: none; }
.node.sub { padding-left: 20px; }
.node:hover { background: var(--ld-hov); }
.node.on { background: var(--ld-selbg); color: var(--ld-sel); font-weight: 600; }
.node.err .nm { color: var(--ld-bad); }
.nm { overflow: hidden; text-overflow: ellipsis; }
.kd { font-size: 9.5px; font-weight: 700; width: 24px; text-align: center; border-radius: 3px; padding: 0 2px; color: #fff; background: #6b7a90; flex: none; }
.kd.OB { background: #7c4dbd; } .kd.FB { background: #1463d6; } .kd.FC { background: #0f8a6a; } .kd.DB { background: #b06c12; } .kd.UDT { background: #8a8f99; }
.acts { margin-left: auto; display: none; gap: 6px; } .node:hover .acts { display: inline-flex; }
.acts i { font-style: normal; color: var(--ld-mu); padding: 0 2px; } .acts i:hover { color: var(--ld-sel); }
.fold { display: flex; align-items: center; justify-content: space-between; padding: 6px 10px 2px; font-size: 12px; font-weight: 600; color: var(--ld-mu); }
.add { border: 1px solid var(--ld-ln); background: var(--ld-card); color: var(--ld-sel); border-radius: 4px; width: 20px; height: 18px; line-height: 14px; cursor: pointer; padding: 0; }
.pj-badge { min-width: 16px; height: 16px; line-height: 16px; border-radius: 8px; padding: 0 4px; background: var(--ld-bad); color: #fff; font-size: 10px; text-align: center; }
.small { font-size: 11px; }
</style>
