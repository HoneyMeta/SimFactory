// Data acquisition gateway panels (auto-loaded by web/src/editor/shell/panels.ts). Component props: { pid }; follows the control cell
// selected in the Workbench and shows its gateway (cell component of type daq_gateway). Server side: vfactory/daq/api.py.
//   daq        Left sidebar: the same window, narrow (tabs instead of columns)
//   daq-float  Floating window (opens by itself for students in a sandbox with a gateway)
import { $t } from '../../i18n';
import { defineAsyncComponent } from 'vue';
import './state';             // registers the watch that opens the window for students

const Panel = defineAsyncComponent(() => import('./DaqPanel.vue'));

export const panels = [
  { id: 'daq', title: $t('daq.title'), icon: 'Collection', component: Panel, workspaces: ['all', 'teach', 'debug'], place: 'left', order: 49.85 },
  { id: 'daq-float', title: $t('daq.title'), icon: 'Collection', component: Panel, workspaces: ['all', 'teach', 'debug'], place: 'float', size: [1240, 780], order: 49.9 },
];
