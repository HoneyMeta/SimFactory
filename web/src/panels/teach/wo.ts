// 7.0 troubleshooting work orders: wording for the event log, the replay timeline and the standard path (shared by WorkOrderPanel / WoReplay / the teacher table).
import { $t } from '../../i18n';
import { modeLabel, opLabel } from '../circuit/state';

type Lookup = (id: string) => string;
/** 7.0 S11 safety work orders: names of power sources and danger zones (the work order's safety block). */
export type SafetyNames = { src?: Lookup; zone?: Lookup };

const sfx = (e: any, n: SafetyNames) => (e.source && e.source !== 'main' ? $t('workOrder.srcSuffix', [n.src ? n.src(e.source) : e.source]) : '');
const dedMark = (e: any) => (e.ded?.length ? ' ' + $t('workOrder.dedMark') : '');
/** What the student looked at (observe events and standard-path steps: what = look / io / program / trend / params) in words. */
function obsText(what: string, target: string): string {
  if (what === 'io') return target && target !== 'IO' ? $t('workOrder.obsIoOf', [target]) : $t('workOrder.obsIo');
  if (what === 'program') return $t('workOrder.obsProgram');
  if (what === 'trend') return $t('workOrder.obsTrend');
  if (what === 'params') return target ? $t('workOrder.obsParamsOf', [target]) : $t('workOrder.obsParams');
  return target ? $t('workOrder.evObserve', [target]) : $t('workOrder.obsLook');
}
const SAFETY_EV: Record<string, () => string> = {
  other_tag: () => $t('workOrder.evOtherTag'), guard_open: () => $t('workOrder.evGuardOpen'), force_unsafe: () => $t('workOrder.evForceUnsafe'),
  cap_live: () => $t('workOrder.evCapLive'),
};

/** One logged event (as /wo and /replay return it) in words. */
export function evText(e: any, cause: Lookup, action: Lookup, n: SafetyNames = {}): string {
  switch (e.kind) {
    case 'accept': return $t('workOrder.evAccept');
    case 'observe':
      if (e.what === 'measure') return $t('workOrder.evMeasure', [e.mode ? modeLabel(e.mode) : '', e.target || '', e.value ?? '']);
      if (e.what === 'operate') return $t('workOrder.evOperate', [e.target || '', opLabel(e.value || '') + (e.arg !== undefined && e.arg !== null ? ' ' + e.arg : '')]);
      return obsText(e.what || '', e.target || '');
    case 'safety': return e.code === 'ohm_live' ? $t('workOrder.evOhmLive', [e.target || '']) : e.code === 'power_on_locked' ? $t('workOrder.evPowerLocked')
      : SAFETY_EV[e.code] ? SAFETY_EV[e.code]() + (e.why?.length ? ': ' + e.why.join('; ') : '') : e.code;
    case 'diagnose': return $t('workOrder.evDiagnose', [e.target, cause(e.cause)]) + (e.ok === true ? ' ✓' : e.ok === false ? ' ✗' : '');
    case 'power': return (e.on ? $t('workOrder.evPowerOn') : $t('workOrder.evPowerOff')) + sfx(e, n) + dedMark(e);
    case 'tag': return (e.on ? $t('workOrder.evTagOn') : $t('workOrder.evTagOff')) + sfx(e, n);
    case 'verify_dead': return e.target ? $t('workOrder.evVerifyAt', [e.target]) : $t('workOrder.evVerify');
    // 7.0 S11 safety and commissioning
    case 'tester_proof': return e.ok ? $t('workOrder.evProofOk', [e.target || '']) : $t('workOrder.evProofBad', [e.target || '']);
    case 'tester_swap': return $t('workOrder.evMeterSwap');
    case 'dead_check': return $t('workOrder.evDeadCheck', [e.target || '']);
    case 'bus_check': return $t('workOrder.evBusCheck', [e.v ?? '']);
    case 'reset_trip': return $t('workOrder.evResetTrip', [e.target || '']);
    case 'prestart': return e.found?.length ? $t('workOrder.evPrestartFound', [e.found.join('; ')]) : $t('workOrder.evPrestartOk');
    case 'zone': return $t('workOrder.evZone', [n.zone ? n.zone(e.target) : e.target || '']);
    case 'contact': return $t('workOrder.evContact', [e.owner || '']) + sfx(e, n);
    case 'io_actuate': return e.on === false ? $t('workOrder.evIoRelease', [e.target || '']) : $t('workOrder.evIoActuate', [e.target || '']);
    case 'io_force': return e.value === null || e.value === undefined ? $t('workOrder.evIoUnforce', [e.target || '']) : $t('workOrder.evIoForce', [e.target || '', String(e.value)]);
    case 'io_check': return $t('workOrder.evIoCheck', [e.target || '', e.result === 'bad' ? $t('workOrder.ioBad') : $t('workOrder.ioOk')]);
    case 'plc_run': return $t('workOrder.evPlcRun') + dedMark(e);
    case 'fix': return $t('workOrder.evFix', [e.target, action(e.action)]) + (e.vetoes?.length ? ' ★' : '');
    case 'test_start': return $t('workOrder.evTestStart');
    case 'test_end': return $t('workOrder.evTestEnd', [e.msg || '']);
    case 'record': return $t('workOrder.evRecord');
    case 'submit': return $t('workOrder.evSubmit');
    default: return e.kind;
  }
}

/** One step of a variant's standard path ({do, target, ...}) in words. */
export function pathText(p: any, cause: Lookup, action: Lookup): string {
  const src = p.source && p.source !== 'main' ? $t('workOrder.srcSuffix', [p.source]) : '';
  switch (p.do) {
    case 'observe': return p.note || obsText(p.what || '', p.target || '');
    case 'diagnose': return $t('workOrder.evDiagnose', [p.target, cause(p.cause)]);
    case 'power': return (p.on ? $t('workOrder.evPowerOn') : $t('workOrder.evPowerOff')) + src;
    case 'tag': return (p.on ? $t('workOrder.evTagOn') : $t('workOrder.evTagOff')) + src;
    case 'verify_dead': return $t('workOrder.evVerify');
    case 'prestart': return $t('workOrder.pathPrestart');
    case 'zone': return p.note || $t('workOrder.evZone', [p.id || '']);
    case 'tag_other': return p.note || (p.how === 'remove' ? $t('workOrder.pathTagRemove') : $t('workOrder.evContact', [p.owner || '']));
    case 'meter_swap': return p.note || $t('workOrder.evMeterSwap');
    case 'io_actuate': return (p.note ? p.note + ': ' : '') + (p.on === false ? $t('workOrder.evIoRelease', [p.name || '']) : $t('workOrder.evIoActuate', [p.name || '']));
    case 'io_force': return (p.note ? p.note + ': ' : '') + (p.value === null || p.value === undefined ? $t('workOrder.evIoUnforce', [p.name || ''])
      : $t('workOrder.evIoForce', [p.name || '', String(p.value)]));
    case 'io_check': return $t('workOrder.evIoCheck', [p.name || '', p.result === 'bad' ? $t('workOrder.ioBad') : $t('workOrder.ioOk')]);
    case 'plc': return p.note || (p.action === 'run' ? $t('workOrder.evPlcRun') : $t('workOrder.pathPlcStop'));
    case 'fix': return $t('workOrder.evFix', [p.target, action(p.action)]);
    case 'edit_program': return $t('workOrder.pathEdit', [p.replace || '']);
    case 'edit_project': return $t('workOrder.pathEdit', [p.replace || '']) + (p.cold ? ' (' + $t('workOrder.pathCold') + ')' : '');
    case 'drive_param': return $t('workOrder.pathDriveParam', [p.comp || '', p.id || '', p.value ?? '']);
    case 'wait': return $t('workOrder.pathWait', [p.seconds || 2]) + (p.note ? ': ' + p.note : '');
    case 'press': return $t('workOrder.pathPress', [p.comp || '']);
    case 'operate': return (p.note ? p.note + ': ' : '') + $t('workOrder.evOperate', [p.dev || '', opLabel(p.action || 'press') + (p.value !== undefined && p.value !== null ? ' ' + p.value : '')]);
    case 'measure': return $t('workOrder.evMeasure', [modeLabel(p.mode || 'acv'), `${p.a || ''} ${p.b || ''}`, p.expect || '']) + (p.note ? ': ' + p.note : '');
    case 'test': return $t('workOrder.pathTest', [p.seconds || 60]);
    case 'record': return $t('workOrder.evRecord') + (p.cause ? ': ' + p.cause : '');
    case 'submit': return $t('workOrder.evSubmit');
    default: return p.do;
  }
}

/** The component a target points at (a component id, an I/O point → its component, PLC → none). */
export function compOf(target: string, io: { name: string; comp?: string }[]): string {
  if (!target || target === 'PLC') return '';
  return io.find((e) => e.name === target)?.comp || target;
}
