// Relay and contactor circuit panels (auto-loaded by web/src/editor/shell/panels.ts). Component props: { pid, wide? }; follows the control
// cell selected in the Workbench and shows its circuit part ('circuit' type, vfactory/circuit). Server side: vfactory/circuit/api.py.
//   circuit        Left sidebar: schematic above, operating panel / meter / info / wiring / faults / log below
//   circuit-float  Floating window: schematic and side column next to each other (opens by itself for students in a sandbox with a circuit)
import { $t } from '../../i18n';
import { defineAsyncComponent } from 'vue';
import './state';            // registers the watch that opens the circuit window for students

const Panel = defineAsyncComponent(() => import('./CircuitPanel.vue'));

export const panels = [
  { id: 'circuit', title: $t('circuit.title'), icon: 'Lightning', component: Panel, workspaces: ['all', 'teach', 'debug'], place: 'left', order: 48 },
  { id: 'circuit-float', title: $t('circuit.title'), icon: 'Lightning', component: Panel, workspaces: ['all', 'teach', 'debug'], place: 'float', size: [1240, 780], order: 48.5, props: { wide: true } },
];
