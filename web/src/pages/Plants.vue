<template>
  <div class="page" data-help="start">
    <div class="page-head"><h2>{{ $t('common.allFactories') }}</h2><span class="sub">{{ subTitle }}</span><span class="grow" />
      <el-button v-if="canEdit()" type="primary" @click="openNew"><el-icon><Plus /></el-icon>{{ $t('plants.newFactory') }}</el-button></div>
    <div v-if="loaded && !plants.length" class="card"><EmptyState kind="plants" :title="$t('plants.noFactoriesYet')" :desc="canEdit() ? $t('plants.createOneFromATemplate') : $t('plants.factoriesCreatedByAnAdmin')">
      <el-button v-if="canEdit()" type="primary" @click="openNew"><el-icon><Plus /></el-icon>{{ $t('plants.newFactory') }}</el-button></EmptyState></div>
    <div v-if="plants.length" class="grid pl-grid">
      <div v-for="p in plants" :key="p.id" class="card plant">
        <div class="pl-pic" @click="open(p)">
          <img v-if="p.id in sketches || thumbOf(p.id)" :src="thumbOf(p.id) || sketchUrl(sketches[p.id])" :class="{ shot: !!thumbOf(p.id) }" alt="" />
          <span class="pl-st" :class="p.paused || p.off ? 'idle' : 'run'"><i />{{ p.paused ? $t('common.paused') : p.off ? p.off : p.clock === 'realtime' ? $t('simClock.runningRealtime') : $t('common.runningAt0', [p.speed]) }}</span>
        </div>
        <div class="ph">
          <div class="pl-name"><b class="click" @click="open(p)">{{ p.name }}</b><span v-if="p.local && desk.mode === 'server'" class="here" :title="$t('plants.thisFactoryRunsOnThis')">{{ $t('common.local') }}</span></div>
          <div class="muted small">{{ $t('plants.id0Product12', [p.id, p.product, p.shift ? ' · ' + p.shift : '']) }}</div>
        </div>
        <div class="stats">
          <div><small>{{ $t('common.equipment') }}</small><b>{{ p.running }}<em>/{{ p.stations }}</em></b></div>
          <div><small>{{ $t('common.alarm') }}</small><b :class="p.alarms ? 'bad' : 'ok'">{{ p.alarms }}</b></div>
          <div><small>{{ $t('experiments.hourlyOutput') }}</small><b>{{ p.rate }}<i>{{ $t('plants.pcsH') }}</i></b></div>
          <div><small>{{ $t('plants.totalGoodParts') }}</small><b>{{ p.good }}</b></div>
          <div><small>{{ $t('common.scrapRate') }}</small><b>{{ pct(p.scrap_rate, 2) }}</b></div>
          <div><small>{{ $t('common.simTime') }}</small><b class="t">{{ p.time.slice(5, 16) }}</b></div>
        </div>
        <div v-if="hasTags(p)" class="tags">
          <template v-if="!desk.on || (p.local ? desk.protocols : desk.mode === 'server')"><span class="tag-st">Modbus :{{ p.modbus_port }}</span><span class="tag-st">{{ $t('plants.connectedClients0', [p.clients]) }}</span></template>
          <span v-if="p.scenario" class="tag-st st-running">{{ $t('plants.scenario0', [p.scenario]) }}</span><span v-if="p.recording" class="tag-st st-Stopped">{{ $t('plants.recording') }}</span>
          <span v-if="p.dirty" class="tag-st st-Idle">{{ $t('plants.unsavedChanges') }}</span>
          <span v-if="offsetShown(p.offset_s)" class="tag-st st-Stopped" :class="{ click: canEdit() }" data-test="back-to-now" :title="$t('simClock.backToNowTip')"
            @click="canEdit() && toNow(p)">{{ offsetText(p.offset_s) }}<template v-if="canEdit()"> · {{ $t('simClock.backToNow') }}</template></span>
        </div>
        <div class="acts">
          <el-button type="primary" @click="open(p)">{{ $t('plants.openWorkbench') }}</el-button>
          <el-button :disabled="!canEdit()" @click="toggle(p)">{{ p.paused ? $t('common.continue') : $t('common.pause') }}</el-button>
          <span class="grow" />
          <el-dropdown v-if="canEdit()" trigger="click" @command="(c: string) => more(p, c)">
            <el-button>{{ $t('workbench.more') }}<el-icon class="el-icon--right"><ArrowDown /></el-icon></el-button>
            <template #dropdown><el-dropdown-menu>
              <el-dropdown-item command="copy">{{ $t('plants.copyAsNewFactory') }}</el-dropdown-item>
              <el-dropdown-item v-if="desk.mode === 'server' && !p.local" command="download">{{ $t('plants.downloadToThisComputerRun') }}</el-dropdown-item>
              <el-dropdown-item command="reset">{{ $t('plants.resetSimulation') }}</el-dropdown-item>
              <el-dropdown-item command="del" divided>{{ $t('common.delete') }}</el-dropdown-item>
            </el-dropdown-menu></template>
          </el-dropdown>
        </div>
      </div>
      <button v-if="canEdit()" type="button" class="pl-add" data-k="plants-add" @click="openNew"><img :src="sketchUrl(null)" alt="" /><b><el-icon><Plus /></el-icon>{{ $t('plants.newFactory') }}</b><small>{{ $t('plants.createOneFromATemplate') }}</small></button>
    </div>
    <div class="grid pl-info">
      <div v-if="!desk.on || desk.mode === 'server' || desk.protocols" class="card"><h3>{{ $t('plants.connectionAddresses') }}</h3>
        <div v-for="a in addrs" :key="a.t" class="ln"><span>{{ a.t }}</span><template v-if="a.v"><code>{{ a.v }}</code><button type="button" class="cp" :title="$t('common.copy')" :aria-label="$t('common.copy')" @click="copyText(a.v)"><el-icon><CopyDocument /></el-icon></button></template><small>{{ a.d }}<a v-if="a.doc" href="/docs" target="_blank">{{ $t('common.apiDocumentation') }}</a></small></div>
        <p v-if="!desk.on" class="small muted pl-note">{{ $t('plants.adminsCanAddAccountsIn') }}</p></div>
      <div class="card"><h3>{{ $t('sections.quickStart') }}</h3>
        <ol class="qs"><li>{{ $t('plants.openTheWorkbenchToView') }}</li><li>{{ $t('plants.runAFailureScenarioIn') }}</li>
          <li>{{ $t('plants.connectUsingClientsSuchAs') }}</li><li>{{ $t('plants.evaluateTheEffectsOfAdding') }}</li></ol>
        <el-button link type="primary" @click="router.push('/help')">{{ $t('plants.viewHelpCenter') }}</el-button></div>
    </div>
    <el-dialog v-model="newOpen" :title="$t('common.newFactory')" width="min(760px, 96vw)" :close-on-click-modal="!busy" :show-close="!busy">
      <div v-if="busy" class="np-busy">
        <el-icon class="is-loading"><Loading /></el-icon>
        <div><b>{{ $t('plants.creatingFactory') }}</b><div class="muted small">{{ $t('plants.loadTemplateCreateEquipmentAnd') }}</div></div>
      </div>
      <template v-else>
        <div v-if="desk.mode === 'server'" class="np-row np-where"><span>{{ $t('plants.runOn') }}</span>
          <el-radio-group v-model="nf.local"><el-radio-button :value="false">{{ $t('common.server') }}</el-radio-button><el-radio-button :value="true">{{ $t('plants.localThisComputer') }}</el-radio-button></el-radio-group>
          <small class="muted">{{ nf.local ? $t('plants.onlyAvailableToYouOn') : $t('plants.runsOnTheServerAnd') }}</small></div>
        <div class="np-row"><span>{{ $t('common.name') }}</span><el-input v-model="nf.name" :placeholder="$t('plants.eGMachiningWorkshop2')" style="flex:1" />
          <span>{{ $t('common.no2') }}</span><el-input v-model="nf.id" :placeholder="$t('plants.automaticEGMachining1')" style="width:190px" /></div>
        <div class="muted small np-tip">{{ $t('plants.theIdAppearsInUrls') }}<b>{{ $t('common.no2') }}</b>{{ $t('plants.equipmentTagMqttVfactory') }}<b>{{ $t('common.no2') }}</b>{{ $t('plants.useOnlyLowercaseLettersDigits') }}</div>
        <div v-for="g in groups" :key="g.name" class="np-g">
          <div class="np-gh">{{ g.name }}</div>
          <div class="np-cards">
            <div v-for="t in g.items" :key="t.key" class="np-card" :class="{ on: nf.src === 't:' + t.key }" @click="nf.src = 't:' + t.key">
              <img :src="sketchUrl(t.key === 'blank' ? null : t.sketch)" alt="" /><b>{{ t.name }}</b><p>{{ t.desc }}</p><small class="muted">{{ t.blocks ? t.blocks + $t('plants.machines') : $t('plants.startFromScratch') }}</small>
            </div>
          </div>
        </div>
        <div v-if="plants.length" class="np-g"><div class="np-gh">{{ $t('plants.copyExistingFactory') }}</div>
          <el-select :model-value="nf.src.startsWith('c:') ? nf.src : ''" :placeholder="$t('plants.selectAFactoryToCopy')" style="width:100%" @change="(v: string) => (nf.src = v)">
            <el-option v-for="p in copyable" :key="p.id" :value="'c:' + p.id" :label="(p.local && desk.mode === 'server' ? $t('layout.local') : '') + p.name" />
          </el-select></div>
      </template>
      <template #footer><el-button :disabled="busy" @click="newOpen = false">{{ $t('common.cancel') }}</el-button><el-button type="primary" :loading="busy" @click="create">{{ $t('plants.createAndOpen') }}</el-button></template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { $t } from '../i18n';
import { ElMessage, ElMessageBox } from 'element-plus';
import { computed, onMounted, onUnmounted, reactive, ref, watch } from 'vue';
import { useRoute, useRouter } from 'vue-router';
import { canEdit, del, desk, get, P, pct, post, session } from '../api';
import EmptyState from '../components/EmptyState.vue';
import { backToNow, offsetShown, offsetText } from '../simClock';
import { thumbOf } from '../start/recent';
import { sketchUrl } from '../start/sketch';

const router = useRouter(), route = useRoute();
const plants = computed(() => session.plants), ports = ref<any>({});
// When the desktop client is online, use the server's connectivity address (the window URL uses local 127.0.0.1)
const srvUrl = computed(() => { try { return new URL(desk.mode === 'server' ? desk.server : location.href); } catch { return new URL(location.href); } });
const host = computed(() => srvUrl.value.hostname), hostPort = computed(() => srvUrl.value.host);
const newOpen = ref(false), busy = ref(false), templates = ref<any>({}), tinfo = ref<any>({}), nf = reactive({ name: '', id: '', src: 't:showcase', local: false });
const subTitle = computed(() => desk.mode === 'server' ? $t('plants.serverFactoriesRunOnThe')
  : desk.on && !desk.protocols ? $t('plants.eachFactoryRunsItsOwn') : $t('plants.eachFactoryRunsItsOwn2'));
// Copy: server factories can be copied to the server or locally (local = download); local factories can only be copied locally
const copyable = computed(() => plants.value.filter((p: any) => !(p.local && desk.mode === 'server' && !nf.local)));
const groups = computed(() => {
  const m = new Map<string, any[]>();
  for (const [key, v] of Object.entries(tinfo.value) as any) { const g = v.group || $t('plants.entireFactory'); if (!m.has(g)) m.set(g, []); m.get(g)!.push({ key, ...v }); }
  return [...m.entries()].map(([name, items]) => ({ name, items }));
});
let t: any;
const loaded = ref(false);
async function load() { const r = await get('/api/overview', true); session.plants = r.plants; ports.value = r.ports; loaded.value = true; }
// Card pictures: the 3D screenshot taken in this browser, else a sketch of the layout (once per visit, and again when the list changes)
const sketches = ref<Record<string, any>>({});
async function loadSketches() { try { const r = await get('/api/plants?sketch=1', true); sketches.value = Object.fromEntries(r.plants.map((p: any) => [p.id, p.sketch])); } catch { /* cards work without pictures */ } }
watch(() => plants.value.map((p: any) => p.id).join(), (v) => { if (v) loadSketches(); }, { immediate: true });
const open = (p: any) => router.push(`/p/${p.id}/workbench`);
const hasTags = (p: any) => !desk.on || (p.local ? desk.protocols : desk.mode === 'server') || p.scenario || p.recording || p.dirty || offsetShown(p.offset_s);
const bare = (s: string) => s.replace(/[:\uff1a]\s*$/, '');
const addrs = computed<{ t: string; v?: string; d?: string; doc?: boolean }[]>(() => {
  const m = $t('plants.modbusTcpOnePortPer').split(/[:\uff1a]\s*/);
  return [{ t: bare($t('plants.opcUa')), v: `opc.tcp://${host.value}:${ports.value?.opcua}/vfactory/`, d: $t('plants.sharedByAllFactoriesOrganized').replace(/^\s*[(\uff08]|[)\uff09]\s*$/g, '') },
    { t: bare($t('plants.mqtt')), v: `${host.value}:${ports.value?.mqtt}`, d: $t('plants.vfactoryFactory') }, { t: m[0], d: m.slice(1).join(' ') }, { t: bare($t('plants.httpApi')), v: `http://${hostPort.value}/api`, doc: true }];
});
async function copyText(v: string) { try { await navigator.clipboard.writeText(v); ElMessage.success($t('common.copied')); } catch { ElMessage.info(v); } }
onMounted(() => { load(); t = setInterval(load, 3000); if (route.query.new && canEdit()) openNew(); });
onUnmounted(() => clearInterval(t));
async function toggle(p: any) { await post(P(p.id) + '/sim', { paused: !p.paused }); load(); }
async function toNow(p: any) { if (await backToNow(p.id)) load(); }
async function openNew() { const r = await get('/api/plants'); templates.value = r.templates; tinfo.value = r.template_info || Object.fromEntries(Object.entries(r.templates).map(([k, v]) => [k, { name: v }])); newOpen.value = true; }
async function create() {
  busy.value = true;
  try {
    const b: any = { name: nf.name || $t('plants.newFactory2') };
    if (nf.id.trim()) b.id = nf.id.trim();
    if (nf.src.startsWith('t:')) b.template = nf.src.slice(2); else b.copy_from = nf.src.slice(2);
    if (desk.mode === 'server' && nf.local) b.local = true;
    const src = plants.value.find((p: any) => p.id === b.copy_from);
    const r = b.local && src && !src.local ? await post('/api/desktop/plants/download', { pid: src.id, name: b.name }) : await post('/api/plants', b);
    newOpen.value = false; nf.id = ''; await load(); router.push(`/p/${r.id}/workbench`);
  } finally { busy.value = false; }
}
async function more(p: any, c: string) {
  if (c === 'copy') { nf.name = p.name + $t('plants.copy'); nf.src = 'c:' + p.id; nf.local = !!p.local && desk.mode === 'server'; await openNew(); }
  if (c === 'download') {
    await ElMessageBox.confirm($t('plants.copyTheModelAndPlc', [p.name]), $t('sections.downloadedToThisComputer'));
    const r = await post('/api/desktop/plants/download', { pid: p.id, name: p.name + $t('plants.local') });
    ElMessage.success($t('plants.downloadedToThisComputer0', [r.name]) + (r.plc_programs ? $t('plants.including0PlcPrograms', [r.plc_programs]) : '')); await load();
  }
  if (c === 'reset') { await ElMessageBox.confirm($t('plants.rebuildTheFactoryFromIts'), $t('plants.resetSimulation')); await post(P(p.id) + '/restart'); ElMessage.success($t('plants.resetComplete')); load(); }
  if (c === 'del') { await ElMessageBox.confirm($t('plants.delete0ItsConfigurationFile', [p.name]), $t('plants.deleteFactory'), { type: 'warning' }); await del('/api/plants/' + p.id); load(); }
}
</script>

<style scoped>
.np-row { display: flex; align-items: center; gap: 8px; } .np-where { margin-bottom: 10px; }
.here { margin-left: 6px; font-size: 11.5px; color: var(--hm-run-ink); background: var(--hm-run-soft); border-radius: 999px; padding: 1px 8px; vertical-align: 2px; } .np-tip { margin: 6px 0 10px; line-height: 1.6; }
.np-g { margin-top: 10px; } .np-gh { font-weight: 600; margin-bottom: 6px; font-size: 13px; }

.np-cards { display: grid; grid-template-columns: repeat(auto-fill, minmax(204px, 1fr)); gap: 10px; }
.np-card { border: 1px solid var(--hm-border); border-radius: 10px; padding: 0 12px 11px; cursor: pointer; display: grid; gap: 3px; align-content: start; overflow: hidden; transition: border-color var(--hm-dur-1), box-shadow var(--hm-dur-2); }
.np-card img { width: calc(100% + 24px); margin: 0 -12px 6px; aspect-ratio: 16 / 9; padding: 8px 0; box-sizing: border-box; background: radial-gradient(120% 90% at 50% 0%, #f6faff, #e6eefa); }
.np-card:hover { border-color: var(--el-color-primary-light-5); box-shadow: var(--hm-e2); } .np-card.on { border-color: var(--el-color-primary); box-shadow: 0 0 0 1px var(--el-color-primary); }
.np-card p { margin: 0; font-size: 12px; color: var(--el-text-color-regular); line-height: 1.5; } .np-card b { font-size: 13.5px; }
.np-busy { display: flex; gap: 12px; align-items: center; padding: 18px 6px; } .np-busy .el-icon { font-size: 26px; color: var(--el-color-primary); }
.pl-grid { grid-template-columns: repeat(auto-fill, minmax(calc(340px * var(--hm-scale)), 1fr)); }
.plant { padding: 0 0 16px; display: flex; flex-direction: column; gap: 12px; overflow: hidden; transition: border-color var(--hm-dur-2), box-shadow var(--hm-dur-2); }
.plant:hover { border-color: #c4d6ef; box-shadow: var(--hm-e2); } .plant > :not(.pl-pic) { margin-left: 18px; margin-right: 18px; }
.pl-pic { position: relative; aspect-ratio: 16 / 7.6; cursor: pointer; overflow: hidden; border-bottom: 1px solid var(--hm-border); background: radial-gradient(120% 90% at 50% 0%, #f6faff, #e4edfa); }
.pl-pic img { width: 100%; height: 100%; display: block; object-fit: contain; padding: 6px 0; box-sizing: border-box; transition: transform .5s var(--hm-ease); } .pl-pic img.shot { object-fit: cover; padding: 0; } .plant:hover .pl-pic img { transform: scale(1.03); }
.pl-st { position: absolute; left: 12px; top: 12px; display: inline-flex; align-items: center; gap: 6px; padding: 3px 10px 3px 8px; border-radius: 99px; background: rgba(255, 255, 255, .92); box-shadow: 0 0 0 1px rgba(16, 32, 60, .07), 0 2px 6px -2px rgba(16, 32, 60, .2); font-size: var(--hm-fs-xs); font-weight: 600; color: var(--hm-run-ink); }
.pl-st i { width: 7px; height: 7px; border-radius: 50%; background: var(--hm-run); } .pl-st.idle { color: var(--hm-idle-ink); } .pl-st.idle i { background: var(--hm-idle); }
.ph { min-width: 0; } .pl-name { display: flex; align-items: center; gap: 6px; min-width: 0; } .pl-name b { font-size: var(--hm-fs-lg); font-weight: 600; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; } .ph .small { margin-top: 2px; }
.stats { display: grid; grid-template-columns: repeat(3, 1fr); row-gap: 12px; padding: 12px 0; border-top: 1px solid var(--hm-hairline); border-bottom: 1px solid var(--hm-hairline); }
.stats > div { min-width: 0; padding-left: 14px; border-left: 1px solid var(--hm-border); } .stats > div:nth-child(3n + 1) { padding-left: 0; border-left: 0; }
.stats small { color: var(--hm-text-3); font-size: var(--hm-fs-xs); display: block; } .stats b { font-size: 19px; line-height: 1.3; font-weight: 700; letter-spacing: -.3px; font-family: var(--hm-font-num); font-variant-numeric: tabular-nums; white-space: nowrap; } .stats b.t { font-size: 14px; line-height: 25px; letter-spacing: 0; font-weight: 600; }
.stats em, .stats i { font-style: normal; font-weight: 400; color: var(--hm-text-3); font-size: 12px; letter-spacing: 0; } .stats em { font-size: 14px; } .stats i { margin-left: 4px; font-family: var(--hm-font); }
.tags { display: flex; flex-wrap: wrap; gap: 5px; } .acts { display: flex; margin-top: auto; } .acts :deep(.el-button + .el-button) { margin-left: 8px; }
.pl-add { min-height: 260px; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 6px; padding: 20px 28px; border: 1.5px dashed #c3d2e8; border-radius: var(--hm-r-lg); background: transparent; font: inherit; color: var(--hm-text); cursor: pointer; transition: border-color var(--hm-dur-2), background var(--hm-dur-2); }
.pl-add:hover { border-color: var(--hm-primary); background: rgba(20, 99, 214, .035); } .pl-add:focus-visible { outline: none; box-shadow: var(--hm-focus); }
.pl-add img { width: 150px; opacity: .9; transition: transform .4s var(--hm-ease); } .pl-add:hover img { transform: translateY(-4px); } .pl-add b { display: inline-flex; align-items: center; gap: 6px; font-size: var(--hm-fs-md); font-weight: 600; color: var(--hm-primary); } .pl-add small { max-width: 270px; font-size: var(--hm-fs-xs); line-height: 1.6; color: var(--hm-text-3); }
.pl-info { margin-top: 16px; grid-template-columns: minmax(0, 1.5fr) minmax(0, 1fr); } @media (max-width: 1000px) { .pl-info { grid-template-columns: minmax(0, 1fr); } }
.ln { display: flex; align-items: center; flex-wrap: wrap; gap: 4px 8px; padding: 8px 0; border-bottom: 1px solid var(--hm-hairline); font-size: var(--hm-fs-sm); } .ln > span { width: 96px; flex: none; color: var(--hm-text-2); font-weight: 500; } .ln small { color: var(--hm-text-3); font-size: var(--hm-fs-xs); }
.ln code { font-family: var(--hm-font-mono); font-size: 12.5px; color: var(--hm-text); background: var(--hm-surface-2); border: 1px solid var(--hm-hairline); border-radius: 6px; padding: 2px 8px; overflow-wrap: anywhere; }
.cp { border: 0; background: none; padding: 4px; margin-left: -4px; border-radius: 6px; color: var(--hm-text-3); cursor: pointer; display: inline-flex; } .cp:hover { color: var(--hm-primary); background: var(--hm-surface-3); }
.pl-note { margin: 12px 0 0; line-height: 1.6; }
.qs { list-style: none; counter-reset: q; margin: 0 0 8px; padding: 0; } .qs li { counter-increment: q; display: flex; gap: 10px; padding: 7px 0; font-size: var(--hm-fs-sm); line-height: 1.55; }
.qs li::before { content: counter(q); flex: none; width: 20px; height: 20px; border-radius: 6px; background: var(--hm-twin-soft, #e6f8f5); color: var(--hm-twin-ink); font: 600 12px/20px var(--hm-font-num); text-align: center; }
html.compact .plant { padding-bottom: 12px; }
</style>
