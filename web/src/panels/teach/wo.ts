// 7.0 troubleshooting work orders: wording for the event log, the replay timeline and the standard path (shared by WorkOrderPanel / WoReplay / the teacher table).
import { $t } from '../../i18n';

type Lookup = (id: string) => string;

/** One logged event (as /wo and /replay return it) in words. */
export function evText(e: any, cause: Lookup, action: Lookup): string {
  switch (e.kind) {
    case 'accept': return $t('workOrder.evAccept');
    case 'observe': return $t('workOrder.evObserve', [e.target || e.what || '']);
    case 'diagnose': return $t('workOrder.evDiagnose', [e.target, cause(e.cause)]) + (e.ok === true ? ' ✓' : e.ok === false ? ' ✗' : '');
    case 'power': return e.on ? $t('workOrder.evPowerOn') : $t('workOrder.evPowerOff');
    case 'tag': return e.on ? $t('workOrder.evTagOn') : $t('workOrder.evTagOff');
    case 'verify_dead': return $t('workOrder.evVerify');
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
  switch (p.do) {
    case 'observe': return p.note || $t('workOrder.evObserve', [p.target || '']);
    case 'diagnose': return $t('workOrder.evDiagnose', [p.target, cause(p.cause)]);
    case 'power': return p.on ? $t('workOrder.evPowerOn') : $t('workOrder.evPowerOff');
    case 'tag': return p.on ? $t('workOrder.evTagOn') : $t('workOrder.evTagOff');
    case 'verify_dead': return $t('workOrder.evVerify');
    case 'fix': return $t('workOrder.evFix', [p.target, action(p.action)]);
    case 'edit_program': return $t('workOrder.pathEdit', [p.replace || '']);
    case 'press': return $t('workOrder.pathPress', [p.comp || '']);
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
