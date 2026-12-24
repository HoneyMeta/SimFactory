// UI language and its message catalogue (7.0.5). The two catalogues are 400 KB each and a page needs only one, so each is its own file:
// main.ts loads the one in use, then the app (./index.ts reads it while its modules are loading).
export type Lang = 'en' | 'zh-CN';
export const LANG_KEY = 'vf_lang';
/** Language names are shown in their own language. */
export const LANGS: { code: Lang; label: string; short: string }[] = [
  { code: 'en', label: 'English', short: 'EN' },
  { code: 'zh-CN', label: '\u4e2d\u6587', short: '\u4e2d' },
];

function norm(v: string | null | undefined): Lang | '' {
  if (!v) return '';
  if (v === 'en' || v.toLowerCase().startsWith('en')) return 'en';
  if (v.toLowerCase().startsWith('zh')) return 'zh-CN';
  return '';
}

function initial(): Lang {
  try {
    const q = norm(new URLSearchParams(location.search).get('lang'));
    if (q) localStorage.setItem(LANG_KEY, q);
    const v = q || norm(localStorage.getItem(LANG_KEY));
    if (v) return v;
  } catch { /* storage blocked */ }
  // No stored choice: follow the browser language (Chinese browsers get zh-CN), else English.
  try {
    const nav = (navigator.languages && navigator.languages[0]) || navigator.language || '';
    if (nav.toLowerCase().startsWith('zh')) return 'zh-CN';
  } catch { /* no navigator */ }
  return 'en';
}

export const lang: Lang = initial();
export const isZh = lang === 'zh-CN';

let cat: any = null;
/** Load the messages of the UI language. Every entry point (main.ts, the dev pages) awaits this before it imports anything that uses $t. */
export async function loadCatalogue(): Promise<void> {
  cat ||= (lang === 'zh-CN' ? await import('../locales/zh-CN.json') : await import('../locales/en.json')).default;
}
export function catalogue(): any {
  if (!cat) throw new Error('i18n: call loadCatalogue() before importing the app');
  return cat;
}
