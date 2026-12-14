// Drive keypad panels (auto-loaded by web/src/editor/shell/panels.ts). Component props: { pid, wide? }; follows the control cell
// selected in the Workbench and shows the drive part ('vfd' type, vfactory/drive) of it. Server side: vfactory/drive/api.py.
//   drive        Left sidebar: keypad above, monitor / terminals / parameters / faults / cross-reference below
//   drive-float  Floating window: keypad and monitor next to the parameter list
import { $t } from '../../i18n';
import { defineAsyncComponent } from 'vue';

const Panel = defineAsyncComponent(() => import('./DrivePanel.vue'));

export const panels = [
  { id: 'drive', title: $t('drive.title'), icon: 'Odometer', component: Panel, workspaces: ['all', 'teach', 'debug'], place: 'left', order: 49 },
  { id: 'drive-float', title: $t('drive.title'), icon: 'Odometer', component: Panel, workspaces: ['all', 'teach', 'debug'], place: 'float', size: [1120, 720], order: 49.5, props: { wide: true } },
];
