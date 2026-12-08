// 5.3 simulation clock: how far a "start: now" plant is ahead of / behind the real time, and "Back to now" (a reset that keeps running).
import { ElMessage, ElMessageBox } from 'element-plus';
import { $t } from './i18n';
import { P, post } from './api';

/** Offsets up to 10 minutes are normal (pauses, a slow machine); beyond that the plant shows a "Back to now" chip. */
export const OFFSET_SHOWN_S = 600;

export function offsetShown(offset: number | null | undefined): boolean {
  return typeof offset === 'number' && Math.abs(offset) > OFFSET_SHOWN_S;
}

function amount(s: number): string {
  const a = Math.abs(s);
  if (a >= 86400) return $t('simClock.days0', [+(a / 86400).toFixed(a >= 864000 ? 0 : 1)]);
  if (a >= 3600) return $t('simClock.hours0', [+(a / 3600).toFixed(a >= 36000 ? 0 : 1)]);
  return $t('simClock.minutes0', [Math.round(a / 60)]);
}

/** "3.5 days ahead of real time" / "20 minutes behind real time". */
export function offsetText(offset: number): string {
  return offset > 0 ? $t('simClock.ahead0', [amount(offset)]) : $t('simClock.behind0', [amount(offset)]);
}

/** Reset the plant and keep running with the clock on the current time. Resolves true when done, false when cancelled. */
export async function backToNow(pid: string): Promise<boolean> {
  try {
    await ElMessageBox.confirm($t('simClock.backToNowConfirm'), $t('simClock.backToNow'), { confirmButtonText: $t('simClock.backToNow'), type: 'warning' });
  } catch { return false; }
  const note = ElMessage({ message: $t('simClock.resetting'), type: 'info', duration: 0 });
  try {
    await post(P(pid) + '/restart', { reason: 'back_to_now' });
    ElMessage.success($t('simClock.backToNowDone'));
    return true;
  } finally { note.close(); }
}
