<template>
  <!-- New / edit connection (F1 + F2): template or driver, generated config form, test connect, point table (Excel in/out, OPC UA browse). -->
  <el-dialog :model-value="modelValue" :title="isNew ? $t('devio.newConnection') : $t('devio.editConnection0', [f.id])" width="min(1080px, 96vw)" top="4vh"
    :close-on-click-modal="false" class="conn-dlg" @update:model-value="(v: boolean) => emit('update:modelValue', v)">
    <div class="cd">
      <div class="cd-l">
        <el-form label-width="96px" size="small">
          <el-form-item :label="$t('devio.connId')"><el-input v-model="f.id" :disabled="!isNew" maxlength="64" :placeholder="$t('devio.connIdHint')" data-k="conn-id" /></el-form-item>
          <el-form-item :label="$t('common.name')"><el-input v-model="f.label" maxlength="60" /></el-form-item>
          <el-form-item :label="$t('devio.deviceTemplate')">
            <el-select v-model="f.template" filterable clearable :placeholder="$t('devio.noTemplateDriverOnly')" style="width:100%" data-k="conn-template" @change="onTemplate">
              <el-option v-for="t in tpls" :key="t.id" :value="t.id" :label="`${t.id} · ${t.label}`" :disabled="!!t.error" />
            </el-select>
          </el-form-item>
          <el-form-item v-if="tpl" :label="$t('devio.channel')">
            <el-select v-model="f.channel" style="width:100%" @change="onChannel">
              <el-option v-for="c in tpl.channels" :key="c.id" :value="c.id" :label="$t('devio.channel0Driver1Points2', [c.id, c.driver, c.tags])" />
            </el-select>
          </el-form-item>
          <el-form-item :label="$t('devio.driver')">
            <el-select v-model="f.driver" filterable style="width:100%" :disabled="!!tpl" data-k="conn-driver">
              <el-option v-for="d in drvs" :key="d.type" :value="d.type" :label="`${d.type} · ${d.label}`" :disabled="d.available === false">
                <span>{{ d.type }} · {{ d.label }}</span><span v-if="d.source !== 'builtin'" class="muted small"> · {{ d.source }}</span>
                <span v-if="d.available === false" class="bad small"> · {{ $t('devio.unavailable') }}</span>
              </el-option>
            </el-select>
            <small v-if="drv?.note" class="muted">{{ drv.note }}</small>
          </el-form-item>
          <el-form-item :label="$t('devio.access')">
            <el-radio-group v-model="f.access"><el-radio value="ro">{{ $t('devio.readOnly') }}</el-radio><el-radio value="rw">{{ $t('devio.readWrite') }}</el-radio></el-radio-group>
            <small class="muted">{{ f.access === 'rw' ? $t('devio.rwNeedsPermit') : $t('devio.roNeverWrites') }}</small>
          </el-form-item>
          <el-form-item :label="$t('devio.enabled')"><el-switch v-model="f.enabled" /></el-form-item>
        </el-form>
        <div class="sub-t">{{ $t('devio.driverConfig') }}</div>
        <SchemaForm v-if="drv" v-model="f.config" :schema="drv.schema" />
        <p v-else class="muted small">{{ $t('devio.pickDriverFirst') }}</p>
        <div class="cd-test">
          <el-button size="small" type="primary" plain :loading="testing" :disabled="!f.driver" data-k="conn-test" @click="test">{{ $t('devio.testConnect') }}</el-button>
          <span v-if="tres" :class="tres.ok ? 'ok' : 'bad'" class="small" data-k="conn-test-result">{{ tres.ok ? $t('devio.testOk0', [tres.ms]) : tres.error }}</span>
        </div>
        <p v-for="n in tres?.notes || []" :key="n" class="warn small" data-k="conn-test-note">{{ n }}</p>
        <p class="muted small">{{ $t('devio.testReadsOnly') }}</p>
      </div>
      <div class="cd-r">
        <div class="pt-bar">
          <b>{{ $t('devio.pointTable') }}</b><small class="muted">{{ $t('devio.n0Points', [rows.length]) }}</small>
          <span class="grow" />
          <template v-if="custom">
            <el-button size="small" @click="addRow"><el-icon><Plus /></el-icon>{{ $t('devio.addPoint') }}</el-button>
            <el-button v-if="canBrowse" size="small" @click="openBrowse()">{{ $t('devio.browseDevice') }}</el-button>
            <el-button size="small" @click="pickXlsx">{{ $t('devio.importExcel') }}</el-button>
          </template>
          <el-button v-else size="small" :disabled="!rows.length" @click="makeCustom">{{ $t('devio.customize') }}</el-button>
          <el-button size="small" @click="exportXlsx">{{ $t('devio.exportExcel') }}</el-button>
          <input ref="fileIn" type="file" accept=".xlsx" style="display:none" @change="onXlsx" />
        </div>
        <p v-if="!custom" class="muted small">{{ f.template ? $t('devio.pointsFromTemplate') : $t('devio.noPointsYet') }}</p>
        <p v-if="drv?.address_help" class="addr-help small">{{ $t('devio.addressFormat') }} {{ drv.address_help }}</p>
        <el-alert v-if="impErrors.length" type="warning" :closable="true" @close="impErrors = []"
          :title="$t('devio.importErrors0', [impErrors.length])"><div v-for="e in impErrors.slice(0, 8)" :key="e[0]" class="small">{{ $t('devio.row0', [e[0]]) }} {{ e[1] }}</div></el-alert>
        <el-table :data="rows" size="small" height="420" class="pt" :row-class-name="rowCls">
          <el-table-column :label="$t('devio.pointName')" min-width="110"><template #default="{ row }">
            <el-input v-if="custom" v-model="row.name" size="small" /><span v-else class="mono">{{ row.name }}</span></template></el-table-column>
          <el-table-column :label="$t('devio.address')" min-width="120"><template #default="{ row }">
            <el-input v-if="custom" v-model="row.address" size="small" class="mono" /><span v-else class="mono">{{ row.address }}</span></template></el-table-column>
          <el-table-column :label="$t('devio.dtype')" width="80"><template #default="{ row }">
            <el-select v-if="custom" v-model="row.dtype" size="small"><el-option v-for="t in DTYPES" :key="t" :value="t" /></el-select><span v-else>{{ row.dtype }}</span></template></el-table-column>
          <el-table-column :label="$t('devio.rw')" width="58"><template #default="{ row }">
            <el-select v-if="custom" v-model="row.access" size="small"><el-option value="r" /><el-option value="w" /><el-option value="rw" /></el-select><span v-else>{{ row.access }}</span></template></el-table-column>
          <el-table-column :label="$t('devio.pointLabel')" min-width="100"><template #default="{ row }">
            <el-input v-if="custom" v-model="row.label" size="small" /><span v-else>{{ row.label }}</span></template></el-table-column>
          <el-table-column :label="$t('devio.unit')" width="52"><template #default="{ row }">
            <el-input v-if="custom" v-model="row.unit" size="small" /><span v-else>{{ row.unit }}</span></template></el-table-column>
          <el-table-column :label="$t('devio.value')" width="84"><template #default="{ row }">
            <span v-if="vals[row.name]" class="mono" :class="'q-' + vals[row.name].q" :title="qualityText(vals[row.name].q)">{{ fmtVal(vals[row.name].v) }}</span></template></el-table-column>
          <el-table-column width="36"><template #default="{ $index, row }">
            <el-tooltip v-if="errs[row.name]" :content="errs[row.name]"><el-icon class="bad"><WarningFilled /></el-icon></el-tooltip>
            <el-button v-else-if="custom" link type="danger" @click="rows.splice($index, 1)"><el-icon><Delete /></el-icon></el-button></template></el-table-column>
        </el-table>
      </div>
    </div>
    <template #footer>
      <span v-if="saveErr" class="bad small" style="margin-right:12px">{{ saveErr }}</span>
      <el-button @click="emit('update:modelValue', false)">{{ $t('common.cancel') }}</el-button>
      <el-button type="primary" :loading="saving" :disabled="!f.id || !f.driver" data-k="conn-save" @click="save">{{ $t('common.save') }}</el-button>
    </template>

    <el-dialog v-model="br.open" :title="$t('devio.browseDevice')" width="620px" append-to-body>
      <div class="br-path"><el-button size="small" :disabled="!br.stack.length" @click="browseUp">..</el-button><span class="mono small">{{ br.path || '/' }}</span></div>
      <el-table :data="br.items" size="small" height="360" @row-dblclick="(r: any) => r.kind === 'folder' && openBrowse(r.node_id)">
        <el-table-column width="40"><template #default="{ row }"><el-checkbox v-if="row.kind === 'variable'" v-model="row._pick" /></template></el-table-column>
        <el-table-column :label="$t('common.name')" min-width="160"><template #default="{ row }">
          <a v-if="row.kind === 'folder'" @click="openBrowse(row.node_id)">{{ row.name }}</a><span v-else>{{ row.name }}</span></template></el-table-column>
        <el-table-column label="NodeId" min-width="200"><template #default="{ row }"><span class="mono small">{{ row.node_id }}</span></template></el-table-column>
        <el-table-column :label="$t('devio.dtype')" width="90" prop="type" />
      </el-table>
      <template #footer><el-button @click="br.open = false">{{ $t('common.cancel') }}</el-button>
        <el-button type="primary" @click="addPicked">{{ $t('devio.addPicked') }}</el-button></template>
    </el-dialog>
  </el-dialog>
</template>

<script setup lang="ts">
import { $t } from '../i18n';
import { ElMessage } from 'element-plus';
import { computed, reactive, ref, watch } from 'vue';
import { download, get, post, put, session } from '../api';
import { drivers, DTYPES, fileBase64, fmtVal, qualityText, sitePath, templates } from './devio';
import SchemaForm from './SchemaForm.vue';

const props = defineProps<{ modelValue: boolean; conn?: any }>();
const emit = defineEmits<{ (e: 'update:modelValue', v: boolean): void; (e: 'saved', id: string): void }>();
const tpls = ref<any[]>([]), drvs = ref<any[]>([]);
const f = reactive<any>({ id: '', label: '', template: '', channel: 'main', driver: '', access: 'ro', enabled: true, config: {} });
const rows = ref<any[]>([]), custom = ref(false), vals = ref<Record<string, any>>({}), errs = ref<Record<string, string>>({});
const testing = ref(false), tres = ref<any>(null), saving = ref(false), saveErr = ref(''), impErrors = ref<any[]>([]), fileIn = ref<HTMLInputElement | null>(null);
const isNew = computed(() => !props.conn?.id);
const tpl = computed(() => tpls.value.find((t) => t.id === f.template) || null);
const drv = computed(() => drvs.value.find((d) => d.type === f.driver) || null);
const canBrowse = computed(() => !isNew.value && (drv.value?.caps || []).includes('browse'));
const VT: Record<string, string> = { Boolean: 'BOOL', Int16: 'INT', Int32: 'DINT', UInt16: 'UINT', UInt32: 'UDINT', Float: 'REAL', Double: 'LREAL', String: 'STRING', Byte: 'USINT', SByte: 'SINT' };

function pointRow(t: any) { return { ...t, name: t.name || '', address: t.address || '', dtype: t.dtype || 'BOOL', access: t.access || 'r', label: t.label || '', unit: t.unit || '' }; }
function onTemplate() {
  const t = tpl.value;
  if (!t) { custom.value = true; return; }
  if (!t.channels.some((c: any) => c.id === f.channel)) f.channel = t.channels[0]?.id || 'main';
  onChannel();
}
function onChannel() {
  const c = tpl.value?.channels.find((x: any) => x.id === f.channel);
  if (c) f.driver = c.driver;
  if (!props.conn?.custom_tags) { custom.value = false; rows.value = (c?.points || []).map(pointRow); }     // preview of the template's points
}
function addRow() { rows.value.push(pointRow({ name: `P${rows.value.length + 1}` })); }
function makeCustom() { custom.value = true; }
const rowCls = ({ row }: any) => (errs.value[row.name] ? 'row-bad' : '');

function cfg() {
  const c: any = { label: f.label || undefined, access: f.access, enabled: f.enabled, config: f.config };
  if (f.template) { c.template = f.template; c.channel = f.channel; } else c.driver = f.driver;
  if (custom.value) c.tags = rows.value.filter((r) => r.name).map((r) => {
    const o: any = { ...r };
    for (const k of Object.keys(o)) if (o[k] === '' || k.startsWith('_')) delete o[k];
    delete o.channel;
    return o;
  });
  return c;
}
async function test() {
  testing.value = true; tres.value = null;
  try {
    tres.value = await post('/api/devio/test', { ...cfg(), id: f.id || 'test' });
    if (tres.value?.values) vals.value = tres.value.values;
    errs.value = tres.value?.errors || {};
  } catch (e: any) { tres.value = { ok: false, error: e.message }; } finally { testing.value = false; }
}
async function save() {
  saving.value = true; saveErr.value = '';
  try {
    const c = await put(sitePath(f.id), cfg());
    errs.value = c.tag_errors || {};
    ElMessage.success($t('devio.saved'));
    emit('saved', f.id); emit('update:modelValue', false);
  } catch (e: any) { saveErr.value = e.message; } finally { saving.value = false; }
}
function pickXlsx() { fileIn.value?.click(); }
async function onXlsx(e: Event) {
  const file = (e.target as HTMLInputElement).files?.[0];
  (e.target as HTMLInputElement).value = '';
  if (!file) return;
  const r = await post('/api/devio/points/import', { xlsx: await fileBase64(file) });
  rows.value = (r.tags || []).map(pointRow); impErrors.value = r.errors || []; custom.value = true;
  ElMessage.success($t('devio.imported0', [rows.value.length]));
}
async function exportXlsx() {
  if (!isNew.value && !custom.value) { download(`${sitePath(f.id)}/points.xlsx`); return; }
  const r = await fetch('/api/devio/points/template.xlsx', { method: 'POST', headers: { 'Content-Type': 'application/json', Authorization: 'Bearer ' + session.token },
    body: JSON.stringify({ tags: cfg().tags || [] }) });
  if (!r.ok) { ElMessage.error($t('devio.exportFailed')); return; }
  const a = document.createElement('a');
  a.href = URL.createObjectURL(await r.blob()); a.download = `${f.id || 'points'}-points.xlsx`; a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 2000);
}
// OPC UA browse (saved connection, driver with the browse capability)
const br = reactive<any>({ open: false, path: '', stack: [] as string[], items: [] as any[] });
async function openBrowse(path = '') {
  if (path && br.open) br.stack.push(br.path);
  if (!path) br.stack = [];
  br.open = true; br.path = path;
  const r = await post(`${sitePath(f.id)}/browse`, { path });
  br.items = (r.items || []).map((x: any) => ({ ...x, _pick: false }));
}
function browseUp() { const p = br.stack.pop() || ''; br.path = p; post(`${sitePath(f.id)}/browse`, { path: p }).then((r: any) => { br.items = (r.items || []).map((x: any) => ({ ...x, _pick: false })); }); }
function addPicked() {
  const have = new Set(rows.value.map((r) => r.address));
  for (const x of br.items.filter((i: any) => i._pick && !have.has(i.node_id))) {
    let n = String(x.name).replace(/[^A-Za-z0-9_]/g, '_') || 'P';
    while (rows.value.some((r) => r.name === n)) n += '_';
    rows.value.push(pointRow({ name: n, address: x.node_id, dtype: VT[x.type] || 'REAL', access: 'r' }));
  }
  custom.value = true; br.open = false;
}

async function init() {
  [tpls.value, drvs.value] = await Promise.all([templates(true), drivers(true)]);
  drvs.value = drvs.value.filter((d) => !d.hidden);
  const c = props.conn || {};
  Object.assign(f, { id: c.id || '', label: c.label && c.label !== c.id ? c.label : '', template: c.template || '', channel: c.channel || 'main', driver: c.driver || '',
    access: c.access || 'ro', enabled: c.enabled !== false, config: { ...(c.config || {}) } });
  custom.value = !!c.custom_tags || (!c.template && !!c.id) || !c.id && !c.template;
  rows.value = (c.tags || []).map(pointRow);
  errs.value = c.tag_errors || {}; vals.value = c.values || {}; tres.value = null; saveErr.value = ''; impErrors.value = [];
  if (c.id && !c.values) get(sitePath(c.id), true).then((d) => { vals.value = d.values || {}; }).catch(() => {});
}
watch(() => props.modelValue, (v) => { if (v) init(); }, { immediate: true });
</script>

<style scoped>
.cd { display: grid; grid-template-columns: 380px minmax(0, 1fr); gap: 16px; }
.cd > * { min-width: 0; }
.cd-l { border-right: 1px solid var(--hm-border); padding-right: 14px; max-height: 72vh; overflow: auto; }
.cd-test { display: flex; gap: 8px; align-items: center; margin-top: 10px; }
.pt-bar { display: flex; gap: 6px; align-items: center; margin-bottom: 6px; flex-wrap: wrap; }
.pt-bar .grow { flex: 1; }
.addr-help { background: var(--hm-surface-2); border: 1px solid var(--hm-border); border-radius: 4px; padding: 4px 8px; margin: 4px 0; white-space: pre-wrap; }
.sub-t { font-weight: 600; font-size: 13px; margin: 8px 0 6px; }
.ok { color: var(--el-color-success); } .bad { color: var(--el-color-danger); }
.q-bad, .q-stale { color: var(--el-color-danger); } .q-uncertain { color: var(--el-color-warning); }
.pt :deep(.row-bad) td { background: var(--el-color-danger-light-9); }
.br-path { display: flex; gap: 8px; align-items: center; margin-bottom: 6px; }
</style>
