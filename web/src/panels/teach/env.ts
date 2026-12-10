// Sandbox device-block environment (real device, partly real, virtual twin), as the server reports it with submissions and
// live status (env.mode). The Training Edition fills it in (classroom benches); without it there is no env and nothing is shown.
import { $t } from '../../i18n';

export const ENV_TAG: Record<string, 'success' | 'warning' | 'primary'> = { real: 'success', mixed: 'warning', twin: 'primary' };
export const ENV_COLOR: Record<string, string> = { real: '#16a34a', mixed: '#d97706', twin: '#2563eb' };
export function envText(env: any): string {
  const m = typeof env === 'string' ? env : env?.mode;
  if (m === 'real') return $t('benches.envReal');
  if (m === 'mixed') return $t('benches.envMixed');
  if (m === 'twin') return $t('benches.envTwin');
  return (typeof env === 'object' && env?.label) || '';
}
