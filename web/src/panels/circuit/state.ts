// Circuit panel state: which control cell / circuit part is shown, the netlist view, live state polling, the event log,
// and the calls of the circuit HTTP API (vfactory/circuit/api.py; contract in plan7/E-contract.md).
import { $t } from '../../i18n';
import { computed, markRaw, reactive, watch } from 'vue';
import { del, get, P, post, session } from '../../api';
import { blocksById, ed, openFloat } from '../../editor/store';
import { cellBlocks, cs } from '../cell/state';

export const ck = reactive<any>({
  bid: '', comp: '', data: null as any, st: null as any, err: '', loading: false,
  events: [] as any[], eseq: 0, faults: null as any, check: null as any,
  picked: '',      // the last device / wire / terminal clicked on the drawing (a circuit work order offers it as the fault point)
});

/** Multimeter: knob position, probes (a red, b black), which probe the next terminal click places, last reading, device held while measuring. */
export const meter = reactive<any>({ mode: 'acv', a: '', b: '', armed: 'a', res: null as any, err: '', hold: '', busy: false });

export const STAFF = ['teacher', 'engineer', 'admin', 'orgadmin'];
export const isStaff = () => STAFF.includes(session.user?.role);

const compsOf = (b: any) => (b?.params?.cell?.components || []).filter((c: any) => c.type === 'circuit');
/** Control cells of the factory that hold at least one circuit part. */
export const circuitCells = computed(() => cellBlocks.value.filter((b: any) => compsOf(b).length));
export const circuitComps = computed(() => compsOf(blocksById.value[ck.bid]));
/** Cells with a relay circuit of their own (not only the PLC I/O wiring diagram, params.io_link): students get the circuit window opened. */
const ownCircuitCells = computed(() => circuitCells.value.filter((b: any) => compsOf(b).some((c: any) => !c.params?.io_link)));

/** Follow the cell selected in the Workbench / cell editor; else the first cell with a circuit. */
export function follow() {
  const list = circuitCells.value;
  const has = (id: string) => list.some((b: any) => b.id === id);
  const hit = [...(ed.sel || []), cs.bid].find((id: string) => id && has(id));
  if (hit && hit !== ck.bid) pick(hit, '');
  if (ck.bid && !has(ck.bid)) pick('', '');
  if (!ck.bid && list.length) pick(list[0].id, '');
}

export function pick(bid: string, comp: string) {
  if (bid === ck.bid && comp === ck.comp) return;
  ck.bid = bid; ck.comp = comp; ck.data = null; ck.st = null; ck.err = ''; ck.events = []; ck.eseq = 0; ck.faults = null; ck.check = null; ck.picked = '';
  meterBlank(); meter.a = ''; meter.b = ''; meter.armed = 'a'; meter.hold = '';
}

const base = (pid: string) => P(pid) + `/cells/${encodeURIComponent(ck.bid)}/circuit`;
const q = () => (ck.comp ? `?comp=${encodeURIComponent(ck.comp)}` : '');
const body = (b: any = {}) => ({ ...b, comp: ck.comp || undefined });

export async function load(pid: string) {
  if (!ck.bid) return;
  ck.loading = true;
  try {
    const r = await get(base(pid) + q(), true);
    ck.data = r; ck.comp = r.comp; ck.st = r.state; ck.err = '';
    ck.events = []; ck.eseq = 0;
    await pollEvents(pid);
  } catch (e: any) {
    ck.err = e?.message || String(e); ck.data = null; ck.st = null;
  } finally { ck.loading = false; }
}

export async function poll(pid: string) {
  if (!ck.bid || !ck.data) return;
  try {
    ck.st = await get(base(pid) + '/state' + q(), true);
    if ((ck.st?.seq || 0) !== ck.eseq) await pollEvents(pid);
  } catch { /* the cell may be rebuilding */ }
}

export async function pollEvents(pid: string) {
  try {
    const r = await get(base(pid) + `/events?since=${ck.eseq}&limit=300` + (ck.comp ? `&comp=${encodeURIComponent(ck.comp)}` : ''), true);
    if (r.events?.length) ck.events = [...ck.events, ...r.events].slice(-400);
    ck.eseq = r.seq || ck.eseq;
  } catch { /* */ }
}

const setSt = (r: any) => { if (r?.state) ck.st = r.state; return r; };
export const operate = (pid: string, dev: string, action: string, value: any = null, hold: any = null) =>
  post(base(pid) + '/operate', body({ dev, action, value, hold })).then(setSt);
export const measure = (pid: string, a: string, b: string, mode: string) => post(base(pid) + '/measure', body({ a, b, mode }));
export const power = (pid: string, on: boolean) => post(base(pid) + '/power', body({ on })).then(setSt);
export const lockout = (pid: string, on: boolean, tag: string) => post(base(pid) + '/lockout', body({ on, tag })).then(setSt);
export const cabinet = (pid: string, open: boolean) => post(base(pid) + '/cabinet', body({ open }));
export const repair = (pid: string, target: string, action: string) => post(base(pid) + '/repair', body({ target, action }));
export const addWire = (pid: string, a: string, b: string, no?: string) => post(base(pid) + '/wires', body({ from: a, to: b, no: no || undefined }));
export const delWire = (pid: string, wid: string) => del(base(pid) + `/wires/${encodeURIComponent(wid)}` + q());
export const checkWiring = (pid: string) => post(base(pid) + '/check', body({ tests: true }));
export const resetCircuit = (pid: string, wiring = false) => post(base(pid) + '/reset', body({ wiring })).then(setSt);
/** 7.0 S11: fetch a working multimeter from the tool store (the one in hand failed its check on the test socket). */
export const swapMeter = (pid: string) => post(base(pid) + '/meter', body({ swap: true })).then(setSt);
export async function loadFaults(pid: string) { ck.faults = await get(base(pid) + '/faults' + q(), true).catch(() => null); return ck.faults; }
export const addFault = (pid: string, f: any) => post(base(pid) + '/faults', body(f));
export const clearFault = (pid: string, id = '') => del(base(pid) + '/faults' + (id ? `?id=${encodeURIComponent(id)}` : '?') + (ck.comp ? `${id ? '&' : ''}comp=${encodeURIComponent(ck.comp)}` : ''));
export const setFlags = (pid: string, f: any) => post(base(pid) + '/flags', body(f));
/** PLC I/O wiring diagram of a control cell on / off (staff): the server rebuilds the cell; the cell definition comes back. */
export const ioLayer = (pid: string, bid: string, on: boolean, style: string) => post(P(pid) + `/cells/${encodeURIComponent(bid)}/circuit/io_layer`, { on, style });

// ---------------- multimeter ----------------
/** A terminal clicked with the meter: first the red probe, then the black one (which measures). */
export async function meterTerm(pid: string, ref: string) {
  if (meter.armed === 'b' && meter.a && ref !== meter.a) {
    meter.b = ref; meter.armed = 'a';
    await meterRead(pid);
  } else {
    meterBlank(); meter.a = ref; meter.b = ''; meter.armed = 'b';
  }
}
let asked = 0;                                   // number of the newest reading asked for
let last: Promise<void> = Promise.resolve();
/** Nothing on the display; a reading still on its way (of the probes / the range before) is dropped when it arrives. */
export function meterBlank() { asked++; meter.busy = false; meter.res = null; meter.err = ''; }
/** Devices that can be held operated while measuring (push buttons, hand-operated position switches). */
export function holdable(nl: any) {
  return (nl?.components || []).filter((c: any) => (c.type === 'button' && c.params?.kind !== 'estop') || (c.type === 'limit' && (c.ops || []).includes('actuate')));
}
/** Read the meter. Readings run one after another (a held button is released before the next one); only the newest one is shown. */
export function meterRead(pid: string) {
  if (!meter.a || !meter.b) return;
  const n = ++asked;
  meter.busy = true; meter.err = '';
  last = last.then(() => (n === asked ? read1(pid, n) : undefined));
  return last;
}
async function read1(pid: string, n: number) {
  const hd = meter.hold ? (ck.data?.netlist?.components || []).find((c: any) => c.id === meter.hold) : null;
  const on = hd?.type === 'limit' ? 'actuate' : 'press';
  try {
    if (hd) await operate(pid, hd.id, on);
    const r = await measure(pid, meter.a, meter.b, meter.mode);
    if (n === asked) meter.res = r;
  } catch (e: any) {
    if (n === asked) { meter.err = e?.message || String(e); meter.res = null; }
  } finally {
    if (hd) await operate(pid, hd.id, 'release').catch(() => null);
    if (n === asked) meter.busy = false;
  }
}

// ---------------- texts ----------------
const OPS: Record<string, string> = {
  press: 'opPress', release: 'opRelease', on: 'opOn', off: 'opOff', toggle: 'opToggle', select: 'opSelect', reset: 'opReset', push: 'opPush',
  release_push: 'opReleasePush', actuate: 'opActuate', plug: 'opPlug', unplug: 'opUnplug', next: 'opNext', prev: 'opPrev', open: 'opOpen', close: 'opClose',
};
export const opLabel = (a: string) => (OPS[a] ? $t('circuit.' + OPS[a]) : a);
export const modeLabel = (m: string) => ({ acv: $t('circuit.modeAcv'), dcv: $t('circuit.modeDcv'), ohm: $t('circuit.modeOhm'), cont: $t('circuit.modeCont') } as any)[m] || m;
export const repairLabel = (a: string) => ck.data?.labels?.repairs?.[a] || a;
export const faultLabel = (k: string) => ck.data?.labels?.faults?.[k] || k;

/** A power source's name (7.0 S11: a circuit fed from several sources, e.g. a control circuit on a UPS), from the translated netlist. */
export function srcName(id: string): string {
  const c = (ck.data?.netlist?.components || []).find((x: any) => (x.params?.source || 'main') === id && x.params?.source_label);
  return c?.params?.source_label || id;
}
const srcOf = (e: any) => (e.source ? $t('circuit.srcSuffix', [srcName(e.source)]) : '');

/** One line of the event log. */
export function evText(e: any): string {
  switch (e.kind) {
    case 'operate': return $t('circuit.evOperate', [e.dev, opLabel(e.action) + (e.value !== undefined && e.value !== null ? ' ' + e.value : '')]);
    case 'measure': return $t('circuit.evMeasure', [modeLabel(e.mode), e.a, e.b, e.display ?? '']) + (e.beep ? ' ' + $t('circuit.beep') : '');
    case 'power': return (e.on ? $t('circuit.evPowerOn') : $t('circuit.evPowerOff')) + srcOf(e);
    case 'lockout': return $t('circuit.evLockout', [e.tag || '']) + srcOf(e);
    case 'unlock': return (e.by_owner ? $t('circuit.evUnlockBy', [e.tag || '']) : $t('circuit.evUnlock')) + srcOf(e);
    case 'contact': return $t('circuit.evContact', [e.owner || '']) + srcOf(e);
    case 'meter_swap': return $t('circuit.evMeterSwap');
    case 'hand_turn': return $t('circuit.evHandTurn', [e.dev, e.result === 'stiff' ? $t('circuit.shaftStiff') : $t('circuit.shaftFree')]);
    case 'cabinet': return e.open ? $t('circuit.evCabinetOpen') : $t('circuit.evCabinetClose');
    case 'repair': return $t('circuit.evRepair', [e.target, repairLabel(e.action)]) + ' \u2014 ' + (e.fixed?.length ? $t('circuit.evRepairFixed') : $t('circuit.evRepairNothing'));
    case 'wire_add': return $t('circuit.evWireAdd', [e.a, e.b]) + (e.no ? ` (${e.no})` : '');
    case 'wire_remove': return $t('circuit.evWireRemove', [e.a, e.b]);
    case 'wiring_check': return $t('circuit.evCheck', [e.ok ? $t('circuit.checkOk') : $t('circuit.checkNotOk', [e.missing ?? 0, e.extra ?? 0])]);
    case 'reset': return e.wiring ? $t('circuit.evResetWiring') : $t('circuit.evReset');
    case 'fault_inject': return $t('circuit.evFaultInject', [faultLabel(e.fault), e.target]);
    case 'fault_clear': return $t('circuit.evFaultClear');
    case 'fault_fixed': return $t('circuit.evFaultFixed', [faultLabel(e.fault), e.target]);
    case 'trip': return $t('circuit.evTrip', [e.dev, e.i ?? '']);
    case 'fuse_blown': return $t('circuit.evFuse', [e.dev, e.pole || '', e.i ?? '']);
    case 'flags': return $t('circuit.evFlags', [e.energised ? $t('circuit.on') : $t('circuit.off')]);
    case 'safety': return safetyText(e);
    default: return e.kind;
  }
}
export function safetyText(e: any): string {
  switch (e.code) {
    case 'ohm_live': return $t('circuit.sfOhmLive', [e.a, e.b]);
    case 'live_repair': return $t('circuit.sfLiveRepair', [e.target]);
    case 'power_on_locked': return $t('circuit.sfPowerOnLocked', [e.tag || '']);
    case 'bypass': return $t('circuit.sfBypass', [e.dev, e.contact]);
    case 'plc_input_ac': return $t('circuit.sfPlcInputAc', [e.dev, e.t]);
    case 'short_circuit': return $t('circuit.sfShort', [e.dev, e.i ?? '']);
    case 'axis_end': return $t('circuit.sfAxisEnd', [e.mech, e.end]);
    case 'other_tag': return $t('circuit.sfOtherTag', [e.owner || '']);
    default: return e.code;
  }
}

// ---------------- students entering a sandbox with a circuit: open the circuit window ----------------
const shown = new Set<string>();
export function openCircuit(force = false) {
  if (!ed.pid || !circuitCells.value.length) return;
  if (!force && shown.has(ed.pid)) return;
  shown.add(ed.pid);
  import('./CircuitPanel.vue').then((m) => {
    // beside the left panel, so the task / work-order panel stays usable while measuring on the drawing
    const place = () => {
      const left = document.querySelector('.ed-left')?.getBoundingClientRect().right || 0;
      const x = Math.max(40, Math.min(Math.round(left) + 8, innerWidth - 700));
      return { x, w: Math.max(640, Math.min(1240, innerWidth - x - 20)) };
    };
    let at = place();
    openFloat({ id: 'circuit-float', title: $t('circuit.title'), icon: 'Lightning', component: markRaw(m.default), size: [at.w, Math.min(780, innerHeight - 120)] }, { wide: true });
    const win = () => (ed.floats || []).find((x: any) => x.id === 'circuit-float');
    const w = win();
    if (w) { w.x = at.x; w.y = 80; }
    // the left panel may still be getting its width (the task panel is wider than the object tree): follow it until it settles, unless the window was moved
    for (const ms of [200, 600, 1500, 3000, 6000]) setTimeout(() => {
      const q = win(), n = place();
      if (!q || q.x !== at.x || q.w !== at.w || n.x === at.x) return;
      q.x = n.x; q.w = n.w; at = n;
    }, ms);
  });
}
watch(() => [ed.pid, ownCircuitCells.value.length, session.user?.role], () => {
  if (session.user?.role === 'student' && String(ed.pid || '').startsWith('sb-') && ownCircuitCells.value.length) openCircuit();
});
