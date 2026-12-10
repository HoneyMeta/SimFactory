// Device access (6.0, vfactory/devio): shared helpers for the device pages, the workbench and the live panel.
import { $t } from '../i18n';
import { get, session } from '../api';

/** Site-level connection routes (one site per server: "default"). */
export const SITE = '/api/devio/sites/default/connections';
export const sitePath = (cid: string) => `${SITE}/${encodeURIComponent(cid)}`;
export const DP = (pid: string) => `/api/p/${encodeURIComponent(pid)}/devio`;

/** Roles that may edit connections and open traces (backend MANAGE). */
export const canManage = () => ['admin', 'engineer', 'teacher'].includes(session.user?.role || '');
export const isAdminRole = () => session.user?.role === 'admin';

export const STATE_COLOR: Record<string, string> = {
  online: '#16a34a', degraded: '#d97706', connecting: '#2563eb', offline: '#9ca3af', disabled: '#6b7280', missing: '#dc2626', error: '#dc2626',
};
export function stateText(s: string): string {
  const m: Record<string, string> = {
    online: $t('devio.stOnline'), degraded: $t('devio.stDegraded'), connecting: $t('devio.stConnecting'), offline: $t('devio.stOffline'),
    disabled: $t('devio.stDisabled'), missing: $t('devio.stMissing'),
  };
  return m[s] || s || '—';
}
/** Block mode: real device / virtual twin / hold last value / not connected. */
export const MODE_COLOR: Record<string, string> = { real: '#16a34a', twin: '#2563eb', hold: '#d97706', none: '#9ca3af', shadow: '#16a34a', virtual: '#2563eb' };
export function modeText(m: string): string {
  const t: Record<string, string> = {
    real: $t('devio.modeReal'), twin: $t('devio.modeTwin'), hold: $t('devio.modeHold'), none: $t('devio.modeNone'), shadow: $t('devio.modeShadow'),
    virtual: $t('devio.modeVirtual'), stop: $t('devio.modeStop'),
  };
  return t[m] || m || '—';
}
export function qualityText(q: string): string {
  const t: Record<string, string> = { good: $t('devio.qGood'), uncertain: $t('devio.qUncertain'), bad: $t('devio.qBad'), stale: $t('devio.qStale'), sim: $t('devio.qSim') };
  return t[q] || q || '—';
}
export const DTYPES = ['BOOL', 'INT', 'DINT', 'UINT', 'UDINT', 'WORD', 'DWORD', 'BYTE', 'SINT', 'USINT', 'REAL', 'LREAL', 'STRING'];
export const REAL_KINDS = ['device', 'real_station', 'shadow', 'handoff'];

export function fmtVal(v: any): string {
  if (v === null || v === undefined || v === '') return '—';
  if (typeof v === 'boolean') return v ? '1' : '0';
  if (typeof v === 'number') return Number.isInteger(v) ? String(v) : v.toFixed(Math.abs(v) < 10 ? 3 : 1);
  return String(v);
}
export function fmtTime(t: number | null | undefined): string {
  if (!t) return '—';
  const d = new Date(t * 1000);
  const p = (n: number, w = 2) => String(n).padStart(w, '0');
  return `${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}.${p(d.getMilliseconds(), 3)}`;
}
export function fmtDate(t: number | null | undefined): string {
  if (!t) return '—';
  const d = new Date(t * 1000);
  const p = (n: number) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`;
}
export const fmtLeft = (s: number | null | undefined) => (s === null || s === undefined ? '—' : s >= 60 ? `${Math.floor(s / 60)}:${String(Math.round(s % 60)).padStart(2, '0')}` : `${Math.round(s)} s`);

// Catalogues shared by several components (loaded once per page load).
let tplCache: Promise<any[]> | null = null, drvCache: Promise<any[]> | null = null;
export function templates(force = false): Promise<any[]> {
  if (!tplCache || force) tplCache = get('/api/devio/templates', true).then((r) => r.templates || []).catch(() => { tplCache = null; return []; });
  return tplCache;
}
export function drivers(force = false): Promise<any[]> {
  if (!drvCache || force) drvCache = get('/api/devio/drivers', true).then((r) => r.drivers || []).catch(() => { drvCache = null; return []; });
  return drvCache;
}
export async function connections(values = false): Promise<any[]> {
  return get(SITE + (values ? '?values=1' : ''), true).then((r) => r.connections || []).catch(() => []);
}

/** Read a picked file as base64 (no data: prefix). */
export function fileBase64(f: File): Promise<string> {
  return new Promise((res, rej) => {
    const r = new FileReader();
    r.onload = () => res(String(r.result).split(',')[1] || '');
    r.onerror = () => rej(r.error);
    r.readAsDataURL(f);
  });
}
