<template>
  <div class="plc-root hmi">
    <div class="hb">
      <el-select v-model="sid" size="small" style="width: 170px" :placeholder="$t('hmiPanel.selectScreen')" @change="loadScreen">
        <el-option v-for="h in list" :key="h.id" :value="h.id" :label="h.name + (SRC[srcOf(h)] ? '  · ' + SRC[srcOf(h)] : '')" />
      </el-select>
      <button v-if="!ro" class="plc-btn" :title="$t('hmiPanel.newScreen')" @click="newScreen"><el-icon><Plus /></el-icon>{{ $t('common.new') }}</button>
      <button v-if="!ro" class="plc-btn" :title="$t('hmiPanel.restoreHiddenBuiltInScreens')" @click="restoreHidden"><el-icon><RefreshLeft /></el-icon></button>
      <template v-if="doc">
        <i class="plc-sep" />
        <el-input v-model="doc.name" size="small" style="width: 140px" :disabled="mode === 'run'" />
        <el-select v-model="doc.cell" size="small" style="width: 170px" :placeholder="$t('hmiPanel.linkedPlc')" :disabled="mode === 'run'">
          <el-option v-for="o in options" :key="o.id" :value="o.id" :label="o.label" />
        </el-select>
        <el-radio-group v-if="!ro" v-model="mode" size="small">
          <el-radio-button value="edit">{{ $t('hmiPanel.configure') }}</el-radio-button>
          <el-radio-button value="run">{{ $t('common.run') }}</el-radio-button>
        </el-radio-group>
        <button v-if="mode === 'edit'" class="plc-btn" data-act="alarm-table" @click="almOpen = true"><el-icon><Bell /></el-icon>{{ $t('hmiPanel.alarmTable0', [doc.alarms.length]) }}</button>
        <el-tooltip v-if="SRC[srcOf(doc)]" :content="SRC_TIP[srcOf(doc)]" placement="bottom"><span class="plc-chip src">{{ SRC[srcOf(doc)] }}</span></el-tooltip>
        <span v-if="mode === 'run' && almView.unacked" class="plc-chip alm" :title="$t('hmiPanel.unacknowledgedAlarms')"><el-icon><Bell /></el-icon>{{ almView.unacked }}</span>
        <span class="grow" />
        <el-tooltip v-if="canShip" :content="$t('hmiPanel.storeThisScreenInThe')" placement="bottom">
          <button class="plc-btn" data-act="ship" @click="shipToModel"><el-icon><Upload /></el-icon>{{ $t('hmiPanel.saveToFactoryModel') }}</button>
        </el-tooltip>
        <span v-if="sess" class="plc-chip" :class="sess.s.online?.state">{{ STATE_CN[sess.s.online?.state] || '—' }}<i /></span>
        <span v-if="autoAt && !dirty" class="muted small" :title="$t('hmiPanel.automaticallySavesAfter15')">{{ $t('hmiPanel.autosaved0', [autoAt]) }}</span>
        <button v-if="!ro" class="plc-btn pri" :disabled="!dirty" @click="save()"><el-icon><DocumentChecked /></el-icon>{{ $t('common.save') }}</button>
        <button v-if="!ro" class="plc-btn" :title="$t('hmiPanel.deleteScreen')" @click="remove"><el-icon><Delete /></el-icon></button>
      </template>
    </div>
    <!-- Screens of the document: tabs while configuring, the current screen's name while running -->
    <div v-if="doc" class="tabs">
      <template v-if="mode === 'edit'">
        <button v-for="s in doc.screens" :key="s.id" class="tab" :class="{ on: s.id === cur }" :data-scr="s.id" @click="go(s.id)" @dblclick="renamePage(s)">
          <el-icon v-if="s.id === doc.start" class="star" :title="$t('hmiPanel.startScreen')"><StarFilled /></el-icon>{{ s.name }}
        </button>
        <button class="tab add" data-act="add-page" :title="$t('hmiPanel.addScreen')" @click="addPage"><el-icon><Plus /></el-icon></button>
        <span class="grow" />
        <template v-if="page">
          <button class="plc-btn" :disabled="page.id === doc.start" @click="doc.start = page.id"><el-icon><StarFilled /></el-icon>{{ $t('hmiPanel.setAsStartScreen') }}</button>
          <button class="plc-btn" @click="renamePage(page)"><el-icon><EditPen /></el-icon>{{ $t('hmiPanel.renameScreen') }}</button>
          <button class="plc-btn" :disabled="doc.screens.length < 2" @click="delPage"><el-icon><Delete /></el-icon>{{ $t('hmiPanel.deleteThisScreen') }}</button>
        </template>
      </template>
      <template v-else>
        <span class="cur-name"><el-icon><Monitor /></el-icon>{{ page?.name }}</span>
        <span v-if="cur !== doc.start" class="muted small">{{ $t('hmiPanel.useTheScreenChangeButtons') }}</span>
      </template>
    </div>
    <EmptyCells v-if="noCells" banner :running="running" :title="$t('hmiPanel.thisFactoryHasNoPlc')" />
    <div v-if="doc && page" class="hm">
      <!-- Widget library -->
      <div v-if="mode === 'edit'" class="pal">
        <div class="pt">{{ $t('hmiPanel.controls') }}</div>
        <button v-for="w in WIDGETS" :key="w.type" class="pi" :data-w="w.type" @click="addWidget(w.type)"><el-icon><component :is="w.icon" /></el-icon>{{ w.cn }}</button>
        <div class="tip muted">{{ $t('hmiPanel.clickAControlToAdd') }}</div>
      </div>
      <!-- Screen -->
      <div class="cv-wrap" @pointerdown.self="selId = ''">
        <div class="cv" :class="{ edit: mode === 'edit' }" :style="{ width: doc.size[0] + 'px', height: doc.size[1] + 'px' }" @pointerdown.self="selId = ''">
          <div v-for="w in page.widgets" :key="w.id" class="w" :class="['w-' + w.type, { sel: selId === w.id && mode === 'edit' }]"
            :style="{ left: w.x + 'px', top: w.y + 'px', width: w.w + 'px', height: w.h + 'px' }" :data-wid="w.id"
            @pointerdown="mode === 'edit' && startMove($event, w)">
            <!-- Button -->
            <button v-if="w.type === 'button'" class="hbtn" :style="{ background: w.color || '#1463d6' }" :class="{ dn: pressed === w.id || (w.mode === 'toggle' && (usePanel(w) ? panelOn[w.id] : isOn(w))) }"
              @pointerdown="mode === 'run' && press(w, true)" @pointerup="mode === 'run' && press(w, false)" @pointerleave="mode === 'run' && pressed === w.id && press(w, false)">
              {{ w.label || $t('common.button') }}</button>
            <!-- Screen change -->
            <button v-else-if="w.type === 'goto'" class="hgo" :class="{ bad: !screenOf(w.target) }" @click="mode === 'run' && go(w.target)">
              <span>{{ w.label || screenOf(w.target)?.name || $t('hmiPanel.screenChange') }}</span><el-icon><Right /></el-icon></button>
            <!-- Switch -->
            <div v-else-if="w.type === 'switch'" class="hsw" :class="{ on: isOn(w) }" @click="mode === 'run' && toggle(w)">
              <span class="knob" /><b>{{ w.label || $t('hmiPanel.switch') }}</b><small>{{ isOn(w) ? 'ON' : 'OFF' }}</small>
            </div>
            <!-- Indicator lamp -->
            <div v-else-if="w.type === 'lamp'" class="hlamp">
              <span class="bulb" :style="isOn(w) ? { background: w.color || '#22c55e', boxShadow: `0 0 16px ${w.color || '#22c55e'}` } : {}" />
              <b>{{ w.label || $t('ioWiring.indicatorLamp') }}</b>
            </div>
            <!-- Numeric display -->
            <div v-else-if="w.type === 'number'" class="hnum">
              <small>{{ w.label || w.var }}</small><b class="mono">{{ numText(w) }}</b><i>{{ w.unit }}</i>
            </div>
            <!-- Numeric input -->
            <div v-else-if="w.type === 'input'" class="hnum">
              <small>{{ w.label || w.var }}<i v-if="w.unit" class="iu">{{ w.unit }}</i></small>
              <input class="mono" :placeholder="numText(w)" :disabled="mode !== 'run'" @keydown.enter="writeNum(w, ($event.target as any).value); ($event.target as any).value = ''" />
            </div>
            <!-- Bar graph -->
            <div v-else-if="w.type === 'bar'" class="hbar">
              <small>{{ w.label || w.var }}</small>
              <div class="bt"><div class="bf" :style="{ height: barPct(w) + '%', background: w.color || '#1463d6' }" /></div>
              <b class="mono">{{ numText(w) }}<i v-if="w.unit"> {{ w.unit }}</i></b>
            </div>
            <!-- Trend -->
            <div v-else-if="w.type === 'trend'" class="htr">
              <div class="trh"><small>{{ w.label || $t('livePanel.trends') }}</small><span v-for="(v, i) in trendVars(w)" :key="v" class="lg" :style="{ color: COLORS[i % COLORS.length] }">● {{ v }}</span>
                <span class="grow" /><small class="mono">{{ w.min ?? 0 }} – {{ w.max ?? 100 }}</small></div>
              <svg :viewBox="`0 0 ${Math.max(10, w.w)} ${Math.max(10, w.h - 22)}`" preserveAspectRatio="none" class="trs">
                <polyline v-for="(v, i) in trendVars(w)" :key="v" :points="trendPts(w, v)" fill="none" :stroke="COLORS[i % COLORS.length]" stroke-width="1.6" />
              </svg>
            </div>
            <!-- Alarm view -->
            <div v-else-if="w.type === 'alarms'" class="hal">
              <div class="alh"><small>{{ w.label || $t('hmiPanel.alarmView') }}</small><span class="grow" />
                <small class="muted">{{ w.show === 'history' ? $t('hmiPanel.history') : $t('hmiPanel.currentAlarms') }}</small></div>
              <div class="alb">
                <table>
                  <thead><tr><th>{{ $t('hmiPanel.came') }}</th><th>{{ $t('hmiPanel.state') }}</th><th>{{ $t('hmiPanel.alarmText') }}</th><th>{{ $t('hmiPanel.wentAcked') }}</th></tr></thead>
                  <tbody>
                    <tr v-for="(e, i) in alarmRows(w)" :key="i" :class="['c-' + e.class, 's-' + (e.state || e.ev)]">
                      <td class="mono">{{ e.wall_in || e.wall }}</td>
                      <td>{{ stateText(e) }}</td>
                      <td>{{ e.text }}</td>
                      <td class="mono">{{ e.state ? [e.wall_out, e.wall_ack].filter(Boolean).join(' / ') : '' }}</td>
                    </tr>
                    <tr v-if="!alarmRows(w).length"><td colspan="4" class="muted none">{{ mode === 'edit' ? $t('hmiPanel.alarmsShowHereAtRuntime') : $t('hmiPanel.noAlarms') }}</td></tr>
                  </tbody>
                </table>
              </div>
              <div v-if="w.ack !== false" class="alf"><button class="plc-btn" :disabled="mode !== 'run' || !almView.unacked" data-act="ack" @click="ackAll">{{ $t('hmiPanel.acknowledge') }}</button></div>
            </div>
            <!-- Text / background frame -->
            <div v-else-if="w.type === 'text'" class="htext" :style="{ fontSize: (w.size || 16) + 'px', color: w.color }">{{ w.label || $t('hmiPanel.text') }}</div>
            <div v-else-if="w.type === 'rect'" class="hrect" :style="{ borderColor: w.color || 'var(--ld-ln)' }"><small>{{ w.label }}</small></div>
            <i v-if="mode === 'edit' && selId === w.id" class="rs" @pointerdown.stop="startResize($event, w)" />
            <span v-if="mode === 'edit' && w.var && w.type !== 'text'" class="vtag mono">{{ w.var }}</span>
            <span v-if="mode === 'edit' && w.type === 'goto'" class="vtag mono">→ {{ screenOf(w.target)?.name || '?' }}</span>
          </div>
          <div v-if="!page.widgets.length" class="empty muted">{{ mode === 'edit' ? $t('hmiPanel.selectAControlOnThe') : $t('hmiPanel.theScreenIsEmptySwitch') }}</div>
        </div>
      </div>
      <!-- Properties -->
      <div v-if="mode === 'edit'" class="props">
        <template v-if="sel">
          <div class="pt">{{ $t('hmiPanel.n0Properties', [WIDGETS.find((x) => x.type === sel.type)?.cn]) }}</div>
          <label>{{ $t('hmiPanel.text2') }}</label><el-input v-model="sel.label" size="small" />
          <template v-if="!['text', 'rect', 'trend', 'goto', 'alarms'].includes(sel.type)">
            <label>{{ $t('hmiPanel.boundVariable') }}</label>
            <el-select v-model="sel.var" size="small" filterable allow-create :placeholder="$t('hmiPanel.selectAVariable')" data-prop="var">
              <el-option-group v-for="g in groups(sel.type)" :key="g.label" :label="g.label">
                <el-option v-for="s in g.items" :key="s.name" :value="s.name" :label="s.name">
                  <span class="mono">{{ s.name }}</span><span class="opt-i">{{ s.addr || s.type }} {{ s.info }}</span>
                </el-option>
              </el-option-group>
            </el-select>
          </template>
          <template v-if="sel.type === 'goto'">
            <label>{{ $t('hmiPanel.targetScreen') }}</label>
            <el-select v-model="sel.target" size="small" data-prop="target">
              <el-option v-for="s in doc.screens" :key="s.id" :value="s.id" :label="s.name + (s.id === doc.start ? ' *' : '')" :disabled="s.id === cur" />
            </el-select>
          </template>
          <template v-if="sel.type === 'alarms'">
            <label>{{ $t('hmiPanel.shows') }}</label>
            <el-select v-model="sel.show" size="small" data-prop="show">
              <el-option value="active" :label="$t('hmiPanel.currentAlarms')" />
              <el-option value="history" :label="$t('hmiPanel.history')" />
            </el-select>
            <el-checkbox v-model="sel.ack" size="small" data-prop="ack">{{ $t('hmiPanel.showAcknowledgeButton') }}</el-checkbox>
            <div class="tip muted">{{ $t('hmiPanel.theAlarmViewShowsThe') }}</div>
          </template>
          <template v-if="sel.type === 'trend'">
            <label>{{ $t('hmiPanel.trendVariablesMax4') }}</label>
            <el-select v-model="sel.vars" size="small" multiple filterable :multiple-limit="4" data-prop="vars">
              <el-option v-for="s in pickList('number')" :key="s.name" :value="s.name" :label="s.name" />
            </el-select>
          </template>
          <template v-if="(sel.type === 'button' || sel.type === 'switch') && doc.cell !== '_sandbox'">
            <el-checkbox v-model="sel.panel" size="small">{{ $t('hmiPanel.pressPhysicalButtonsOnThe') }}</el-checkbox>
            <div class="tip muted">{{ $t('hmiPanel.checkedOperatesTheUnitPanel') }}</div>
          </template>
          <template v-if="sel.type === 'button'">
            <label>{{ $t('scenarios.action') }}</label>
            <el-select v-model="sel.mode" size="small" data-prop="mode">
              <el-option value="momentary" :label="$t('hmiPanel.momentaryActiveWhileHeldResets')" />
              <el-option value="toggle" :label="$t('hmiPanel.maintainedTogglesWithEachPress')" />
            </el-select>
            <template v-if="!sel.panel">
              <label>{{ $t('common.contact') }}</label>
              <el-select v-model="sel.nc" size="small" data-prop="nc">
                <el-option :value="false" :label="$t('hmiPanel.noPressed1EG')" />
                <el-option :value="true" :label="$t('hmiPanel.ncPressed0EG')" />
              </el-select>
            </template>
          </template>
          <template v-if="sel.type === 'bar' || sel.type === 'trend'">
            <label>{{ $t('common.scope') }}</label>
            <div class="row"><el-input-number v-model="sel.min" size="small" controls-position="right" /><el-input-number v-model="sel.max" size="small" controls-position="right" /></div>
          </template>
          <template v-if="sel.type === 'number' || sel.type === 'bar' || sel.type === 'input'"><label>{{ $t('common.unit') }}</label><el-input v-model="sel.unit" size="small" data-prop="unit" /></template>
          <template v-if="sel.type === 'text'"><label>{{ $t('hmiPanel.fontSize') }}</label><el-input-number v-model="sel.size" size="small" :min="10" :max="48" /></template>
          <template v-if="['button', 'lamp', 'bar', 'text', 'rect'].includes(sel.type)"><label>{{ $t('common.color') }}</label><el-color-picker v-model="sel.color" size="small" /></template>
          <label>{{ $t('hmiPanel.positionSize') }}</label>
          <div class="row mono small">{{ sel.x }}, {{ sel.y }} · {{ sel.w }}×{{ sel.h }}</div>
          <button class="plc-btn st" style="margin-top: 10px" @click="delWidget"><el-icon><Delete /></el-icon>{{ $t('hmiPanel.deleteControl') }}</button>
        </template>
        <template v-else>
          <div class="pt">{{ $t('hmiPanel.screen') }}</div>
          <label>{{ $t('hmiPanel.sizePixels') }}</label>
          <div class="row"><el-input-number v-model="doc.size[0]" size="small" :min="320" :max="1920" :step="20" /><el-input-number v-model="doc.size[1]" size="small" :min="240" :max="1080" :step="20" /></div>
          <div class="tip muted">{{ $t('hmiPanel.selectAControlToEdit') }}</div>
          <div v-if="lost.length" class="tip warn">{{ $t('hmiPanel.screensNotReachable0', [lost.join(', ')]) }}</div>
        </template>
      </div>
    </div>
    <div v-else-if="!doc" class="pad muted">{{ $t('hmiPanel.noScreensYetClickNew') }}</div>
    <!-- Alarm table -->
    <el-dialog v-model="almOpen" :title="$t('hmiPanel.alarmTable')" width="900px" append-to-body>
      <div class="tip muted" style="margin: 0 0 8px">{{ $t('hmiPanel.eachRowWatchesOneBit') }}</div>
      <el-table v-if="doc" :data="doc.alarms" size="small" max-height="420" class="alt" :empty-text="$t('hmiPanel.noAlarmsDefinedYet')">
        <el-table-column :label="$t('hmiPanel.alarmNo')" width="80"><template #default="{ row }"><el-input v-model="row.id" size="small" /></template></el-table-column>
        <el-table-column :label="$t('hmiPanel.tagOrAddress')" width="200">
          <template #default="{ row }">
            <el-select v-model="row.tag" size="small" filterable allow-create default-first-option :placeholder="$t('hmiPanel.selectAVariable')">
              <el-option v-for="s in alarmTags" :key="s.name" :value="s.name" :label="s.name"><span class="mono">{{ s.name }}</span><span class="opt-i">{{ s.addr || s.type }}</span></el-option>
            </el-select>
          </template>
        </el-table-column>
        <el-table-column :label="$t('hmiPanel.bit')" width="110">
          <template #default="{ row }"><el-input-number v-model="row.bit" size="small" :min="0" :max="31" controls-position="right" :value-on-clear="null" style="width: 90px" /></template>
        </el-table-column>
        <el-table-column :label="$t('hmiPanel.bitAddress')" width="90"><template #default="{ row }"><span class="mono small">{{ bitAddr(row) || '—' }}</span></template></el-table-column>
        <el-table-column :label="$t('hmiPanel.class')" width="130">
          <template #default="{ row }">
            <el-select v-model="row.class" size="small">
              <el-option value="alarm" :label="$t('hmiPanel.classAlarm')" />
              <el-option value="warning" :label="$t('hmiPanel.classWarning')" />
            </el-select>
          </template>
        </el-table-column>
        <el-table-column :label="$t('hmiPanel.alarmText')"><template #default="{ row }"><el-input v-model="row.text" size="small" /></template></el-table-column>
        <el-table-column width="60"><template #default="{ $index }"><button class="plc-btn" @click="doc.alarms.splice($index, 1)"><el-icon><Delete /></el-icon></button></template></el-table-column>
      </el-table>
      <template #footer>
        <button class="plc-btn" data-act="add-alarm" @click="addAlarm"><el-icon><Plus /></el-icon>{{ $t('hmiPanel.addAlarm') }}</button>
        <button class="plc-btn pri" @click="almOpen = false">{{ $t('common.close') }}</button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { $t } from '../i18n';
import './plc.css';
import { ElMessage, ElMessageBox } from 'element-plus';
import { computed, onBeforeUnmount, reactive, ref, shallowRef, watch } from 'vue';
import { ed, exec } from '../editor/store';
import { useCells } from './cells';
import EmptyCells from './EmptyCells.vue';
import { canEdit, get, P, post } from '../api';
import { FB_FIELD_TYPE, fmtVal, plcApi, STATE_CN } from './plcApi';
import { Sess, useSession } from './session';

const props = defineProps<{ pid: string; bid?: string; screen?: string }>();
const { options, bid: defBid, noCells, running, hmiScreen, loaded: cellsLoaded } = useCells(() => props.pid, () => props.bid);
const ro = computed(() => !canEdit());
const SRC: Record<string, string> = { model: $t('hmiPanel.includedWithUnit'), seed: $t('hmiPanel.includedWithSoftware'), auto: $t('entityPage.autoGenerated'), demo: $t('hmiPanel.demo') };
const SRC_TIP: Record<string, string> = {
  model: $t('hmiPanel.thisScreenIsStoredIn'),
  seed: $t('hmiPanel.aScreenIncludedWithThe'),
  auto: $t('hmiPanel.aPanelGeneratedFromThe'),
  demo: $t('hmiPanel.aDemoScreenForThe'),
};
const srcOf = (h: any) => String(h?.source || '').split('+').pop() as string;
const WIDGETS = [
  { type: 'button', cn: $t('common.button'), icon: 'Pointer', w: 110, h: 46 }, { type: 'switch', cn: $t('hmiPanel.switch'), icon: 'Switch', w: 130, h: 46 },
  { type: 'lamp', cn: $t('ioWiring.indicatorLamp'), icon: 'Sunny', w: 110, h: 46 }, { type: 'number', cn: $t('hmiPanel.numericDisplay'), icon: 'Odometer', w: 140, h: 58 },
  { type: 'input', cn: $t('hmiPanel.numericInput'), icon: 'EditPen', w: 140, h: 58 }, { type: 'bar', cn: $t('hmiPanel.barGraph'), icon: 'Histogram', w: 70, h: 170 },
  { type: 'trend', cn: $t('hmiPanel.trendChart'), icon: 'TrendCharts', w: 360, h: 180 }, { type: 'goto', cn: $t('hmiPanel.screenChange'), icon: 'Right', w: 140, h: 44 },
  { type: 'alarms', cn: $t('hmiPanel.alarmView'), icon: 'Bell', w: 520, h: 220 }, { type: 'text', cn: $t('hmiPanel.text2'), icon: 'Document', w: 160, h: 30 },
  { type: 'rect', cn: $t('hmiPanel.groupBox'), icon: 'Crop', w: 260, h: 160 },
];
const COLORS = ['#1463d6', '#15a34a', '#d99a16', '#dc2b2b'];
const list = ref<any[]>([]);
const sid = ref(props.screen || '');
const doc = ref<any>(null);
const cur = ref('');
const saved = ref('');
const mode = ref<'edit' | 'run'>('run');
const selId = ref('');
const pressed = ref('');
const almOpen = ref(false);
const page = computed(() => doc.value?.screens.find((s: any) => s.id === cur.value) || doc.value?.screens[0] || null);
const sel = computed(() => page.value?.widgets.find((w: any) => w.id === selId.value));
const dirty = computed(() => !!doc.value && JSON.stringify(doc.value) !== saved.value);
const sessRef = shallowRef<Sess | null>(null);
const sess = computed(() => sessRef.value);
let release: (() => void) | null = null;
const hist = reactive<Record<string, number[]>>({});
const screenOf = (id: string) => doc.value?.screens.find((s: any) => s.id === id);

/** Format 2 document as the editor keeps it (the server also sends widgets = start screen for old clients: dropped here). */
function v2(d: any) {
  if (!Array.isArray(d.screens)) d.screens = [{ id: 'main', name: d.name || $t('hmiPanel.mainScreen'), widgets: d.widgets || [] }];
  delete d.widgets;
  d.size ||= [960, 560]; d.alarms ||= []; d.version = 2;
  if (!d.screens.some((s: any) => s.id === d.start)) d.start = d.screens[0]?.id || 'main';
  for (const s of d.screens) s.widgets ||= [];
  return d;
}
async function loadList() {
  list.value = (await plcApi.hmiList(props.pid)).items;
  if (!sid.value && list.value.length) {
    // 4.3: bid can be a PLC block, HMI block (its specified screen / bound PLC's screen), or PLC-controlled equipment
    const want = props.bid ? defBid.value : '';
    const scrId = hmiScreen.value;
    sid.value = (list.value.find((h) => scrId && h.id === scrId) || list.value.find((h) => want && h.cell === want) || list.value[0]).id;
    await loadScreen();
  }
  if (!list.value.length) mode.value = 'edit';
}
async function loadScreen() {
  if (!sid.value) return;
  const d = v2(await plcApi.hmiGet(props.pid, sid.value));
  doc.value = d; saved.value = d.new ? '' : JSON.stringify(d); selId.value = ''; cur.value = d.start;
  almView.active = []; almView.history = []; almView.unacked = 0;
}
async function newScreen() {
  const r: any = await ElMessageBox.prompt($t('hmiPanel.screenName'), $t('hmiPanel.newHmiScreen'), { inputValue: $t('hmiPanel.operatorPanel') }).catch(() => null);
  if (!r) return;
  let i = list.value.length + 1;
  while (list.value.some((h) => h.id === 'screen' + i)) i++;
  doc.value = v2({ id: 'screen' + i, name: r.value || $t('hmiPanel.screen'), cell: defBid.value || '_sandbox', size: [960, 560], start: 'main',
    screens: [{ id: 'main', name: $t('hmiPanel.mainScreen'), widgets: [] }], alarms: [] });
  cur.value = 'main';
  sid.value = doc.value.id; saved.value = ''; mode.value = 'edit';
  await save(true);
  if (noCells.value) ElMessage.info({ message: $t('hmiPanel.thisFactoryHasNoPlc2'), duration: 6000 });
}
async function save(quiet = false) {
  if (ro.value || !doc.value) return;
  const d = v2(await plcApi.hmiPut(props.pid, doc.value.id, doc.value));
  saved.value = JSON.stringify(doc.value = { ...doc.value, ...d, new: undefined });
  if (!screenOf(cur.value)) cur.value = doc.value.start;
  list.value = (await plcApi.hmiList(props.pid)).items;
  autoAt.value = new Date().toLocaleTimeString();
  if (!quiet) ElMessage.success($t('hmiPanel.screenSaved'));
}
// Auto-save configuration after 1.5 s of inactivity to avoid losing changes when the window closes
const autoAt = ref('');
let autoT: any = null;
watch(() => (doc.value ? JSON.stringify(doc.value) : ''), () => {
  clearTimeout(autoT);
  if (!dirty.value || ro.value || !doc.value || doc.value.new) return;
  autoT = setTimeout(() => save(true).catch(() => undefined), 1500);
});
onBeforeUnmount(() => { clearTimeout(autoT); if (dirty.value && !ro.value && doc.value) save(true).catch(() => undefined); });
async function restoreHidden() {
  const r = await plcApi.hmiRestore(props.pid);
  await loadList();
  ElMessage.success(r.restored ? $t('hmiPanel.hiddenScreensRestored0', [r.restored]) : $t('hmiPanel.noHiddenScreens'));
}
async function remove() {
  const src = String(doc.value.source || '');
  const msg = src.startsWith('user+') ? $t('hmiPanel.deleteYourSavedVersionAnd', [SRC[srcOf(doc.value)], doc.value.name])
    : SRC[src] ? $t('hmiPanel.hideTheScreen1From', [SRC[src], doc.value.name]) : $t('hmiPanel.deleteHmi0', [doc.value.name]);
  await ElMessageBox.confirm(msg, $t('common.delete'), { type: 'warning' });
  await plcApi.hmiDel(props.pid, doc.value.id);
  doc.value = null; sid.value = '';
  await loadList();
}
const canShip = computed(() => !!doc.value && (ed.model?.blocks || []).some((b: any) => b.id === doc.value.cell && (b.type === 'plc' || b.type === 'cell')));
function shipToModel() {
  const b = (ed.model?.blocks || []).find((x: any) => x.id === doc.value.cell);
  if (!b) return;
  const clean = JSON.parse(JSON.stringify(doc.value));
  for (const k of ['source', 'saved_at', 'new', 'cell', 'widgets']) delete clean[k];
  const key = b.type === 'plc' ? 'params.hmi' : 'params.cell.hmi';     // 4.3: screens are stored on the PLC block
  const list0 = ((b.type === 'plc' ? b.params?.hmi : b.params?.cell?.hmi) || []).filter((h: any) => h.id !== clean.id);
  exec([{ op: 'update_block', id: b.id, set: { [key]: [...list0, clean] } }], $t('hmiPanel.saveHmiScreen0To', [clean.name, b.name || b.id]));
  ElMessage.success($t('hmiPanel.writtenTo0DraftSave', [b.name || b.id]));
}

// ---------------- Screens of the document
function go(id: string) {
  if (!screenOf(id)) { if (mode.value === 'run') ElMessage.warning($t('hmiPanel.thisButtonHasNoTarget')); return; }
  cur.value = id; selId.value = '';
}
async function addPage() {
  let i = doc.value.screens.length + 1;
  while (screenOf('s' + i)) i++;
  doc.value.screens.push({ id: 's' + i, name: $t('hmiPanel.screen0', [i]), widgets: [] });
  go('s' + i);
}
async function renamePage(s: any) {
  if (mode.value !== 'edit') return;
  const r: any = await ElMessageBox.prompt($t('hmiPanel.screenName'), $t('hmiPanel.renameScreen'), { inputValue: s.name }).catch(() => null);
  if (r?.value) s.name = r.value;
}
async function delPage() {
  const s = page.value;
  if (!s || doc.value.screens.length < 2) return;
  await ElMessageBox.confirm($t('hmiPanel.deleteTheScreen0', [s.name]), $t('common.delete'), { type: 'warning' });
  doc.value.screens = doc.value.screens.filter((x: any) => x.id !== s.id);
  for (const x of doc.value.screens) for (const w of x.widgets) if (w.type === 'goto' && w.target === s.id) w.target = '';
  if (doc.value.start === s.id) doc.value.start = doc.value.screens[0].id;
  go(doc.value.start);
}
/** Screens that cannot be reached from the start screen through screen-change buttons. */
const lost = computed(() => {
  const d = doc.value; if (!d) return [];
  const seen = new Set<string>(); const todo = [d.start];
  while (todo.length) {
    const id = todo.pop() as string; const s = screenOf(id);
    if (!s || seen.has(id)) continue;
    seen.add(id);
    for (const w of s.widgets) if (w.type === 'goto' && w.target) todo.push(w.target);
  }
  return d.screens.filter((s: any) => !seen.has(s.id)).map((s: any) => s.name);
});

function addWidget(type: string) {
  const d = WIDGETS.find((x) => x.type === type)!;
  const n = page.value.widgets.length;
  const w: any = { id: 'w' + Date.now().toString(36), type, x: 24 + (n % 6) * 30, y: 24 + (n % 6) * 30, w: d.w, h: d.h, label: '', var: '' };
  if (type === 'button') w.mode = 'momentary';
  if (type === 'bar' || type === 'trend') { w.min = 0; w.max = 100; }
  if (type === 'trend') w.vars = [];
  if (type === 'goto') { delete w.var; w.target = doc.value.screens.find((s: any) => s.id !== cur.value)?.id || ''; }
  if (type === 'alarms') { delete w.var; w.show = 'active'; w.ack = true; }
  page.value.widgets.push(w);
  selId.value = w.id;
}
function delWidget() { page.value.widgets = page.value.widgets.filter((w: any) => w.id !== selId.value); selId.value = ''; }
const snap = (v: number) => Math.round(v / 10) * 10;
function track(e: PointerEvent, fn: (dx: number, dy: number) => void) {
  const x0 = e.clientX, y0 = e.clientY;
  const mv = (ev: PointerEvent) => fn(ev.clientX - x0, ev.clientY - y0);
  const up = () => { removeEventListener('pointermove', mv); removeEventListener('pointerup', up); };
  addEventListener('pointermove', mv); addEventListener('pointerup', up);
}
function startMove(e: PointerEvent, w: any) {
  if ((e.target as HTMLElement).closest('.rs')) return;
  selId.value = w.id;
  const x = w.x, y = w.y;
  track(e, (dx, dy) => { w.x = Math.max(0, Math.min(doc.value.size[0] - w.w, snap(x + dx))); w.y = Math.max(0, Math.min(doc.value.size[1] - w.h, snap(y + dy))); });
}
function startResize(e: PointerEvent, w: any) {
  const ww = w.w, hh = w.h;
  track(e, (dx, dy) => { w.w = Math.max(40, snap(ww + dx)); w.h = Math.max(24, snap(hh + dy)); });
}

// ---------------- Alarm table
function addAlarm() {
  let i = doc.value.alarms.length + 1;
  while (doc.value.alarms.some((a: any) => a.id === 'A' + i)) i++;
  const last = doc.value.alarms[doc.value.alarms.length - 1];
  doc.value.alarms.push({ id: 'A' + i, tag: last?.tag || '', bit: last && last.bit !== null && last.bit !== undefined ? Math.min(31, last.bit + 1) : null, class: 'alarm', text: '' });
}
/** Address of a tag (PLC tag table, I/O, or the text itself when it is an address). */
function addrOf(tag: string) {
  const up = String(tag || '').toUpperCase();
  const t = [...ptags.value, ...(sessRef.value?.s.io || [])].find((x: any) => String(x.name).toUpperCase() === up);
  return String(t?.addr || tag || '');
}
/** The memory bit an alarm row watches (Siemens byte order: %MW100 bit 0 = %M101.0, bit 8 = %M100.0). */
function bitAddr(a: any) {
  const ad = addrOf(a.tag).replace(/^%?/, '%').toUpperCase();
  let m = /^%MX?(\d+)\.([0-7])$/.exec(ad);
  if (m) return a.bit === null || a.bit === undefined || a.bit === 0 ? `%M${+m[1]}.${+m[2]}` : '';
  m = /^%M([WD])(\d+)$/.exec(ad);
  if (m && a.bit !== null && a.bit !== undefined) { const size = m[1] === 'W' ? 2 : 4; return `%M${+m[2] + size - 1 - Math.floor(a.bit / 8)}.${a.bit % 8}`; }
  return '';
}

// ---------------- Runtime
const cellId = computed(() => doc.value?.cell || defBid.value);
/** PLC tag table of a 7.0 project (name, type, address, comment) for the tag pickers. */
const ptags = ref<any[]>([]);
watch(cellId, async (b) => {
  release?.(); release = null; sessRef.value = null; ptags.value = [];
  if (!b) return;
  const s = useSession(props.pid, b);
  sessRef.value = s; release = s.use();
  try { await s.load(); } catch { /* Already notified */ }
  loadTags(b);
}, { immediate: true });
onBeforeUnmount(() => release?.());
async function loadTags(b: string) {
  if (b === '_sandbox') return;
  try { const r: any = await get(`${P(props.pid)}/cells/${encodeURIComponent(b)}/project`, true); ptags.value = (r?.project?.tags || []).filter((t: any) => t.name); } catch { ptags.value = []; }
}
const on = () => sessRef.value?.s.online;
function val(name: string) {
  const o = on(); if (!o || !name) return undefined;
  if (name.includes('.')) { const [b, f] = name.split('.'); const k = Object.keys(o.vars || {}).find((x) => x.toUpperCase() === b.toUpperCase()); return k ? o.vars[k]?.[f.toUpperCase()] : undefined; }
  const io = (o.io || []).find((r: any) => r.name.toUpperCase() === name.toUpperCase());
  if (io) return io.value;
  const k = Object.keys(o.vars || {}).find((x) => x.toUpperCase() === name.toUpperCase());
  return k ? o.vars[k] : undefined;
}
const isOn = (w: any) => !!val(w.var);
function numText(w: any) {
  const v = val(w.var);
  if (v === undefined) return '—';
  const f = String(w.var || '').split('.')[1]?.toUpperCase();
  return fmtVal(v, f ? FB_FIELD_TYPE[f] : on()?.types?.[w.var]);
}
function barPct(w: any) { const v = Number(val(w.var) || 0); const lo = w.min ?? 0, hi = w.max ?? 100; return Math.max(0, Math.min(100, ((v - lo) / ((hi - lo) || 1)) * 100)); }
function isInput(name: string) { return (sessRef.value?.s.io || []).some((e: any) => e.dir === 'in' && e.name.toUpperCase() === String(name).toUpperCase()); }
const BOOLS = ['BOOL'];
const NOT_NUM = ['TON', 'TOF', 'TP', 'CTU', 'CTD', 'CTUD', 'R_TRIG', 'F_TRIG', 'SR', 'RS', 'PID_COMPACT'];
/** Program symbols + the PLC tag table, filtered by what the widget can show. */
function pickList(type: string) {
  const all: any[] = [...(sessRef.value?.symbols() || [])];
  const seen = new Set(all.map((s) => s.name.toUpperCase()));
  for (const t of ptags.value) if (!seen.has(t.name.toUpperCase())) { seen.add(t.name.toUpperCase()); all.push({ name: t.name, type: String(t.type || '').toUpperCase(), info: t.comment || '', addr: t.addr }); }
  if (['button', 'switch', 'lamp'].includes(type)) return all.filter((s) => BOOLS.includes(String(s.type).toUpperCase()));
  return all.filter((s) => !BOOLS.includes(String(s.type).toUpperCase()) && !NOT_NUM.includes(String(s.type).toUpperCase()));
}
function groups(type: string) {
  const io = new Map((sessRef.value?.s.io || []).map((e: any) => [e.name.toUpperCase(), e]));
  const tg = new Map(ptags.value.map((t: any) => [String(t.name).toUpperCase(), t]));
  const ak = (a?: string) => { const m = /^%[IQM]([XWBD]?)(\d+)(?:\.(\d+))?/i.exec(a || ''); return m ? (m[1] && m[1].toUpperCase() !== 'X' ? 1e6 : 0) + Number(m[2]) * 8 + Number(m[3] || 0) : 1e9; };
  const rows = pickList(type).map((x: any) => {
    const e: any = io.get(x.name.toUpperCase()); const t: any = tg.get(x.name.toUpperCase());
    return { ...x, dir: e?.dir, tag: !e && !!t, addr: e?.addr || t?.addr || x.addr, info: e?.comment || t?.comment || x.info || '' };
  });
  const by = (d: string | undefined) => rows.filter((x: any) => x.dir === d && (d || !x.tag)).sort((a: any, b: any) => ak(a.addr) - ak(b.addr));
  return [{ label: $t('hmiPanel.plcTagTable'), items: rows.filter((x: any) => x.tag).sort((a: any, b: any) => ak(a.addr) - ak(b.addr)) },
    { label: $t('hmiPanel.inputsIButtonsSensors'), items: by('in') }, { label: $t('hmiPanel.outputsQActuatorsIndicatorLamps'), items: by('out') },
    { label: $t('hmiPanel.programVariables'), items: by(undefined).sort((a: any, b: any) => a.name.localeCompare(b.name)) }].filter((g) => g.items.length);
}
/** Alarm table tag picker: word tags and bits (PLC tag table first). */
const alarmTags = computed(() => {
  const out: any[] = []; const seen = new Set<string>();
  const add = (name: string, type: string, addr?: string) => { const k = name.toUpperCase(); if (!seen.has(k)) { seen.add(k); out.push({ name, type, addr }); } };
  for (const t of ptags.value) if (/^(WORD|DWORD|INT|DINT|BOOL)$/i.test(String(t.type))) add(t.name, String(t.type).toUpperCase(), t.addr);
  for (const s of sessRef.value?.symbols() || []) if (/^(WORD|DWORD|INT|DINT|BOOL)$/i.test(String(s.type))) add(s.name, String(s.type).toUpperCase());
  return out;
});
async function setVar(name: string, v: any, release_ = false) {
  if (ro.value) return;
  const s = sessRef.value; if (!s || !name) { ElMessage.warning($t('hmiPanel.thisControlIsNotBound')); return; }
  try {
    if (isInput(name)) await s.act({ action: 'force', name, value: release_ ? null : v });
    else await s.act({ action: 'write', name, value: v });
  } catch { /* Already notified */ }
}
/** Press a physical button on the unit console (control-layer panel interface: the unit handles NC wiring and E-Stop latching; 3D buttons move too). */
const usePanel = (w: any) => !!w.panel && !!doc.value?.cell && doc.value.cell !== '_sandbox';
const panelOn = reactive<Record<string, boolean>>({});
async function panel(w: any, action: string) {
  // 4.3: the screen is bound to a PLC block; buttons belong to the control unit connected by signal wire (device / point in the I/O table)
  const e: any = (sessRef.value?.s.io || []).find((r: any) => String(r.name).toUpperCase() === String(w.var || '').toUpperCase());
  const dev = e?.device || doc.value.cell, comp = e?.point || w.var;
  try { await post(`${P(props.pid)}/cells/${encodeURIComponent(dev)}/panel`, { comp, action, hold: 0 }); sessRef.value?.poll(); } catch { /* Already notified */ }
}
async function press(w: any, down: boolean) {
  if (ro.value) return;
  if (usePanel(w)) {
    if (w.mode === 'toggle') { if (down) { panelOn[w.id] = !panelOn[w.id]; await panel(w, panelOn[w.id] ? 'press' : 'release'); } return; }
    pressed.value = down ? w.id : '';
    await panel(w, down ? 'press' : 'release');
    return;
  }
  if (w.mode === 'toggle') { if (down) await setVar(w.var, !isOn(w)); return; }
  pressed.value = down ? w.id : '';
  const v = w.nc ? !down : down;                    // NC button: pressed = 0
  if (isInput(w.var)) await setVar(w.var, v, !down);  // Bound input tag: force on press, release force on release
  else await setVar(w.var, v);
}
async function toggle(w: any) { if (usePanel(w)) { panelOn[w.id] = !panelOn[w.id]; await panel(w, 'toggle'); return; } await setVar(w.var, !isOn(w)); }
async function writeNum(w: any, v: string) { if (v !== '') await setVar(w.var, v); }
const trendVars = (w: any) => (w.vars?.length ? w.vars : w.var ? [w.var] : []);
watch(() => sessRef.value?.s.lastPoll, () => {
  if (!doc.value) return;
  const names = new Set<string>();
  for (const s of doc.value.screens) for (const w of s.widgets) if (w.type === 'trend') for (const v of trendVars(w)) names.add(v);
  for (const v of names) {
    const x = Number(val(v)); const k = v.toUpperCase();
    (hist[k] ||= []).push(Number.isFinite(x) ? x : 0);
    if (hist[k].length > 240) hist[k].splice(0, hist[k].length - 240);
  }
});
function trendPts(w: any, v: string) {
  const d = hist[v.toUpperCase()] || [];
  const W = Math.max(10, w.w), H = Math.max(10, w.h - 22);
  const lo = w.min ?? 0, hi = w.max ?? 100;
  const n = d.length;
  return d.map((y, i) => `${W - ((n - 1 - i) / 239) * W},${H - ((Math.max(lo, Math.min(hi, y)) - lo) / ((hi - lo) || 1)) * H}`).join(' ');       // Newest on the right
}

// ---------------- Alarms (evaluated on the server while the screen is open: plc/hmi.py AlarmEngine)
const almView = reactive<any>({ active: [], history: [], unacked: 0 });
let almT: any = null;
const almUrl = () => `${P(props.pid)}/hmi/${encodeURIComponent(doc.value.id)}/alarms`;
async function pollAlarms() {
  clearTimeout(almT); almT = null;
  if (!doc.value || mode.value !== 'run' || !doc.value.alarms.length || doc.value.new) return;
  try {
    if (!dirty.value) Object.assign(almView, await get(almUrl() + `?cell=${encodeURIComponent(cellId.value || '')}`, true));
  } catch { /* next round */ }
  almT = setTimeout(pollAlarms, document.hidden ? 3000 : 1000);
}
watch(() => [mode.value, doc.value?.id, doc.value?.alarms.length, dirty.value], () => pollAlarms());
onBeforeUnmount(() => clearTimeout(almT));
async function ackAll() {
  if (ro.value || !doc.value) return;
  try { Object.assign(almView, await post(almUrl() + '/ack', {})); } catch { /* Already notified */ }
}
function alarmRows(w: any) {
  if (mode.value !== 'run') return [];
  return w.show === 'history' ? almView.history.slice(0, 50) : almView.active;
}
/** Active list: state (in = unacknowledged, in_ack, out = went but not acknowledged); history: event (in, out, ack). */
function stateText(e: any) {
  const st: Record<string, string> = { in: $t('hmiPanel.stateIn'), in_ack: $t('hmiPanel.stateInAck'), out: $t('hmiPanel.stateOut') };
  const ev: Record<string, string> = { in: $t('hmiPanel.evIn'), out: $t('hmiPanel.evOut'), ack: $t('hmiPanel.evAck') };
  const t = e.state ? st[e.state] || e.state : ev[e.ev] || e.ev;
  if (e.class === 'warning') return $t('hmiPanel.classWarning') + (e.state ? '' : ' · ' + t);
  return $t('hmiPanel.classAlarm') + ' · ' + t;
}
// If an object (PLC / HMI block / equipment) is specified, wait for the PLC list to load before choosing the screen
if (!props.bid) loadList();
else if (cellsLoaded.value) loadList();
else { const stop = watch(cellsLoaded, (v) => { if (v) { stop(); loadList(); } }); }
</script>

<style scoped>
.hmi { display: flex; flex-direction: column; height: 100%; min-height: 0; background: var(--ld-bg); }
.hb { display: flex; align-items: center; gap: 6px; padding: 6px 8px; border-bottom: 1px solid var(--ld-ln); background: var(--ld-card); flex-wrap: wrap; }
.tabs { display: flex; align-items: center; gap: 4px; padding: 4px 8px; border-bottom: 1px solid var(--ld-ln); background: var(--ld-card); flex-wrap: wrap; min-height: 34px; box-sizing: border-box; }
.tab { display: inline-flex; align-items: center; gap: 4px; height: 26px; padding: 0 10px; border: 1px solid var(--ld-ln); border-radius: 5px; background: var(--ld-bg);
  color: var(--ld-tx); cursor: pointer; font: inherit; font-size: 12.5px; }
.tab.on { border-color: var(--hmi-sel); background: var(--ld-info-bg); font-weight: 600; }
.tab.add { padding: 0 6px; }
.tab .star, .cur-name .el-icon { color: #d99a16; }
.cur-name { display: inline-flex; align-items: center; gap: 6px; font-weight: 600; }
.hm { flex: 1; min-height: 0; display: flex; }
.pal { width: 132px; flex: none; border-right: 1px solid var(--ld-ln); padding: 6px; overflow: auto; background: var(--ld-card); }
.pt { font-weight: 600; margin: 2px 2px 8px; }
.pi { display: flex; align-items: center; gap: 6px; width: 100%; min-height: 30px; margin-bottom: 4px; padding: 4px 8px; border: 1px solid var(--ld-ln); text-align: left; line-height: 1.2; border-radius: 5px; background: var(--ld-bg);
  color: var(--ld-tx); cursor: pointer; font: inherit; }
.pi:hover { border-color: var(--ld-sel); } .pi .el-icon { flex: none; }
.tip { font-size: 11px; line-height: 1.6; margin-top: 8px; }
.tip.warn { color: #b45309; }
.cv-wrap { flex: 1; min-width: 0; overflow: auto; padding: 16px; background: var(--ld-bar); }
.cv { position: relative; background: var(--hmi-panel); border-radius: 6px; box-shadow: 0 2px 12px var(--ld-shadow); color: var(--hmi-tx); }
.cv.edit { background-image: radial-gradient(var(--hmi-grid) 1px, transparent 1px); background-size: 10px 10px; }
.w { position: absolute; box-sizing: border-box; }
.cv.edit .w { cursor: move; outline: 1px dashed var(--hmi-grid); }
.w.sel { outline: 2px solid var(--hmi-sel) !important; }
.rs { position: absolute; right: -5px; bottom: -5px; width: 11px; height: 11px; background: var(--hmi-sel); border-radius: 2px; cursor: nwse-resize; }
.vtag { position: absolute; left: 0; top: -15px; font-size: 10px; color: var(--hmi-sel); white-space: nowrap; }
.hbtn { width: 100%; height: 100%; border: 0; border-radius: 6px; color: #fff; font: 600 14px "Microsoft YaHei", sans-serif; cursor: pointer;
  box-shadow: 0 3px 0 var(--ld-shadow), inset 0 1px 0 rgba(255, 255, 255, .25); }
.hbtn.dn { transform: translateY(2px); box-shadow: 0 1px 0 var(--ld-shadow), inset 0 2px 6px var(--ld-shadow); filter: brightness(.9); }
.hgo { display: flex; align-items: center; justify-content: space-between; gap: 6px; width: 100%; height: 100%; padding: 0 12px; border: 2px solid var(--hmi-sel); border-radius: 6px;
  background: var(--hmi-card); color: var(--hmi-sel); font: 600 14px "Microsoft YaHei", sans-serif; cursor: pointer; }
.hgo.bad { border-style: dashed; border-color: var(--hmi-off); color: var(--hmi-mu); }
.cv.edit .hbtn, .cv.edit .hsw, .cv.edit .hgo, .cv.edit .hal { pointer-events: none; }
.hsw { display: flex; align-items: center; gap: 8px; height: 100%; padding: 0 10px; background: var(--hmi-card); border: 1px solid var(--hmi-ln); border-radius: 23px; cursor: pointer; }
.hsw .knob { width: 34px; height: 20px; border-radius: 10px; background: var(--hmi-off); position: relative; flex: none; transition: background .15s; }
.hsw .knob::after { content: ''; position: absolute; top: 2px; left: 2px; width: 16px; height: 16px; border-radius: 50%; background: #fff; transition: left .15s; }
.hsw.on .knob { background: var(--ld-on-led); } .hsw.on .knob::after { left: 16px; }
.hsw small { margin-left: auto; color: var(--hmi-mu); }
.hlamp { display: flex; align-items: center; gap: 10px; height: 100%; padding: 0 8px; }
.bulb { width: 28px; height: 28px; border-radius: 50%; background: var(--hmi-off); border: 2px solid var(--hmi-ln); flex: none; }
.hnum { display: flex; flex-direction: column; justify-content: center; height: 100%; padding: 4px 10px; background: var(--hmi-lcd); border-radius: 6px; color: var(--hmi-lcd-tx); position: relative; }
.hnum small { color: var(--hmi-lcd-mu); font-size: 11px; } .hnum b { font-size: 20px; } .hnum i { position: absolute; right: 8px; bottom: 6px; color: var(--hmi-lcd-mu); font-style: normal; font-size: 11px; }
.hnum small .iu { position: static; margin-left: 6px; }
.hnum input { height: 24px; border: 1px solid var(--hmi-lcd-mu); border-radius: 3px; background: transparent; color: var(--hmi-lcd-tx); padding: 0 6px; }
.hbar { display: flex; flex-direction: column; align-items: center; height: 100%; gap: 3px; }
.hbar small { font-size: 11px; color: var(--hmi-mu); } .hbar b i { font-style: normal; font-size: 10px; color: var(--hmi-mu); }
.bt { position: relative; flex: 1; width: 26px; background: var(--hmi-card); border: 1px solid var(--hmi-ln); border-radius: 3px; overflow: hidden; }
.bf { position: absolute; left: 0; right: 0; bottom: 0; }
.htr { display: flex; flex-direction: column; height: 100%; background: var(--hmi-card); border: 1px solid var(--hmi-ln); border-radius: 6px; overflow: hidden; }
.trh { display: flex; gap: 8px; align-items: center; height: 22px; padding: 0 8px; font-size: 11px; border-bottom: 1px solid var(--hmi-ln); }
.trs { flex: 1; width: 100%; background: repeating-linear-gradient(0deg, transparent 0 24px, var(--hmi-ln) 24px 25px); }
.hal { display: flex; flex-direction: column; height: 100%; background: var(--hmi-card); border: 1px solid var(--hmi-ln); border-radius: 6px; overflow: hidden; }
.alh { display: flex; align-items: center; gap: 8px; height: 22px; padding: 0 8px; font-size: 11px; border-bottom: 1px solid var(--hmi-ln); }
.alb { flex: 1; overflow: auto; }
.alb table { width: 100%; border-collapse: collapse; font-size: 11.5px; }
.alb th { position: sticky; top: 0; background: var(--hmi-panel); text-align: left; font-weight: 600; padding: 3px 6px; border-bottom: 1px solid var(--hmi-ln); }
.alb td { padding: 3px 6px; border-bottom: 1px solid var(--hmi-ln); white-space: nowrap; }
.alb td.none { text-align: center; padding: 14px; }
.alb tr.c-alarm.s-in td { background: #fde2e2; color: #9b1c1c; font-weight: 600; }
.alb tr.c-alarm.s-out td { background: #fff4e5; color: #92400e; }
.alb tr.c-alarm.s-in_ack td { background: #fdecec; color: #9b1c1c; }
.alb tr.c-warning td { background: #fef9c3; color: #854d0e; }
.alf { display: flex; justify-content: flex-end; padding: 4px 6px; border-top: 1px solid var(--hmi-ln); }
.htext { height: 100%; display: flex; align-items: center; font-weight: 600; }
.hrect { height: 100%; border: 2px solid; border-radius: 8px; } .hrect small { position: relative; top: -10px; left: 10px; background: var(--hmi-panel); padding: 0 6px; color: var(--hmi-mu); }
.empty { position: absolute; inset: 0; display: flex; align-items: center; justify-content: center; color: var(--hmi-mu); }
.props { width: 230px; flex: none; border-left: 1px solid var(--ld-ln); padding: 8px 10px; overflow: auto; background: var(--ld-card); display: flex; flex-direction: column; gap: 4px; }
.src { background: var(--ld-info-bg); }
.alm { background: #fde2e2; color: #9b1c1c; display: inline-flex; align-items: center; gap: 3px; }
.opt-i { margin-left: 10px; color: var(--ld-mu); font-size: 11.5px; }
.props label { color: var(--ld-mu); font-size: 11.5px; margin-top: 6px; }
.row { display: flex; gap: 4px; } .small { font-size: 11.5px; } .pad { padding: 16px; } .grow { flex: 1; }
</style>
