// 7.0 project session: one PLC's multi-block project (OB / FB / FC / DB / UDT / tags / device; see docs/plc-projects.md).
// The open blocks are edited through block adapters that look like a 6.0 Sess (session.ts), so LadderEditor / StEditor work unchanged:
// adapter.s.program is the project's block object itself (lang LD / ST while editing; the kernel accepts LD / ST as LAD / SCL).
import { $t } from '../i18n';
import { ElMessage } from 'element-plus';
import { computed, reactive } from 'vue';
import { plcApi } from './plcApi';
import { blockIfaces } from './ld';
import { normalize } from './session';

const clone = (x: any) => JSON.parse(JSON.stringify(x));
const up = (x: any) => String(x || '').toUpperCase();
export const SECTIONS = ['VAR_INPUT', 'VAR_OUTPUT', 'VAR_IN_OUT', 'VAR', 'VAR_TEMP', 'VAR_CONSTANT'];
/** Standard FB members shown in autocomplete and watch tables. */
const FB_MEMBERS: Record<string, string[]> = { TON: ['Q', 'ET', 'IN', 'PT'], TOF: ['Q', 'ET', 'IN', 'PT'], TP: ['Q', 'ET', 'IN', 'PT'], TONR: ['Q', 'ET', 'IN', 'R', 'PT'],
  CTU: ['Q', 'CV', 'PV'], CTD: ['Q', 'CV', 'PV'], CTUD: ['QU', 'QD', 'CV', 'PV'], R_TRIG: ['Q'], F_TRIG: ['Q'] };

/** Project from the server → editing form: blocks LD / ST (normalized like a 6.0 program), all lists present. */
export function normalizeProject(p: any) {
  p = clone(p || {});
  p.format ||= 'vf-plc-project'; p.version ||= 1;
  p.dialect ||= 'iec';
  p.tags ||= []; p.udts ||= []; p.dbs ||= []; p.force ||= [];
  p.watch = p.watch?.length ? p.watch : [{ name: $t('plcProject.watchTable1'), rows: [] }];
  p.blocks = (p.blocks || []).map((b: any) => {
    const lang = ['LAD', 'LD'].includes(up(b.lang)) ? 'LD' : 'ST';
    const n = normalize({ ...b, lang });
    if (lang === 'LD') n.source.rungs.forEach((r: any) => { r.title ??= ''; });
    return n;
  });
  if (!p.blocks.some((b: any) => b.kind === 'OB' && Number(b.number) === 1))
    p.blocks.unshift(normalize({ name: 'Main', kind: 'OB', number: 1, lang: 'LD', vars: [], source: { rungs: [] } }));
  return p;
}

export type Proj = ReturnType<typeof makeProj>;
const cache = new Map<string, Proj>();
export function useProject(pid: string, bid: string): Proj {
  const k = pid + '/' + bid;
  let p = cache.get(k);
  if (!p) { p = makeProj(pid, bid); cache.set(k, p); }
  return p;
}

function makeProj(pid: string, bid: string) {
  const s = reactive({
    pid, bid, loaded: false, loading: false, project: null as any, saved: '', io: [] as any[], cell: null as any, mode: 'internal', legacy: true, hw: null as any,
    projectHash: '', onlineHash: '' as string | null, same: true, compile: null as any, errors: [] as any[], warnings: [] as any[],
    online: null as any, monBlock: '', instance: '', monitor: true, busy: '', undo: [] as string[], redo: [] as string[], rev: 0,
    tabs: [] as string[], active: '', diag: [] as any[], diagSeq: -1, pollErr: '', lastPoll: 0,
  });
  let timer: any = null;
  let users = 0;
  const adapters = new Map<string, any>();

  const ob1 = () => s.project?.blocks.find((b: any) => b.kind === 'OB' && Number(b.number) === 1);
  const ob1Name = () => ob1()?.name || 'Main';
  const blockOf = (name: string) => s.project?.blocks.find((b: any) => b.name === name);
  const dbOf = (name: string) => s.project?.dbs.find((d: any) => d.name === name);
  /** The compile result's interface of a block (SCL VAR sections are merged there), else the block's own rows. */
  function ifaceRows(b: any): any[] {
    const c = s.compile?.blocks?.[b.name]?.interface;
    return Array.isArray(c) && c.length ? c : b.vars || [];
  }
  function updateIfaces() {
    blockIfaces.clear();
    for (const b of s.project?.blocks || []) {
      const rows = ifaceRows(b);
      const sec = (x: string) => rows.filter((v: any) => (v.section || 'VAR') === x).map((v: any) => v.name);
      blockIfaces.set(b.name, { kind: b.kind, ins: sec('VAR_INPUT'), outs: sec('VAR_OUTPUT'), inouts: sec('VAR_IN_OUT'), ret: b.kind === 'FC' ? b.ret || 'Void' : undefined });
    }
  }
  function uniqueName(base: string, taken: string[]) {
    const t = new Set(taken.map(up));
    if (!t.has(up(base))) return base;
    let i = 1;
    while (t.has(up(base + '_' + i))) i++;
    return base + '_' + i;
  }
  const allNames = () => [...(s.project?.blocks || []).map((b: any) => b.name), ...(s.project?.dbs || []).map((d: any) => d.name), ...(s.project?.udts || []).map((u: any) => u.name)];
  const nextNumber = (list: any[], kind?: string) => Math.max(0, ...list.filter((x: any) => !kind || x.kind === kind).map((x: any) => Number(x.number) || 0)) + 1;

  const api = {
    s,
    get dirty() { return !!s.project && JSON.stringify(s.project) !== s.saved; },
    get dialect() { return s.project?.dialect || 'iec'; },
    ob1Name,
    blockOf,
    dbOf,
    async load(force = false) {
      if (s.loaded && !force) return;
      s.loading = true;
      try {
        const r = await plcApi.project(pid, bid);
        s.project = normalizeProject(r.project);
        s.saved = JSON.stringify(s.project);
        s.io = r.io || []; s.cell = r.cell; s.mode = r.mode || 'internal'; s.legacy = !!r.legacy; s.hw = r.hw || null;
        s.projectHash = r.project_hash; s.onlineHash = r.online_hash; s.same = !!r.same;
        s.undo = []; s.redo = [];
        const keep = s.tabs.filter((k) => api.exists(k));
        s.tabs = keep.length ? keep : ['blk:' + ob1Name()];
        if (!s.tabs.includes(s.active)) s.active = s.tabs[0];
        s.loaded = true; s.rev++;
        updateIfaces();
      } finally { s.loading = false; }
    },
    exists(key: string) {
      const [k, n] = [key.split(':')[0], key.slice(key.indexOf(':') + 1)];
      if (k === 'blk') return !!blockOf(n);
      if (k === 'db') return !!dbOf(n);
      if (k === 'udt') return !!s.project?.udts.some((u: any) => u.name === n);
      if (k === 'watch') return !!s.project?.watch[Number(n)];
      return ['dev', 'tags', 'force', 'diag', 'hw'].includes(k);
    },
    open(key: string) {
      if (!s.tabs.includes(key)) s.tabs.push(key);
      s.active = key;
    },
    close(key: string) {
      const i = s.tabs.indexOf(key);
      if (i < 0) return;
      s.tabs.splice(i, 1);
      if (s.active === key) s.active = s.tabs[Math.max(0, i - 1)] || '';
    },
    snap() {
      s.undo.push(JSON.stringify(s.project));
      if (s.undo.length > 200) s.undo.shift();
      s.redo = [];
    },
    change(fn: (p: any) => void) {
      api.snap();
      fn(s.project);
      s.rev++;
      updateIfaces();
    },
    undoOne() {
      const x = s.undo.pop(); if (!x) return;
      s.redo.push(JSON.stringify(s.project)); s.project = JSON.parse(x); s.rev++; updateIfaces();
    },
    redoOne() {
      const x = s.redo.pop(); if (!x) return;
      s.undo.push(JSON.stringify(s.project)); s.project = JSON.parse(x); s.rev++; updateIfaces();
    },
    async save(quiet = false) {
      s.busy = 'save';
      try {
        const r = await plcApi.projectSave(pid, bid, s.project);
        s.saved = JSON.stringify(s.project); s.projectHash = r.project_hash;
        if (!quiet) ElMessage.success($t('common.saved'));
      } finally { s.busy = ''; }
    },
    applyCompile(r: any) {
      s.compile = r; s.errors = r.errors || []; s.warnings = r.warnings || [];
      // Write back LAD element ids the kernel filled in (not counted as an edit)
      if (r.project?.blocks && s.project) {
        const dirty = api.dirty;
        for (const nb of r.project.blocks) {
          const b = blockOf(nb.name);
          if (b && b.lang === 'LD' && nb.source && typeof nb.source === 'object' && nb.source.rungs?.length === b.source.rungs.length) b.source = normalize({ ...nb, lang: 'LD' }).source;
        }
        if (!dirty) s.saved = JSON.stringify(s.project);
      }
      updateIfaces();
    },
    clearCompile() { s.compile = null; s.errors = []; s.warnings = []; },
    async compile() {
      s.busy = 'compile';
      try {
        const r = await plcApi.projectCompile(pid, bid, s.project);
        api.applyCompile(r);
        if (r.ok) ElMessage.success(r.warnings?.length ? $t('plcSession.compilationSucceededWith0Warnings', [r.warnings.length]) : $t('plcSession.compilationSucceeded'));
        else ElMessage.error($t('plcSession.compilationFailed0Errors', [r.errors.length]));
        return r;
      } finally { s.busy = ''; }
    },
    async compileQuiet() {
      try { const r = await plcApi.projectCompile(pid, bid, s.project, true); api.applyCompile(r); return r; } catch { return null; }
    },
    /** Download preview: compile + per-block compare + hardware checks; changes nothing. */
    preview() { return plcApi.projectPreview(pid, bid, s.project); },
    async download(opts: { cold?: boolean; run?: boolean } = {}) {
      s.busy = 'download';
      try {
        const r = await plcApi.projectDownload(pid, bid, s.project, opts);
        api.applyCompile(r);
        if (!r.ok) { ElMessage.error($t('plcSession.compilationFailedNotDownloaded0', [r.errors?.length || 0])); return r; }
        s.saved = JSON.stringify(s.project); s.onlineHash = r.hash; s.projectHash = r.project_hash || r.hash; s.same = true;
        const tail = r.state === 'STOP' ? $t('plcSession.plcIsStoppedClickRun') : '';
        ElMessage.success((opts.cold ? $t('plcSession.downloadedColdStart') : r.kept?.length ? $t('plcSession.downloadedPreservingValuesFor0', [r.kept.length]) : $t('deliveryExport.downloaded')) + tail);
        await api.poll();
        return r;
      } finally { s.busy = ''; }
    },
    async act(body: any, quiet = false) {
      try {
        const r = await plcApi.action(pid, bid, body);
        api.poll();
        return r;
      } catch (e: any) { if (!quiet) throw e; }
    },
    /** Which call environment the online view shows: block name ('' = OB1) and FB instance. */
    monitorIn(block: string, instance = '') {
      const b = block === ob1Name() ? '' : block;
      if (s.monBlock === b && s.instance === instance) return;
      s.monBlock = b; s.instance = instance;
      api.poll();
    },
    watchExprs(): string[] {
      const out: string[] = [];
      for (const w of s.project?.watch || []) for (const r of w.rows || []) if (r.name && !out.includes(r.name)) out.push(r.name);
      return out.slice(0, 60);
    },
    async poll() {
      try {
        const r = await plcApi.onlineIn(pid, bid, { block: s.monBlock || undefined, instance: s.instance || undefined, watch: api.watchExprs() });
        s.online = r; s.lastPoll = Date.now(); s.pollErr = '';
        if (r.hash !== undefined) s.onlineHash = r.hash;
        if (r.diag_seq !== undefined && r.diag_seq !== s.diagSeq) api.loadDiag();
      } catch (e: any) { s.pollErr = e?.message || $t('plcSession.failedToReadOnlineValues'); }
    },
    async loadDiag() {
      try {
        const since = s.diag.length ? s.diag[s.diag.length - 1].id : 0;
        const r = await plcApi.diag(pid, bid, since);
        s.diagSeq = r.seq;
        if (r.events?.length) s.diag = [...s.diag, ...r.events].slice(-200);
      } catch { /* the online poll will retry */ }
    },
    use() {
      users++;
      if (!timer) {
        const tick = async () => {
          if (s.monitor && !document.hidden) await api.poll();
          timer = setTimeout(tick, s.online?.state === 'RUN' ? 300 : 700);
        };
        timer = setTimeout(tick, 50);
      }
      return () => {
        users--;
        if (users <= 0 && timer) { clearTimeout(timer); timer = null; }
      };
    },

    // ---------------------------------------------------------------- Structure edits
    addBlock(kind: 'OB' | 'FB' | 'FC', lang: 'LD' | 'ST', name: string, number?: number, extra: any = {}) {
      const nm = uniqueName(name || kind + '_1', allNames());
      const num = number || (kind === 'OB' ? 123 : nextNumber(s.project.blocks, kind));
      api.change((p) => p.blocks.push(normalize({ name: nm, kind, number: num, lang, vars: [], source: lang === 'LD' ? { rungs: [] } : '', ...extra })));
      return nm;
    },
    deleteBlock(name: string) {
      api.change((p) => {
        p.blocks = p.blocks.filter((b: any) => b.name !== name);
        p.dbs = p.dbs.filter((d: any) => !(d.kind === 'instance' && d.of === name));
      });
      api.close('blk:' + name);
    },
    renameBlock(old: string, nm: string) {
      if (!nm || allNames().some((x) => up(x) === up(nm))) return false;
      api.change((p) => {
        const b = p.blocks.find((x: any) => x.name === old); if (b) b.name = nm;
        for (const d of p.dbs) if (d.of === old) d.of = nm;
        const walk = (x: any) => { if (Array.isArray(x)) x.forEach(walk); else if (x?.par) x.par.forEach(walk); else if (x?.ser) walk(x.ser); else if (x?.t === 'CALL' && x.block === old) x.block = nm; };
        for (const blk of p.blocks) if (blk.lang === 'LD') blk.source.rungs.forEach((r: any) => walk(r.elements));
      });
      s.tabs = s.tabs.map((k) => (k === 'blk:' + old ? 'blk:' + nm : k));
      if (s.active === 'blk:' + old) s.active = 'blk:' + nm;
      api.renameAdapter(old, nm);
      return true;
    },
    addDb(kind: 'global' | 'instance', name: string, of?: string) {
      const nm = uniqueName(name || (kind === 'global' ? 'Data' : (of || 'FB') + '_DB'), allNames());
      api.change((p) => p.dbs.push(kind === 'global' ? { name: nm, number: nextNumber(p.dbs), kind, optimized: true, vars: [] } : { name: nm, number: nextNumber(p.dbs), kind, of }));
      return nm;
    },
    deleteDb(name: string) { api.change((p) => { p.dbs = p.dbs.filter((d: any) => d.name !== name); }); api.close('db:' + name); },
    addUdt(name: string) {
      const nm = uniqueName(name || 'UDT_1', allNames());
      api.change((p) => p.udts.push({ name: nm, comment: '', members: [] }));
      return nm;
    },
    deleteUdt(name: string) { api.change((p) => { p.udts = p.udts.filter((u: any) => u.name !== name); }); api.close('udt:' + name); },
    /** A CALL box of an FB needs an instance DB: create "<FB>_DB" (unique) and return its name. */
    newInstance(fb: string) { return api.addDb('instance', fb + '_DB', fb); },
    ensureInstance(fb: string, inst: string) {
      if (!inst || s.project.dbs.some((d: any) => up(d.name) === up(inst))) return;
      const host = s.project.blocks.find((b: any) => (b.vars || []).some((v: any) => up(v.name) === up(inst.split(/[.[]/)[0])));
      if (!host) api.change((p) => p.dbs.push({ name: inst, number: nextNumber(p.dbs), kind: 'instance', of: fb }));
    },
    convertDialect(d: 'iec' | 'siemens') { api.change((p) => { p.dialect = d; }); },

    /** Symbols for autocomplete in one block: its interface, global tags, I/O, DBs (as "DB".member), FB instance members. */
    symbols(blockName: string) {
      const out: { name: string; type: string; info: string }[] = [];
      const seen = new Set<string>();
      const add = (name: string, type: string, info: string) => { const k = up(name); if (name && !seen.has(k)) { seen.add(k); out.push({ name, type: up(type), info }); } };
      const b = blockOf(blockName);
      for (const v of b ? ifaceRows(b) : []) add(v.name, v.type, `${sectionLabel(v.section)} ${v.comment || ''}`.trim());
      for (const e of s.io) add(e.name, e.type || 'BOOL', `${e.dir === 'in' ? $t('common.input') : $t('common.output')} ${e.addr || ''} ${e.comment || ''}`.trim());
      for (const t of s.project?.tags || []) add(t.name, t.type, `${t.addr || ''} ${t.comment || ''}`.trim());
      for (const d of s.project?.dbs || []) {
        if (d.kind === 'global') for (const v of d.vars || []) add(`"${d.name}".${v.name}`, v.type, v.comment || '');
        else { const fb = blockOf(d.of); for (const v of fb ? ifaceRows(fb).filter((x: any) => ['VAR_INPUT', 'VAR_OUTPUT', 'VAR_IN_OUT', 'VAR'].includes(x.section || 'VAR')) : (FB_MEMBERS[d.of] || []).map((m) => ({ name: m, type: 'BOOL' }))) add(`"${d.name}".${v.name}`, v.type, d.of); }
      }
      for (const v of [...out]) for (const m of FB_MEMBERS[up(v.type)] || []) add(`${v.name}.${m}`, m === 'ET' || m === 'PT' ? 'TIME' : m === 'CV' || m === 'PV' ? 'INT' : 'BOOL', `${v.type}.${m}`);
      for (const v of s.compile?.symbols || []) add(v.name, v.type, v.comment || '');
      return out;
    },

    /** Adapter for one block: looks like a 6.0 Sess (s.program = the block) for LadderEditor / StEditor. */
    block(name: string) {
      let a = adapters.get(name);
      if (a) return a;
      const blk = () => blockOf(a.name);
      const mine = (e: any) => (e.block || ob1Name()) === a.name;
      const online = computed(() => {
        const o = s.online;
        if (!o) return null;
        const b = blk();
        const shown = (s.monBlock || ob1Name()) === a.name;
        const halt = o.halt && (o.halt.block || ob1Name()) === a.name ? o.halt : null;
        const bps = (o.bps_all || (a.name === ob1Name() ? (o.bps || []).map((l: number) => ({ line: l })) : [])).filter((x: any) => (x.block || ob1Name()) === a.name).map((x: any) => x.line);
        const locals = shown && o.locals ? o.locals : {};
        return { ...o, lang: b?.lang === 'LD' ? 'LD' : 'ST', ld: shown ? o.ld || {} : {}, rungs: shown ? o.rungs || [] : [], halt, bps,
          vars: { ...(o.vars || {}), ...locals }, types: { ...(o.types || {}), ...(shown ? o.local_types || {} : {}) } };
      });
      const st = reactive({
        pid, bid, sel: [] as string[], selRung: -1, clip: null as any, loaded: true, users: 0, lastPoll: 0, pollErr: '',
        get program() { return blk(); },
        get io() { return s.io; },
        get cell() { return s.cell; },
        get mode() { return s.mode; },
        get online() { return online.value; },
        get errors() { return s.errors.filter(mine); },
        get warnings() { return s.warnings.filter(mine); },
        get compile() { return s.compile ? { ...s.compile, symbols: [] } : null; },
        get monitor() { return s.monitor; }, set monitor(v: boolean) { s.monitor = v; },
        get rev() { return s.rev; }, set rev(v: number) { s.rev = v; },
        get undo() { return s.undo; }, get redo() { return s.redo; },
        get busy() { return s.busy; },
        get projectHash() { return s.projectHash; }, get onlineHash() { return s.onlineHash; },
      });
      a = {
        name, s: st, isProject: true, proj: api,
        get dirty() { return api.dirty; },
        get lang() { return blk()?.lang || 'LD'; },
        load: (force = false) => api.load(force),
        snap: () => api.snap(),
        change: (fn: (p: any) => void) => api.change(() => fn(blk())),
        undoOne: () => api.undoOne(), redoOne: () => api.redoOne(),
        save: (quiet = false) => api.save(quiet),
        compile: () => api.compile(), compileQuiet: () => api.compileQuiet(),
        clearCompile: () => api.clearCompile(), applyCompile: (r: any) => api.applyCompile(r),
        download: (cold = false) => api.download({ cold }),
        act: (body: any, quiet = false) => api.act(['breakpoint'].includes(body?.action) && a.name !== ob1Name() ? { ...body, block: a.name } : body, quiet),
        poll: () => api.poll(), use: () => api.use(),
        symbols: () => api.symbols(a.name),
        typeOf: (n: string) => api.symbols(a.name).find((x) => up(x.name) === up(n))?.type,
        newInstance: (fb: string) => api.newInstance(fb),
        ensureInstance: (fb: string, inst: string) => api.ensureInstance(fb, inst),
      };
      adapters.set(name, a);
      return a;
    },
    /** After a rename the adapter follows the block. */
    renameAdapter(old: string, nm: string) { const a = adapters.get(old); if (a) { adapters.delete(old); a.name = nm; adapters.set(nm, a); } },
  };
  return api;
}

export function sectionLabel(sec?: string) {
  return ({ VAR_INPUT: 'Input', VAR_OUTPUT: 'Output', VAR_IN_OUT: 'InOut', VAR: 'Static', VAR_TEMP: 'Temp', VAR_CONSTANT: 'Constant' } as any)[sec || 'VAR'] || sec || '';
}
/** Sections a block kind may declare (FC / OB: no statics, except 6.0-style OB1 programs). */
export function sectionsFor(kind: string, legacyOb1 = false) {
  if (kind === 'FB') return SECTIONS;
  if (kind === 'FC') return ['VAR_INPUT', 'VAR_OUTPUT', 'VAR_IN_OUT', 'VAR_TEMP', 'VAR_CONSTANT'];
  return legacyOb1 ? ['VAR', 'VAR_TEMP', 'VAR_CONSTANT'] : ['VAR_TEMP', 'VAR_CONSTANT'];
}
