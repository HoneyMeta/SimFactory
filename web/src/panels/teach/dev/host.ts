// Temporary panel dev entry: mount teaching/design/integration test panels without the shell for isolated debugging and Playwright checks.
//   /panels-dev.html?panel=teach-task&pid=foundry-housing
import { loadCatalogue } from '../../../i18n/catalogue';

loadCatalogue().then(() => import('./host-app'));
