// Assignment `requires` ({template, gate: '' | virtual_pass, pass}): the task needs a real device of this template. The core
// stores it with the assignment and shows it; the editor (add-on slot task.requires) and what it does in class (benches,
// "virtual first") are Training Edition features.
import { $t } from '../../i18n';

export interface ReqModel { on: boolean; template: string; gate: '' | 'virtual_pass'; pass: number }
export function reqModel(r: any): ReqModel {
  return { on: !!r?.template, template: r?.template || '', gate: r?.gate === 'virtual_pass' ? 'virtual_pass' : '', pass: r?.pass ?? 60 };
}
/** Editor model -> request body (null = no real device needed). */
export function reqBody(m: ReqModel): any {
  if (!m.on || !m.template) return null;
  return m.gate === 'virtual_pass' ? { template: m.template, gate: 'virtual_pass', pass: m.pass ?? 60 } : { template: m.template, gate: '' };
}
/** One-line summary of a requires object (confirm pages, tooltips). */
export function reqText(r: any, tplLabel?: (id: string) => string): string {
  if (!r?.template) return $t('benches.reqNone');
  const t = tplLabel ? tplLabel(r.template) : r.template;
  return r.gate === 'virtual_pass' ? $t('benches.reqSummaryGate', [t, r.pass ?? 60]) : $t('benches.reqSummary', [t]);
}
