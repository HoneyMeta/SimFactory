// Sensor bench panels (7.0 S9, auto-loaded by web/src/editor/shell/panels.ts). Component props: { pid, wide? }; follows the control
// cell selected in the Workbench and shows its sensor bench stations (cell.sensor_bench). Server side: vfactory/sensors/api.py.
//   sensors        Left sidebar: one card per station
//   sensors-float  Floating window (opens by itself for students in a sandbox with a bench)
import { $t } from '../../i18n';
import { defineAsyncComponent } from 'vue';
import './open';             // registers the watch that opens the bench window for students

const Panel = defineAsyncComponent(() => import('./SensorPanel.vue'));

export const panels = [
  { id: 'sensors', title: $t('sensors.title'), icon: 'Aim', component: Panel, workspaces: ['all', 'teach', 'debug'], place: 'left', order: 49.7 },
  { id: 'sensors-float', title: $t('sensors.title'), icon: 'Aim', component: Panel, workspaces: ['all', 'teach', 'debug'], place: 'float', size: [560, 720], order: 49.8 },
];
