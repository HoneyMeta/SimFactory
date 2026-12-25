// PLC API wrapper (backend: vfactory/plc/api.py).
import { $t } from '../i18n';
import { call, get, P, post, put, session } from '../api';

export const C = (pid: string, bid: string) => `${P(pid)}/cells/${encodeURIComponent(bid)}`;

export const plcApi = {
  cells: (pid: string) => get(`${P(pid)}/plc/cells`, true),
  /** 4.3: Status of all PLC blocks {plcs:[{bid,name,state,label,halt,bps,devices}], halted}. */
  status: (pid: string) => get(`${P(pid)}/plc/status`, true),
  /** 4.3: PLC channel table [{ch,dir,point,device,device_name,value,forced,name,type,addr,link}]. */
  io: (pid: string, bid: string) => get(`${P(pid)}/plc/${encodeURIComponent(bid)}/io`, true),
  program: (pid: string, bid: string) => get(C(pid, bid) + '/program'),
  save: (pid: string, bid: string, program: any) => put(C(pid, bid) + '/program', program),
  compile: (pid: string, bid: string, program: any) => post(C(pid, bid) + '/program/compile', { program }),
  download: (pid: string, bid: string, program: any, opts: any = {}) => post(C(pid, bid) + '/program/download', { program, ...opts }),
  online: (pid: string, bid: string, ld = true) => call('GET', C(pid, bid) + '/online' + (ld ? '' : '?ld=0'), undefined, true),
  action: (pid: string, bid: string, body: any) => post(C(pid, bid) + '/plc', body),
  /** 7.0 multi-block project (K contract §3). */
  project: (pid: string, bid: string) => get(C(pid, bid) + '/project'),
  projectSave: (pid: string, bid: string, project: any) => put(C(pid, bid) + '/project', { project }),
  projectCompile: (pid: string, bid: string, project: any, quiet = false) => call('POST', C(pid, bid) + '/project/compile', { project }, quiet),
  projectPreview: (pid: string, bid: string, project: any) => call('POST', C(pid, bid) + '/project/preview', { project }, true),
  projectDownload: (pid: string, bid: string, project: any, opts: any = {}) => post(C(pid, bid) + '/project/download', { project, ...opts }),
  projectCompare: (pid: string, bid: string) => get(C(pid, bid) + '/project/compare', true),
  diag: (pid: string, bid: string, since = 0) => get(C(pid, bid) + '/diag?since=' + since, true),
  /** Online values in a call environment: block (omitted = OB1, 6.0 payload), FB instance, watch expressions. */
  onlineIn: (pid: string, bid: string, q: { block?: string; instance?: string; watch?: string[]; ld?: boolean }) => {
    const u = new URLSearchParams({ ld: q.ld === false ? '0' : '1' });
    if (q.block) u.set('block', q.block);
    if (q.instance) u.set('instance', q.instance);
    if (q.watch?.length) u.set('watch', q.watch.join(','));
    return call('GET', C(pid, bid) + '/online?' + u.toString(), undefined, true);
  },
  hw: () => get('/api/plc/hw', true),
  hwLayout: (device: any) => call('POST', '/api/plc/hw/layout', { device }, true),
  importXml: (pid: string, bid: string, xml: string, save = false) => post(C(pid, bid) + '/program/import', { xml, save }),
  exportUrl: (pid: string, bid: string) => C(pid, bid) + '/program/export.xml',
  external: (pid: string, bid: string, protocol = '') => get(C(pid, bid) + '/plc/external' + (protocol ? '?protocol=' + protocol : '')),
  setExternal: (pid: string, bid: string, body: any) => put(C(pid, bid) + '/plc/external', body),
  /** 7.0 B1: read-only S7 / PLCSIM connection test {ok, connect_ms, pdu, order, firmware, state, problems, error, peer}. */
  testExternal: (pid: string, bid: string, body: any) => call('POST', C(pid, bid) + '/plc/external/test', body, true),
  /** 7.0 B1: the cell's I/O as a PLC tag table (xlsx, table VF_IO) for the Siemens programming software. */
  extTagsUrl: (pid: string, bid: string, protocol = '') => C(pid, bid) + '/plc/external/tags.xlsx' + (protocol ? '?protocol=' + protocol : ''),
  /** 7.0 K4: saved project as an SCL source package (zip); 7.1 lad: ladder blocks as SimaticML block files. */
  projectExportUrl: (pid: string, bid: string, lad = false) => C(pid, bid) + '/project/export.zip' + (lad ? '?lad=1' : ''),
  /** 6.0 mode E: S7 server of the soft PLC {config, internal, status, layout} (config/status null when off). */
  s7server: (pid: string, bid: string) => get(C(pid, bid) + '/plc/s7server', true),
  s7CsvUrl: (pid: string, bid: string) => C(pid, bid) + '/plc/s7server/layout.csv',
  /** 6.0 device access (for devio external PLCs): drivers, device templates, site connections. */
  devioDrivers: () => get('/api/devio/drivers', true),
  devioTemplates: () => get('/api/devio/templates', true),
  devioConns: () => get('/api/devio/sites/default/connections', true),
  hmiList: (pid: string) => get(`${P(pid)}/hmi`),
  hmiGet: (pid: string, id: string) => get(`${P(pid)}/hmi/${encodeURIComponent(id)}`),
  hmiPut: (pid: string, id: string, d: any) => put(`${P(pid)}/hmi/${encodeURIComponent(id)}`, d),
  hmiRestore: (pid: string) => post(`${P(pid)}/hmi/_restore`, {}),
  hmiDel: (pid: string, id: string) => call('DELETE', `${P(pid)}/hmi/${encodeURIComponent(id)}`),
};

/** Download a file with a token. */
export async function downloadFile(url: string, name: string) {
  const r = await fetch(url, { headers: { Authorization: 'Bearer ' + session.token } });
  const b = await r.blob();
  const a = document.createElement('a');
  a.href = URL.createObjectURL(b);
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 2000);
}

/** Milliseconds → T#1m30s500ms */
export function fmtTime(ms: number) {
  ms = Math.round(ms || 0);
  if (!ms) return 'T#0ms';
  const neg = ms < 0; ms = Math.abs(ms);
  let s = '';
  for (const [u, k] of [['d', 86400000], ['h', 3600000], ['m', 60000], ['s', 1000]] as [string, number][]) if (ms >= k) { s += Math.floor(ms / k) + u; ms %= k; }
  if (ms) s += ms + 'ms';
  return 'T#' + (neg ? '-' : '') + s;
}

/** Format an online value by type. */
export function fmtVal(v: any, t?: string) {
  if (v === null || v === undefined) return '—';
  if (typeof v === 'boolean') return v ? 'TRUE' : 'FALSE';
  if (t === 'TIME') return fmtTime(v);
  if (typeof v === 'number') return Number.isInteger(v) ? String(v) : (Math.abs(v) >= 1000 ? v.toFixed(1) : v.toPrecision(5).replace(/\.?0+$/, ''));
  if (Array.isArray(v)) return '[' + v.slice(0, 8).map((x) => fmtVal(x)).join(', ') + (v.length > 8 ? ', …' : '') + ']';
  if (typeof v === 'object') return '{…}';
  return String(v);
}

export const STATE_CN: Record<string, string> = { RUN: $t('common.running'), STOP: $t('common.stop'), HALT: $t('common.pause'), ERROR: $t('common.error'), EXTERNAL: $t('plcApi.external') };
export const TYPES = ['BOOL', 'INT', 'DINT', 'REAL', 'TIME', 'WORD', 'BYTE', 'DWORD', 'UINT', 'UDINT', 'SINT', 'LREAL', 'STRING',
  'TON', 'TOF', 'TP', 'TONR', 'CTU', 'CTD', 'CTUD', 'R_TRIG', 'F_TRIG', 'SR', 'RS'];
/** 7.0 Siemens-style data types (block interface, DB, tags); the kernel accepts either spelling. */
export const TYPES7 = ['Bool', 'Byte', 'Word', 'DWord', 'SInt', 'Int', 'DInt', 'USInt', 'UInt', 'UDInt', 'Real', 'LReal', 'Time', 'String', 'Char',
  'TON', 'TOF', 'TP', 'TONR', 'CTU', 'CTD', 'CTUD', 'R_TRIG', 'F_TRIG', 'PID_Compact'];
export const FB_TYPES: Record<string, { cn: string; in: string[]; out: string[]; pin: string; pout: string; prefix: string; opt?: string[] }> = {
  TON: { cn: $t('plcApi.onDelay'), in: ['IN', 'PT'], out: ['Q', 'ET'], pin: 'IN', pout: 'Q', prefix: 'T' },
  TOF: { cn: $t('plcApi.offDelay'), in: ['IN', 'PT'], out: ['Q', 'ET'], pin: 'IN', pout: 'Q', prefix: 'T' },
  TP: { cn: $t('plcApi.pulse'), in: ['IN', 'PT'], out: ['Q', 'ET'], pin: 'IN', pout: 'Q', prefix: 'T' },
  CTU: { cn: $t('plcApi.countUp'), in: ['CU', 'R', 'PV'], out: ['Q', 'CV'], pin: 'CU', pout: 'Q', prefix: 'C' },
  CTD: { cn: $t('plcApi.countDown'), in: ['CD', 'LD', 'PV'], out: ['Q', 'CV'], pin: 'CD', pout: 'Q', prefix: 'C' },
  CTUD: { cn: $t('plcApi.upDownCounter'), in: ['CU', 'CD', 'R', 'LD', 'PV'], out: ['QU', 'QD', 'CV'], pin: 'CU', pout: 'QU', prefix: 'C' },
  TONR: { cn: $t('plcApi.retentiveOnDelay'), in: ['IN', 'R', 'PT'], out: ['Q', 'ET'], pin: 'IN', pout: 'Q', prefix: 'T' },
  R_TRIG: { cn: $t('ladderEditor.risingEdge'), in: ['CLK'], out: ['Q'], pin: 'CLK', pout: 'Q', prefix: 'RT' },
  F_TRIG: { cn: $t('ladderEditor.fallingEdge'), in: ['CLK'], out: ['Q'], pin: 'CLK', pout: 'Q', prefix: 'FT' },
  SR: { cn: $t('plcApi.setDominant'), in: ['S1', 'R'], out: ['Q1'], pin: 'S1', pout: 'Q1', prefix: 'SR' },
  RS: { cn: $t('plcApi.resetDominant'), in: ['S', 'R1'], out: ['Q1'], pin: 'S', pout: 'Q1', prefix: 'RS' },
  // 7.1: EN / ENO box (runs only with power flow); the instance is a global instance DB in a project
  PID_Compact: { cn: $t('plcApi.pidCompact'), in: ['EN', 'Setpoint', 'Input', 'Input_PER', 'ManualEnable', 'ManualValue', 'Reset'],
    out: ['ENO', 'ScaledInput', 'Output', 'Output_PER', 'State', 'Error'], pin: 'EN', pout: 'ENO', prefix: 'PID',
    opt: ['Input_PER', 'ManualEnable', 'ManualValue', 'Reset'] },     // optional inputs: drawn as '...' when empty, as in the Siemens software
};
/** FB_TYPES entry for a type name in any spelling (TON, ton, PID_COMPACT, PID_Compact). */
export function fbDef(name: any) {
  const n = String(name || '');
  return FB_TYPES[n] || FB_TYPES[Object.keys(FB_TYPES).find((k) => k.toUpperCase() === n.toUpperCase()) || ''];
}
export const FB_FIELD_TYPE: Record<string, string> = { IN: 'BOOL', PT: 'TIME', Q: 'BOOL', ET: 'TIME', CU: 'BOOL', CD: 'BOOL', R: 'BOOL', LD: 'BOOL', PV: 'INT', CV: 'INT',
  QU: 'BOOL', QD: 'BOOL', CLK: 'BOOL', S1: 'BOOL', S: 'BOOL', R1: 'BOOL', Q1: 'BOOL',
  SETPOINT: 'REAL', INPUT: 'REAL', INPUT_PER: 'INT', MANUALENABLE: 'BOOL', MANUALVALUE: 'REAL', RESET: 'BOOL', SCALEDINPUT: 'REAL',
  OUTPUT: 'REAL', OUTPUT_PER: 'INT', STATE: 'INT', ERROR: 'BOOL' };
