import 'element-plus/dist/index.css';
import './design/fonts.css';
import './design/tokens.css';
import './design/base.css';
import './design/controls.css';
import './style.css';
import { loadCatalogue } from './i18n/catalogue';

// 7.0.5: load the messages of the UI language, then the app (the page preloads the app file meanwhile, see vite.config.ts)
loadCatalogue().then(() => import('./boot'));
