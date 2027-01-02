// Data acquisition gateway: shared state of the window and the sidebar panel. The student's configuration (dq.work) is edited here, saved
// shortly after every change and taken over by the running gateway at once; live values, frames and displays are polled.
import { $t } from '../../i18n';
import { computed, markRaw, reactive, watch } from 'vue';
import { canEdit, get, P, post, put, session } from '../../api';
import { blocksById, ed, openFloat } from '../../editor/store';
import { cellBlocks, cs } from '../cell/state';

const gatewayOf = (b: any) => (b?.params?.cell?.components || []).find((c: any) => c.type === 'daq_gateway');
/** Control cells of the factory with an acquisition gateway. */
export const daqCells = computed(() => cellBlocks.value.filter(gatewayOf));

export const dq = reactive<any>({ pid: '', bid: '', data: null, work: { conns: [], points: [] }, st: null, frames: [], plat: null, err: '', saving: false, dirty: false,
  check: null, checking: false, stale: {} as Record<string, boolean>, sel: '', dev: '' });
export const readOnly = computed(() => !canEdit() || String(dq.pid).startsWith('sb-review-'));
const base = () => P(dq.pid) + `/cells/${encodeURIComponent(dq.bid)}/daq`;
const copy = (x: any) => JSON.parse(JSON.stringify(x));

// ---------------- loading and polling ----------------
let users = 0, timer: any = null, rev: any = null, seq = 0, edits = 0;
const seen = () => ({ since: seq, rows: dq.plat?.n || 0 });
function takeState(s: any) {
  dq.st = s;
  if (s.seq < seq) dq.frames = [];                       // the gateway was restarted
  if (s.frames?.length) dq.frames = [...dq.frames.filter((f: any) => f.n < s.frames[0].n), ...s.frames].slice(-160);
  seq = s.seq;
  const x = s.plat, old = x && dq.plat && x.n >= dq.plat.n ? dq.plat.rows : [];        // what the platform has received, new messages only
  dq.plat = x ? { ...x, rows: [...old.filter((r: any) => !x.rows.length || r.n < x.rows[0].n), ...x.rows].slice(-400) } : null;
}
export async function load() {
  if (!dq.bid || !dq.pid) return;
  const at = edits;
  try {
    const d = await get(base(), true);
    dq.data = d; dq.err = '';
    if (at === edits) { dq.work = copy(d.work); rev = d.state.rev; }
    seq = 0; dq.frames = []; dq.plat = null;
    takeState(d.state);
    if (!d.devices.some((x: any) => x.id === dq.dev) && !(d.platform && dq.dev === PLAT)) dq.dev = d.devices[0]?.id || '';
  } catch (e: any) { dq.err = e?.message || String(e); }
}
async function tick() {
  if (!document.hidden && dq.data && !dq.saving) {
    try {
      const k = seen(), s = await get(base() + `/state?since=${k.since}&rows=${k.rows}`, true);
      dq.err = '';
      takeState(s);
      // edited somewhere else (a teacher who took over, the other window, "start over"): take that configuration
      if (s.rev !== rev && !dq.dirty && !dq.saving) await load();
    } catch (e: any) { dq.err = e?.message || String(e); }
  }
  if (users) timer = setTimeout(tick, 500);
}
export function attach(pid: string) {
  if (dq.pid !== pid) { Object.assign(dq, { pid, bid: '', data: null, work: { conns: [], points: [] }, st: null, frames: [], plat: null, check: null, sel: '', dev: '', err: '' }); rev = null; }
  if (!users++) timer = setTimeout(tick, 500);
  follow();
}
export function detach() { if (!--users) clearTimeout(timer); }

/** Follow the cell selected in the Workbench / cell editor; else the first cell with a gateway. */
function follow() {
  if (!dq.pid || dq.pid !== ed.pid) return;
  const has = (id: string) => daqCells.value.some((b: any) => b.id === id);
  const hit = [...(ed.sel || []), cs.bid].find((id: string) => id && has(id)) || (has(dq.bid) ? dq.bid : daqCells.value[0]?.id || '');
  if (hit !== dq.bid) { dq.bid = hit; dq.data = null; dq.check = null; if (hit) load(); } else if (hit && !dq.data) load();
}
watch(() => [ed.pid, daqCells.value.map((b: any) => b.id).join(), (ed.sel || []).join(), cs.bid], follow);

// ---------------- editing ----------------
let saveT: any = null;
/** Something was edited: save shortly after. what: the point or connection it was, so its last check result is marked as old. */
export function touch(what?: any) {
  edits++; dq.dirty = true;
  if (dq.check) for (const p of dq.work.points) if (!what || p === what || p.conn === what.id) dq.stale[p.name] = true;
  clearTimeout(saveT);
  saveT = setTimeout(save, 300);
}
async function save() {
  const at = edits;
  dq.saving = true;
  try {
    const r = await put(base() + '/work', { ...copy(dq.work), ...seen() });
    rev = r.state.rev;
    if (at === edits) { dq.work = copy(r.work); dq.dirty = false; }
    const c = gatewayOf(blocksById.value[dq.bid]);        // keep the editor's copy in step: a later draft save must not undo it
    if (c) (c.params ||= {}).work = r.work;
    takeState(r.state);
  } catch { /* already notified */ } finally { dq.saving = false; }
  if (at !== edits) { clearTimeout(saveT); saveT = setTimeout(save, 200); }
}
const freeId = (list: any[], ch: string) => { let i = 1; while (list.some((x) => x.id === ch + i)) i++; return ch + i; };
export const device = (id: string) => dq.data?.devices.find((d: any) => d.id === id);
export const connOf = (id: string) => dq.work.conns.find((c: any) => c.id === id);
/** The settings a protocol needs, with its usual port; what the connection already has stays. */
const START: Record<string, any> = {
  modbus_tcp: { host: '', port: 502 }, modbus_rtu: { com: 'COM1', baud: 9600, parity: 'N', stop: 1 },
  opcua: { host: '', port: 4840, user: '', password: '', mode: 'sub' }, mqtt: { host: '', port: 1883, user: '', password: '', client: 'gateway-01' },
};
export const PROTOS = Object.keys(START);
export const protoName = (v: string) => ({ modbus_tcp: $t('daq.tcp'), modbus_rtu: $t('daq.rtu'), opcua: 'OPC UA', mqtt: 'MQTT' } as Record<string, string>)[v] || v;
export function setProto(c: any, v: string) {
  const usual = PROTOS.some((k) => START[k].port === c.port);           // a port nobody changed follows the protocol
  c.proto = v;
  for (const [k, x] of Object.entries(START[v])) if (c[k] === undefined || (k === 'port' && usual)) c[k] = x;
}
/** The connection of a device: the one with its name, else (renamed) the one with its address; MQTT devices share the connection to their server. */
export const connFor = (d: any) => {
  const cs_ = dq.work.conns, low = (x: any) => String(x || '').trim().toLowerCase(), n = d?.net || {};
  if (!d) return undefined;
  if (d.proto === 'mqtt') return cs_.find((c: any) => c.proto === 'mqtt');
  return cs_.find((c: any) => low(c.name) === low(d.label)) || cs_.find((c: any) => c.proto === d.proto && c.proto !== 'modbus_rtu' && c.host === n.ip && c.port === n.port);
};
/** A connection for a device: the name and the protocol are filled in; address and settings are the student's work. */
export function addConn(d?: any) {
  const id = freeId(dq.work.conns, 'C'), proto = d?.proto || 'modbus_tcp';
  const c: any = { id, name: proto === 'mqtt' ? $t('daq.mqttServer') : d?.label || '', unit: 1, timeout_ms: 1000 };
  setProto(c, proto);
  dq.work.conns.push(c);
  dq.sel = id;
  touch(c);
}
/** A point: name, unit and interval come from the task list, where its value comes from is the student's work. */
export function addPoint(t?: any) {
  const id = freeId(dq.work.points, 'P');
  const cs_ = dq.work.conns, d = t && device(t.dev), near = connFor(d);
  const p = { id, conn: near?.id || (cs_.length === 1 ? cs_[0].id : ''), name: t?.name || '', area: 'HR', addr: 0, dtype: 'uint16', order: 'ABCD', bit: 0, scale: 1, offset: 0,
    unit: t?.unit || '', period_ms: d?.proto === 'mqtt' ? t.period_ms : 1000, node: '', topic: '', path: '' };      // an MQTT device sends when it wants to
  dq.work.points.push(p);
  dq.sel = id;
  if (t?.dev) dq.dev = t.dev;
  touch(dq.work.points[dq.work.points.length - 1]);
}
export function remove(kind: 'conns' | 'points', id: string) {
  dq.work[kind] = dq.work[kind].filter((x: any) => x.id !== id);
  if (dq.sel === id) dq.sel = '';
  touch({ id });
}
/** Wait until the last edit has reached the gateway (a few seconds at most: a save that failed has already been reported). */
async function settled() { for (let i = 0; i < 40 && (dq.dirty || dq.saving); i++) await new Promise((r) => setTimeout(r, 120)); }
export async function check() {
  dq.checking = true;
  try {
    await settled();
    dq.check = await post(base() + '/check'); dq.stale = {};
  } catch { /* already notified */ } finally { dq.checking = false; }
}
/** Read a range of registers to look at it (once a second); null: stop. */
export async function look(x: any) { try { if (x) await settled(); takeState(await post(base() + '/look', { ...(x || {}), ...seen() })); } catch { /* already notified */ } }
/** Which station numbers answer on the serial port of a connection: [{unit, state: ok | mixed}]. */
export async function scan(conn: string): Promise<any[]> { await settled(); return (await post(base() + '/scan', { conn })).found; }
/** Work done at a device in a troubleshooting task (power, station number, …). It is part of what is handed in. */
export const siteOf = (d: any, x: any) => dq.work.site?.[d.id]?.[x.key] ?? x.value ?? 0;
export function setSite(d: any, x: any, v: number) { const s = (dq.work.site ||= {}); s[d.id] = { ...s[d.id], [x.key]: v }; touch(); }
export async function operate(dev: string, op: string) { try { takeState(await post(base() + '/operate', { dev, op, ...seen() })); } catch { /* already notified */ } }

// ---------------- upload to a platform ----------------
/** Stands for the platform where a connection or device id is expected. */
export const UP = 'UP', PLAT = 'PLAT';
/** Open the upload settings; the first time they start with what a new gateway comes with. */
export function openUp() {
  if (!dq.work.up && !readOnly.value) { dq.work.up = { host: '', port: 1883, client: '', user: '', password: '', topic: '', every_s: 10, qos: 0, ts: 's', cache: 0 }; touch({ id: UP }); }
  dq.sel = dq.sel === UP ? '' : UP;
  if (dq.sel) dq.dev = PLAT;
}
/** Cut or connect the line to the outside. */
export async function wan(on: boolean) { try { takeState(await post(base() + '/wan', { on, ...seen() })); } catch { /* already notified */ } }

/** The point whose settings are open, if its data has names (OPC UA, MQTT): a click in the address space or in a message fills it in. */
export const target = computed(() => { const p = dq.work.points.find((x: any) => x.id === dq.sel); return p && !readOnly.value ? { p, proto: connOf(p.conn)?.proto } : null; });
export function fill(x: any) { if (target.value) { Object.assign(target.value.p, x); touch(target.value.p); } }
export const pathKey = (s: any) => String(s ?? '').trim().replace(/^\$\.?/, '').split(/[.[\]]+/).filter(Boolean).join('.');

// ---------------- registers and numbers ----------------
export const AREAS = [{ v: 'CO', fc: '01' }, { v: 'DI', fc: '02' }, { v: 'HR', fc: '03' }, { v: 'IR', fc: '04' }];
export const areaName = (v: string) => $t('daq.area' + v);
export const DTYPES = ['uint16', 'int16', 'uint32', 'int32', 'float32', 'float64', 'bit'];
export const dtypeName = (v: string) => $t(`daq.t_${v}`);
export const regs = (t: string) => (t === 'float64' ? 4 : /32$/.test(t) ? 2 : 1);
export const isBits = (area: string) => area === 'CO' || area === 'DI';
/** A register address as typed: decimal or 0x… hexadecimal. null: not an address. */
export function parseAddr(s: any): number | null {
  const x = String(s ?? '').trim();
  const n = /^0x[0-9a-f]{1,4}$/i.test(x) ? parseInt(x, 16) : /^\d{1,5}$/.test(x) ? Number(x) : NaN;
  return n >= 0 && n <= 65535 ? n : null;
}
/** A number for people: no floating-point tails, very large and very small ones with an exponent. */
export function num(v: any): string {
  if (typeof v !== 'number' || !isFinite(v)) return '—';
  const a = Math.abs(v);
  if (a && (a >= 1e9 || a < 1e-4)) return v.toExponential(3);
  return String(+v.toFixed(a >= 1000 ? 3 : 4));
}

// ---------------- students entering a sandbox with a gateway: open the window ----------------
const shown = new Set<string>();
export function openDaq(force = false) {
  if (!ed.pid || !daqCells.value.length) return;
  if (!force && shown.has(ed.pid)) return;
  shown.add(ed.pid);
  import('./DaqPanel.vue').then((m) => {
    // beside the left panel, so the task text stays readable next to it
    const place = () => {
      const left = document.querySelector('.ed-left')?.getBoundingClientRect().right || 0;
      const x = Math.max(40, Math.min(Math.round(left) + 8, innerWidth - 700));
      return { x, w: Math.max(640, Math.min(1240, innerWidth - x - 20)) };
    };
    let at = place();
    openFloat({ id: 'daq-float', title: $t('daq.title'), icon: 'Collection', component: markRaw(m.default), size: [at.w, Math.min(780, innerHeight - 110)] });
    const win = () => (ed.floats || []).find((x: any) => x.id === 'daq-float');
    const w = win();
    if (w) { w.x = at.x; w.y = 76; }
    for (const ms of [200, 600, 1500, 3000, 6000]) setTimeout(() => {      // the left panel may still be getting its width: follow it, unless the window was moved
      const q = win(), n = place();
      if (!q || q.x !== at.x || q.w !== at.w || n.x === at.x) return;
      q.x = n.x; q.w = n.w; at = n;
    }, ms);
  });
}
watch(() => [ed.pid, daqCells.value.length, session.user?.role], () => {
  if (session.user?.role === 'student' && String(ed.pid || '').startsWith('sb-') && daqCells.value.length) openDaq();
});
