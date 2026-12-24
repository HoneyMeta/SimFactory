// PLC module self-test entry point (only used by the vite.plc.config.ts dev server; see web/plc-dev.html).
import { loadCatalogue } from '../i18n/catalogue';

loadCatalogue().then(() => import('./dev-main-app'));
