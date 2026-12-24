// Add-ons (6.0): features that are not part of the open-source core plug into named slots of the core pages.
// The Training Edition copies its web sources into web/src/addons/pro/ before the build; the open-source
// build has no add-ons, every slot renders nothing and the core pages work as they are. Server side: vfactory/plugins.py.
//
// An add-on is a folder web/src/addons/<name>/ whose index.ts default-exports an Addon:
//   slots     { 'teach.tabs': [{ key: 'benches', component, order }] }    rendered by <AddonSlot name="teach.tabs" ...props />
//   routes    extra pages under the main layout ({ path: 'pro', component }); meta.student lets student accounts open them,
//             meta.title (() => string) names the page (breadcrumb and window title)
//   topRoutes full-window pages outside the main layout ({ path: '/screen', component }); meta.public: no login needed
//   messages  { en: () => import('./locales/en.json'), 'zh-CN': () => import(...) } merged into the UI messages (namespaced, e.g. "benches.title");
//             only the UI language is loaded (plain objects are accepted too)
//   webOnly   true: students of this product use only the browser (no desktop client); the student menu and course page
//             leave out the desktop-client hints (MES entry, "my factories in the client"), except on a SaaS server
// Slots used by the core pages (props passed to every component of the slot):
//   teach.tabs       Teach page (teacher view), inside <el-tabs>: components render an <el-tab-pane>    { tab }
//   task.requires    assignment editors (publish wizard, console "edit")                                { m: ReqModel (reactive) }
//   task.status      student task panel, under the lesson status line                                 { aid, requires, sandbox }
//   task.group       student task panel, an item of a grouped assignment (spec.parent, e.g. an exam)   { aid, parent }
//   device.actions   device block actions (workbench device pane, factory device page)                 { pid, block, mode, conns }
//   user.menu        web user menu (self-hosted server), inside <el-dropdown-menu>                     { }
//   nav.main         left main menu, after Courses / Teaching, inside <el-menu>: render <el-menu-item>   { }
//   settings.sections  desktop client settings page, cards                                            { }
//   org.tabs         organization admin page, inside <el-tabs>                                         { info }
//   ops.org.features platform ops: organization form, extra feature fields (edit features in place)    { features }
//   ops.org          platform ops: organization form (existing organization)                           { org, ops: fetch helper }
//   app.shell        every signed-in page (App.vue), rendered once (background helpers: activity heartbeat) { }
// The server tells which add-ons are installed and which of their features are active: GET /api/ext → ext (below).
// Shell state add-ons may change: shell.hideAssistant > 0 hides the AI assistant dock (an exam room counts it up while shown).
import { markRaw, reactive, type App, type Component } from 'vue';
import type { Router, RouteRecordRaw } from 'vue-router';

export interface SlotItem { key: string; component: Component; order?: number }
export interface Addon {
  name: string;
  slots?: Record<string, SlotItem[]>;
  routes?: RouteRecordRaw[];
  topRoutes?: RouteRecordRaw[];
  messages?: Record<string, Record<string, any> | (() => Promise<{ default: Record<string, any> }>)>;
  webOnly?: boolean;
}

const mods = import.meta.glob('./*/index.ts', { eager: true }) as Record<string, { default?: Addon }>;
export const ADDONS: Addon[] = Object.values(mods).map((m) => m.default).filter((a): a is Addon => !!a);

for (const a of ADDONS) for (const items of Object.values(a.slots || {})) for (const it of items) it.component = markRaw(it.component);
/** Students use only the browser (an add-on's webOnly, see the header). */
export const webOnly = ADDONS.some((a) => a.webOnly);

/** Items of a slot, in order. */
export function slotItems(name: string): SlotItem[] {
  return ADDONS.flatMap((a) => a.slots?.[name] || []).sort((x, y) => (x.order ?? 50) - (y.order ?? 50));
}
export function hasSlot(name: string): boolean {
  return slotItems(name).length > 0;
}

/** Shell state add-on components may change (see the header). */
export const shell = reactive({ hideAssistant: 0 });

/** Installed add-ons and their active features (GET /api/ext; loaded once, reload with loadExt(true)). */
export const ext = reactive({ loaded: false, plugins: [] as { name: string; version: string }[], features: [] as string[] });
let pending: Promise<void> | null = null;
export function loadExt(force = false): Promise<void> {
  if (!ADDONS.length) { ext.loaded = true; return Promise.resolve(); }
  if (pending && !force) return pending;
  pending = (async () => {
    try {
      const { get } = await import('../api');
      const r: any = await get('/api/ext', true);
      ext.plugins = r?.plugins || [];
      ext.features = r?.features || [];
    } catch { ext.plugins = []; ext.features = []; }
    ext.loaded = true;
  })();
  return pending;
}
export function hasFeature(f: string): boolean {
  return ext.features.includes(f);
}

/** main.ts: merge add-on messages and pages (before the router resolves the first page). */
export async function installAddons(_app: App, router: Router, i18n: any) {
  const lang = i18n.global.locale?.value ?? i18n.global.locale;
  await Promise.all(ADDONS.map(async (a) => {
    const m = a.messages?.[lang];
    if (m) i18n.global.mergeLocaleMessage(lang, typeof m === 'function' ? (await m()).default : m);
  }));
  for (const a of ADDONS) {
    for (const r of a.routes || []) router.addRoute('layout', r);
    for (const r of a.topRoutes || []) router.addRoute(r);
  }
}
